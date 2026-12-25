"""WINDOW_UPDATE directions for reserved push streams (RFC 9113 section 5.1)."""

from __future__ import annotations

import pytest
from hyperframe.frame import GoAwayFrame, WindowUpdateFrame

import h2.config
import h2.connection
import h2.errors
import h2.events
import h2.exceptions

REQUEST_HEADERS = [
    (":method", "GET"),
    (":scheme", "https"),
    (":authority", "example.com"),
    (":path", "/"),
]


def connection_pair() -> tuple[h2.connection.H2Connection, h2.connection.H2Connection]:
    """Exchange the actual client preamble, SETTINGS and acknowledgements."""
    client = h2.connection.H2Connection()
    server = h2.connection.H2Connection(h2.config.H2Configuration(client_side=False))
    client.initiate_connection()
    server.initiate_connection()
    server.receive_data(client.data_to_send())
    client.receive_data(server.data_to_send())
    server.receive_data(client.data_to_send())
    assert client.data_to_send() == server.data_to_send() == b""
    return client, server


@pytest.fixture
def reserved_push() -> tuple[h2.connection.H2Connection, h2.connection.H2Connection]:
    """Reserve a real pushed stream without sending its response HEADERS."""
    client, server = connection_pair()
    client.send_headers(1, REQUEST_HEADERS, end_stream=True)
    server.receive_data(client.data_to_send())
    server.push_stream(1, 2, REQUEST_HEADERS)
    events = client.receive_data(server.data_to_send())
    assert any(isinstance(event, h2.events.PushedStreamReceived) for event in events)
    assert client.open_inbound_streams == server.open_outbound_streams == 0
    assert client.data_to_send() == server.data_to_send() == b""
    return client, server


def test_reserved_local_cannot_send_window_update(reserved_push) -> None:
    """The server cannot send WINDOW_UPDATE before activating its push."""
    _, server = reserved_push
    with pytest.raises(h2.exceptions.ProtocolError):
        server.increment_flow_control_window(7, stream_id=2)
    assert server.data_to_send() == b""


def test_reserved_remote_rejects_received_window_update(reserved_push) -> None:
    """An illegal peer frame is a connection error, with a PROTOCOL_ERROR GOAWAY."""
    client, _ = reserved_push
    frame = WindowUpdateFrame(2)
    frame.window_increment = 7
    with pytest.raises(h2.exceptions.ProtocolError) as error:
        client.receive_data(frame.serialize())
    assert error.value.error_code == h2.errors.ErrorCodes.PROTOCOL_ERROR
    expected = GoAwayFrame(0)
    expected.error_code = h2.errors.ErrorCodes.PROTOCOL_ERROR
    expected.last_stream_id = 2
    assert client.data_to_send() == expected.serialize()


def test_reserved_remote_can_send_window_update(reserved_push) -> None:
    """The legal client-to-server direction preserves the reservation and credit."""
    client, server = reserved_push
    client.increment_flow_control_window(7)
    assert server.receive_data(client.data_to_send()) == [h2.events.WindowUpdated(stream_id=0, delta=7)]
    local_window = server.local_flow_control_window(2)
    remote_window = client.remote_flow_control_window(2)
    client.increment_flow_control_window(7, stream_id=2)
    events = server.receive_data(client.data_to_send())
    assert events == [h2.events.WindowUpdated(stream_id=2, delta=7)]
    assert server.local_flow_control_window(2) == local_window + 7
    assert client.remote_flow_control_window(2) == remote_window + 7
    assert client.open_inbound_streams == server.open_outbound_streams == 0


@pytest.mark.parametrize("sender_side", ["client", "server"])
def test_connection_window_update_while_push_reserved(reserved_push, sender_side) -> None:
    """Stream reservations do not restrict connection-level WINDOW_UPDATE."""
    client, server = reserved_push
    sender, receiver = (client, server) if sender_side == "client" else (server, client)
    window = receiver.outbound_flow_control_window
    sender.increment_flow_control_window(7)
    events = receiver.receive_data(sender.data_to_send())
    assert events == [h2.events.WindowUpdated(stream_id=0, delta=7)]
    assert receiver.outbound_flow_control_window == window + 7


@pytest.mark.parametrize("sender_side", ["client", "server"])
def test_activated_push_can_send_window_update(reserved_push, sender_side) -> None:
    """Both directions remain legal after response HEADERS activate the push."""
    client, server = reserved_push
    server.send_headers(2, [(":status", "200")])
    client.receive_data(server.data_to_send())
    sender, receiver = (client, server) if sender_side == "client" else (server, client)
    sender.increment_flow_control_window(7, stream_id=2)
    events = receiver.receive_data(sender.data_to_send())
    assert events == [h2.events.WindowUpdated(stream_id=2, delta=7)]


def test_closed_push_ignores_received_window_update(reserved_push) -> None:
    """The established closed-stream behavior remains unchanged."""
    client, server = reserved_push
    server.send_headers(2, [(":status", "200")], end_stream=True)
    client.receive_data(server.data_to_send())
    frame = WindowUpdateFrame(2)
    frame.window_increment = 7
    assert client.receive_data(frame.serialize()) == []
    assert client.data_to_send() == b""


@pytest.mark.parametrize("sender_side", ["client", "server"])
def test_open_request_can_send_window_update(sender_side) -> None:
    """Ordinary open request streams retain both update directions."""
    client, server = connection_pair()
    client.send_headers(1, REQUEST_HEADERS)
    server.receive_data(client.data_to_send())
    sender, receiver = (client, server) if sender_side == "client" else (server, client)
    sender.increment_flow_control_window(7, stream_id=1)
    events = receiver.receive_data(sender.data_to_send())
    assert events == [h2.events.WindowUpdated(stream_id=1, delta=7)]
