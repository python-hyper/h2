"""Concurrent stream limits when response HEADERS activate a promised stream."""

from __future__ import annotations

import pytest
from hyperframe.frame import GoAwayFrame, HeadersFrame, RstStreamFrame

import h2.config
import h2.connection
import h2.errors
import h2.events
import h2.exceptions
import h2.settings

REQUEST_HEADERS = [
    (":method", "GET"),
    (":scheme", "https"),
    (":authority", "example.com"),
    (":path", "/"),
]
RESPONSE_HEADERS = [(":status", "200"), ("x-pushed-response", "accepted")]


def connection_pair(limit: int) -> tuple[h2.connection.H2Connection, h2.connection.H2Connection]:
    """Exchange the real preamble, SETTINGS, acknowledgements and a request."""
    client = h2.connection.H2Connection()
    server = h2.connection.H2Connection(h2.config.H2Configuration(client_side=False))
    client.initiate_connection()
    client.update_settings({h2.settings.SettingCodes.MAX_CONCURRENT_STREAMS: limit})
    server.initiate_connection()
    server.receive_data(client.data_to_send())
    client.receive_data(server.data_to_send())
    server.receive_data(client.data_to_send())
    assert client.local_settings.max_concurrent_streams == server.remote_settings.max_concurrent_streams == limit
    client.send_headers(1, REQUEST_HEADERS, end_stream=True)
    server.receive_data(client.data_to_send())
    assert client.data_to_send() == server.data_to_send() == b""
    return client, server


def reserve_push(client: h2.connection.H2Connection, server: h2.connection.H2Connection, stream_id: int) -> None:
    """Send a real PUSH_PROMISE without its response HEADERS."""
    server.push_stream(1, stream_id, REQUEST_HEADERS)
    events = client.receive_data(server.data_to_send())
    assert len(events) == 1
    assert isinstance(events[0], h2.events.PushedStreamReceived)
    assert events[0].pushed_stream_id == stream_id


def activate_push(client: h2.connection.H2Connection, server: h2.connection.H2Connection, stream_id: int) -> None:
    """Send and decode the response through the public connection API."""
    server.send_headers(stream_id, RESPONSE_HEADERS)
    events = client.receive_data(server.data_to_send())
    assert len(events) == 1
    assert isinstance(events[0], h2.events.ResponseReceived)
    assert events[0].stream_id == stream_id
    assert events[0].headers == [(name.encode(), value.encode()) for name, value in RESPONSE_HEADERS]


def change_limit(client: h2.connection.H2Connection, server: h2.connection.H2Connection, limit: int) -> None:
    """Apply and acknowledge a new setting without replacing either peer."""
    client.update_settings({h2.settings.SettingCodes.MAX_CONCURRENT_STREAMS: limit})
    server.receive_data(client.data_to_send())
    client.receive_data(server.data_to_send())
    assert client.local_settings.max_concurrent_streams == server.remote_settings.max_concurrent_streams == limit
    assert client.data_to_send() == server.data_to_send() == b""


@pytest.mark.parametrize("limit", [0, 1])
def test_outbound_push_activation_respects_limit_and_can_retry(limit: int) -> None:
    """Rejection leaves the reserved stream, encoder and output usable for retry."""
    client, server = connection_pair(limit)
    reserve_push(client, server, 2)
    target = 2
    if limit:
        activate_push(client, server, 2)
        reserve_push(client, server, 4)
        target = 4
    assert client.open_inbound_streams == server.open_outbound_streams == limit
    with pytest.raises(h2.exceptions.TooManyStreamsError):
        server.send_headers(target, RESPONSE_HEADERS)
    assert server.data_to_send() == b""
    assert client.open_inbound_streams == server.open_outbound_streams == limit
    change_limit(client, server, limit + 1)
    activate_push(client, server, target)
    assert client.open_inbound_streams == server.open_outbound_streams == limit + 1


@pytest.mark.parametrize("limit", [0, 1])
def test_inbound_push_activation_respects_limit(limit: int) -> None:
    """A violating peer's validly encoded HEADERS cause the existing GOAWAY error."""
    client, server = connection_pair(limit)
    reserve_push(client, server, 2)
    target = 2
    if limit:
        activate_push(client, server, 2)
        reserve_push(client, server, 4)
        target = 4
    frame = HeadersFrame(target)
    frame.data = server.encoder.encode(RESPONSE_HEADERS)
    frame.flags.add("END_HEADERS")
    with pytest.raises(h2.exceptions.TooManyStreamsError) as error:
        client.receive_data(frame.serialize())
    assert error.value.error_code == h2.errors.ErrorCodes.PROTOCOL_ERROR
    assert client.open_inbound_streams == limit
    expected = GoAwayFrame(0)
    expected.error_code = h2.errors.ErrorCodes.PROTOCOL_ERROR
    expected.last_stream_id = target
    assert client.data_to_send() == expected.serialize()


@pytest.mark.parametrize("limit", [0, 1])
def test_reserved_pushes_do_not_consume_concurrent_stream_limit(limit: int) -> None:
    """More promises than the active limit remain legal, including a zero limit."""
    client, server = connection_pair(limit)
    for stream_id in [2, 4, 6]:
        reserve_push(client, server, stream_id)
    assert client.open_inbound_streams == server.open_outbound_streams == 0


