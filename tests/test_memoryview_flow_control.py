"""Check public DATA byte accounting with real in-memory peers."""

from __future__ import annotations

from array import array

import pytest

import h2.config
import h2.connection
import h2.events
import h2.exceptions
import h2.settings

BUFFER_KINDS = ["bytes", "byte_view", "typed", "matrix", "scalar", "strided", "empty_typed"]
NONEMPTY_BUFFER_KINDS = BUFFER_KINDS[:-1]
REQUEST_HEADERS = [
    (":method", "POST"),
    (":scheme", "https"),
    (":authority", "example.com"),
    (":path", "/"),
]


def _buffer(kind: str) -> bytes | memoryview:
    if kind == "bytes":
        return b"abcdefgh"
    if kind == "byte_view":
        return memoryview(b"abcdefgh")
    if kind in {"typed", "empty_typed"}:
        return memoryview(array("I", [1, 2, 3] if kind == "typed" else []))
    if kind == "matrix":
        return memoryview(b"abcdefghijkl").cast("B", shape=(3, 4))
    if kind == "scalar":
        return memoryview(b"abcd").cast("I", shape=())
    if kind == "strided":
        return memoryview(b"abcdefghijkl")[::2]
    raise ValueError(kind)


def _connection_pair(window_size: int = 65535) -> tuple[h2.connection.H2Connection, h2.connection.H2Connection]:
    client = h2.connection.H2Connection()
    server = h2.connection.H2Connection(config=h2.config.H2Configuration(client_side=False))
    client.initiate_connection()
    server.initiate_connection()
    server.receive_data(client.data_to_send())
    client.receive_data(server.data_to_send())
    server.receive_data(client.data_to_send())

    if window_size != 65535:
        server.update_settings({h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: window_size})
        client.receive_data(server.data_to_send())
        server.receive_data(client.data_to_send())

    client.send_headers(1, REQUEST_HEADERS)
    server.receive_data(client.data_to_send())
    assert client.data_to_send() == server.data_to_send() == b""
    return client, server


@pytest.mark.parametrize("kind", BUFFER_KINDS)
@pytest.mark.parametrize("pad_length", [None, 0, 3])
def test_memoryview_credit_matches_received_bytes(kind: str, pad_length: int | None) -> None:
    """Charge each layout for the exact DATA payload and padding received."""
    data = _buffer(kind)
    expected = data.tobytes() if isinstance(data, memoryview) else data
    client, server = _connection_pair()
    connection_credit = client.outbound_flow_control_window
    stream_credit = client.streams[1].outbound_flow_control_window

    client.send_data(1, data, end_stream=True, pad_length=pad_length)
    events = server.receive_data(client.data_to_send())
    received = [event for event in events if isinstance(event, h2.events.DataReceived)]
    assert len(received) == 1
    assert received[0].data == expected
    assert any(isinstance(event, h2.events.StreamEnded) for event in events)

    consumed = len(expected) + (pad_length + 1 if pad_length is not None else 0)
    assert received[0].flow_controlled_length == consumed
    assert client.streams[1].outbound_flow_control_window == stream_credit - consumed
    assert client.outbound_flow_control_window == connection_credit - consumed
    assert client.outbound_flow_control_window == server.inbound_flow_control_window
    assert client.streams[1].outbound_flow_control_window == server.streams[1].inbound_flow_control_window


@pytest.mark.parametrize("kind", NONEMPTY_BUFFER_KINDS)
def test_memoryview_byte_length_checked_before_stream_mutation(kind: str) -> None:
    """Reject excess byte lengths before consuming stream or connection state."""
    data = _buffer(kind)
    expected = data.tobytes() if isinstance(data, memoryview) else data
    window_size = len(expected) - 1
    client, _ = _connection_pair(window_size=window_size)
    before = (
        client.state_machine.state,
        client.streams[1].state_machine.state,
        client.outbound_flow_control_window,
        client.streams[1].outbound_flow_control_window,
    )

    with pytest.raises(h2.exceptions.FlowControlError, match=r"Cannot send .* bytes, flow control window"):
        client.send_data(1, data)

    assert client.data_to_send() == b""
    assert (
        client.state_machine.state,
        client.streams[1].state_machine.state,
        client.outbound_flow_control_window,
        client.streams[1].outbound_flow_control_window,
    ) == before


@pytest.mark.parametrize("kind", ["byte_view", "typed", "matrix"])
def test_memoryview_frame_limit_checked_before_mutation(kind: str) -> None:
    """Reject buffers whose byte payload exceeds the negotiated frame size."""
    raw = bytes(16388)
    if kind == "typed":
        data = memoryview(raw).cast("I")
    elif kind == "matrix":
        data = memoryview(raw).cast("B", shape=(2, 8194))
    else:
        data = memoryview(raw)
    client, _ = _connection_pair()
    before = (
        client.state_machine.state,
        client.streams[1].state_machine.state,
        client.outbound_flow_control_window,
        client.streams[1].outbound_flow_control_window,
    )

    with pytest.raises(h2.exceptions.FrameTooLargeError, match=r"Cannot send frame size .* max frame size"):
        client.send_data(1, data)

    assert client.data_to_send() == b""
    assert (
        client.state_machine.state,
        client.streams[1].state_machine.state,
        client.outbound_flow_control_window,
        client.streams[1].outbound_flow_control_window,
    ) == before