@pytest.mark.parametrize("limit", [1, 2])
def test_push_activation_with_available_capacity(limit: int) -> None:
    """Each activated stream counts once and may use the last available slot."""
    client, server = connection_pair(limit)
    for stream_id in [2, 4][:limit]:
        reserve_push(client, server, stream_id)
        activate_push(client, server, stream_id)
    assert client.open_inbound_streams == server.open_outbound_streams == limit


def test_reset_push_releases_capacity_for_another_reservation() -> None:
    """RST_STREAM frees an active push's slot before the next activation."""
    client, server = connection_pair(1)
    reserve_push(client, server, 2)
    reserve_push(client, server, 4)
    activate_push(client, server, 2)
    server.reset_stream(2)
    events = client.receive_data(server.data_to_send())
    assert isinstance(events[0], h2.events.StreamReset)
    assert client.open_inbound_streams == server.open_outbound_streams == 0
    activate_push(client, server, 4)
    assert client.open_inbound_streams == server.open_outbound_streams == 1


def test_finished_push_releases_capacity_for_another_reservation() -> None:
    """DATA with END_STREAM also frees capacity through the normal close path."""
    client, server = connection_pair(1)
    reserve_push(client, server, 2)
    reserve_push(client, server, 4)
    activate_push(client, server, 2)
    server.send_data(2, b"body", end_stream=True)
    events = client.receive_data(server.data_to_send())
    assert isinstance(events[0], h2.events.DataReceived)
    assert events[0].data == b"body"
    assert any(isinstance(event, h2.events.StreamEnded) for event in events)
    assert client.open_inbound_streams == server.open_outbound_streams == 0
    activate_push(client, server, 4)
    assert client.open_inbound_streams == server.open_outbound_streams == 1


def test_ordinary_response_and_trailers_do_not_open_a_pushed_stream() -> None:
    """A client's zero push limit still allows responses to its own request."""
    client, server = connection_pair(0)
    activate_push(client, server, 1)
    server.send_headers(1, [("x-trailer", "done")], end_stream=True)
    events = client.receive_data(server.data_to_send())
    assert isinstance(events[0], h2.events.TrailersReceived)
    assert events[0].headers == [(b"x-trailer", b"done")]
    assert client.open_inbound_streams == server.open_outbound_streams == 0


def test_existing_push_can_send_trailers_at_limit() -> None:
    """Trailers on an active pushed stream do not require a second slot."""
    client, server = connection_pair(1)
    reserve_push(client, server, 2)
    activate_push(client, server, 2)
    server.send_headers(2, [("x-trailer", "done")], end_stream=True)
    events = client.receive_data(server.data_to_send())
    assert isinstance(events[0], h2.events.TrailersReceived)
    assert client.open_inbound_streams == server.open_outbound_streams == 0


def test_lowered_limit_does_not_reject_trailers_on_existing_push() -> None:
    """A reduced limit constrains new activation and lets active streams finish."""
    client, server = connection_pair(1)
    reserve_push(client, server, 2)
    activate_push(client, server, 2)
    change_limit(client, server, 0)
    server.send_headers(2, [("x-trailer", "done")], end_stream=True)
    events = client.receive_data(server.data_to_send())
    assert isinstance(events[0], h2.events.TrailersReceived)
    assert client.open_inbound_streams == server.open_outbound_streams == 0


def test_activation_preserves_late_headers_on_a_locally_reset_push() -> None:
    """Counting a reserved push must not change the existing reset-stream path."""
    client, server = connection_pair(1)
    reserve_push(client, server, 2)
    reserve_push(client, server, 4)
    activate_push(client, server, 2)
    client.reset_stream(2)
    server.receive_data(client.data_to_send())
    activate_push(client, server, 4)

    # A delayed peer block must still update HPACK without closing the connection.
    frame = HeadersFrame(2)
    frame.flags.add("END_HEADERS")
    frame.data = server.encoder.encode([*RESPONSE_HEADERS, ("x-late", "ignored")])
    assert client.receive_data(frame.serialize()) == []
    expected = RstStreamFrame(2)
    expected.error_code = h2.errors.ErrorCodes.STREAM_CLOSED
    assert client.data_to_send() == expected.serialize()

    server.send_headers(4, [("x-late", "ignored")], end_stream=True)
    events = client.receive_data(server.data_to_send())
    assert isinstance(events[0], h2.events.TrailersReceived)
    assert events[0].headers == [(b"x-late", b"ignored")]
    assert any(isinstance(event, h2.events.StreamEnded) for event in events)


def test_activation_preserves_closed_push_outbound_error() -> None:
    """The new count must not evict a closed stream before a later API call."""
    client, server = connection_pair(1)
    reserve_push(client, server, 2)
    reserve_push(client, server, 4)
    activate_push(client, server, 2)
    client.reset_stream(2)
    server.receive_data(client.data_to_send())
    activate_push(client, server, 4)
    with pytest.raises(h2.exceptions.StreamClosedError):
        server.send_headers(2, RESPONSE_HEADERS)
    assert server.data_to_send() == b""
    server.send_data(4, b"still open", end_stream=True)
    events = client.receive_data(server.data_to_send())
    assert isinstance(events[0], h2.events.DataReceived)
    assert events[0].data == b"still open"
    assert any(isinstance(event, h2.events.StreamEnded) for event in events)
