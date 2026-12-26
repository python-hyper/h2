"""
Tests that SETTINGS_INITIAL_WINDOW_SIZE only adjusts streams with active or
pending flow-control windows in the corresponding direction (RFC 9113 s6.9.2).
"""
from __future__ import annotations

import pytest

import h2.config
import h2.connection
import h2.errors
import h2.events
import h2.exceptions
import h2.settings
from h2.stream import StreamState
from h2.windows import LARGEST_FLOW_CONTROL_WINDOW

EXAMPLE_REQUEST_HEADERS = [
    (":authority", "example.com"),
    (":path", "/"),
    (":scheme", "https"),
    (":method", "GET"),
]
EXAMPLE_RESPONSE_HEADERS = [
    (":status", "200"),
    ("server", "fake-serv/0.1.0"),
]
DEFAULT_WINDOW = 65535


def _close_stream(
    c: h2.connection.H2Connection,
    frame_factory,
    stream_id: int,
    how: str,
) -> None:
    if how == "end_stream":
        c.end_stream(stream_id)
        f = frame_factory.build_headers_frame(
            EXAMPLE_RESPONSE_HEADERS,
            stream_id=stream_id,
            flags=["END_STREAM"],
        )
        c.receive_data(f.serialize())
    elif how == "local_reset":
        c.reset_stream(stream_id)
    elif how == "remote_reset":
        f = frame_factory.build_rst_stream_frame(stream_id=stream_id)
        c.receive_data(f.serialize())
    else:  # pragma: no cover
        raise AssertionError(how)


class TestOutboundInitialWindowSizeStates:
    """
    Remote SETTINGS_INITIAL_WINDOW_SIZE changes adjust outbound stream windows
    for OPEN, HALF_CLOSED_REMOTE, and RESERVED_LOCAL streams only.
    """

    @pytest.mark.parametrize("how", ["end_stream", "local_reset", "remote_reset"])
    def test_remote_settings_skips_closed_stream(self, frame_factory, how: str) -> None:
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(1, EXAMPLE_REQUEST_HEADERS)

        increment = LARGEST_FLOW_CONTROL_WINDOW - DEFAULT_WINDOW
        wu = frame_factory.build_window_update_frame(stream_id=1, increment=increment)
        c.receive_data(wu.serialize())

        _close_stream(c, frame_factory, stream_id=1, how=how)
        assert 1 in c.streams
        assert c.streams[1].state_machine.state == StreamState.CLOSED

        c.clear_outbound_data_buffer()
        sf = frame_factory.build_settings_frame(
            settings={h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: DEFAULT_WINDOW + 1},
        )
        events = c.receive_data(sf.serialize())

        assert len(events) == 1
        assert isinstance(events[0], h2.events.RemoteSettingsChanged)
        assert c.streams[1].outbound_flow_control_window == LARGEST_FLOW_CONTROL_WINDOW
        expected_ack = frame_factory.build_settings_frame(settings={}, ack=True)
        assert c.data_to_send() == expected_ack.serialize()

    def test_remote_settings_skips_half_closed_local_stream(self, frame_factory) -> None:
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(1, EXAMPLE_REQUEST_HEADERS)

        increment = LARGEST_FLOW_CONTROL_WINDOW - DEFAULT_WINDOW
        wu = frame_factory.build_window_update_frame(stream_id=1, increment=increment)
        c.receive_data(wu.serialize())
        c.end_stream(1)
        assert c.streams[1].state_machine.state == StreamState.HALF_CLOSED_LOCAL

        c.clear_outbound_data_buffer()
        sf = frame_factory.build_settings_frame(
            settings={h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: DEFAULT_WINDOW + 1},
        )
        events = c.receive_data(sf.serialize())

        assert len(events) == 1
        assert isinstance(events[0], h2.events.RemoteSettingsChanged)
        assert c.streams[1].outbound_flow_control_window == LARGEST_FLOW_CONTROL_WINDOW
        expected_ack = frame_factory.build_settings_frame(settings={}, ack=True)
        assert c.data_to_send() == expected_ack.serialize()

    def test_remote_settings_skips_reserved_remote_stream(self, frame_factory) -> None:
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(1, EXAMPLE_REQUEST_HEADERS)

        pp = frame_factory.build_push_promise_frame(
            stream_id=1,
            promised_stream_id=2,
            headers=EXAMPLE_REQUEST_HEADERS,
        )
        c.receive_data(pp.serialize())
        assert c.streams[2].state_machine.state == StreamState.RESERVED_REMOTE

        sf = frame_factory.build_settings_frame(
            settings={h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: 1280},
        )
        c.receive_data(sf.serialize())

        # Active OPEN stream 1 is adjusted; RESERVED_REMOTE stream 2 is not.
        assert c.streams[1].outbound_flow_control_window == 1280
        assert c.streams[2].outbound_flow_control_window == DEFAULT_WINDOW

    def test_remote_settings_updates_half_closed_remote_and_reserved_local(
        self, frame_factory,
    ) -> None:
        server = h2.connection.H2Connection(
            config=h2.config.H2Configuration(client_side=False),
        )
        server.initiate_connection()
        server.receive_data(frame_factory.preamble())

        req = frame_factory.build_headers_frame(
            EXAMPLE_REQUEST_HEADERS,
            stream_id=1,
            flags=["END_STREAM"],
        )
        server.receive_data(req.serialize())
        server.push_stream(1, 2, EXAMPLE_REQUEST_HEADERS)
        assert server.streams[1].state_machine.state == StreamState.HALF_CLOSED_REMOTE
        assert server.streams[2].state_machine.state == StreamState.RESERVED_LOCAL

        sf = frame_factory.build_settings_frame(
            settings={h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: 1280},
        )
        server.receive_data(sf.serialize())

        assert server.streams[1].outbound_flow_control_window == 1280
        assert server.streams[2].outbound_flow_control_window == 1280

    @pytest.mark.parametrize("target_stream", [1, 2])
    def test_remote_settings_overflow_still_errors_on_active_outbound_states(
        self, frame_factory, target_stream: int,
    ) -> None:
        server = h2.connection.H2Connection(
            config=h2.config.H2Configuration(client_side=False),
        )
        server.initiate_connection()
        server.receive_data(frame_factory.preamble())

        req = frame_factory.build_headers_frame(
            EXAMPLE_REQUEST_HEADERS,
            stream_id=1,
            flags=["END_STREAM"],
        )
        server.receive_data(req.serialize())
        server.push_stream(1, 2, EXAMPLE_REQUEST_HEADERS)

        increment = LARGEST_FLOW_CONTROL_WINDOW - DEFAULT_WINDOW
        wu = frame_factory.build_window_update_frame(
            stream_id=target_stream, increment=increment,
        )
        server.receive_data(wu.serialize())

        server.clear_outbound_data_buffer()
        sf = frame_factory.build_settings_frame(
            settings={h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: DEFAULT_WINDOW + 1},
        )
        with pytest.raises(h2.exceptions.FlowControlError):
            server.receive_data(sf.serialize())

        expected = frame_factory.build_goaway_frame(
            last_stream_id=1,
            error_code=h2.errors.ErrorCodes.FLOW_CONTROL_ERROR,
        )
        assert server.data_to_send() == expected.serialize()


class TestInboundInitialWindowSizeStates:
    """
    Acknowledged local SETTINGS_INITIAL_WINDOW_SIZE changes adjust inbound
    stream windows for OPEN, HALF_CLOSED_LOCAL, and RESERVED_REMOTE streams only.
    """

    @pytest.mark.parametrize("how", ["end_stream", "local_reset", "remote_reset"])
    def test_local_settings_ack_skips_closed_stream(self, frame_factory, how: str) -> None:
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(1, EXAMPLE_REQUEST_HEADERS)

        increment = LARGEST_FLOW_CONTROL_WINDOW - DEFAULT_WINDOW
        c.increment_flow_control_window(increment=increment, stream_id=1)

        _close_stream(c, frame_factory, stream_id=1, how=how)
        assert 1 in c.streams
        assert c.streams[1].state_machine.state == StreamState.CLOSED

        c.update_settings(
            {h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: DEFAULT_WINDOW + 1},
        )
        c.clear_outbound_data_buffer()
        ack = frame_factory.build_settings_frame(settings={}, ack=True)
        events = c.receive_data(ack.serialize())

        assert len(events) == 1
        assert isinstance(events[0], h2.events.SettingsAcknowledged)
        assert c.streams[1].inbound_flow_control_window == LARGEST_FLOW_CONTROL_WINDOW
        assert not c.data_to_send()

    def test_local_settings_ack_skips_half_closed_remote_stream(self, frame_factory) -> None:
        server = h2.connection.H2Connection(
            config=h2.config.H2Configuration(client_side=False),
        )
        server.initiate_connection()
        server.receive_data(frame_factory.preamble())

        req = frame_factory.build_headers_frame(EXAMPLE_REQUEST_HEADERS, stream_id=1)
        server.receive_data(req.serialize())

        increment = LARGEST_FLOW_CONTROL_WINDOW - DEFAULT_WINDOW
        server.increment_flow_control_window(increment=increment, stream_id=1)

        end = frame_factory.build_data_frame(b"", stream_id=1, flags=["END_STREAM"])
        server.receive_data(end.serialize())
        assert server.streams[1].state_machine.state == StreamState.HALF_CLOSED_REMOTE

        server.update_settings(
            {h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: DEFAULT_WINDOW + 1},
        )
        server.clear_outbound_data_buffer()
        ack = frame_factory.build_settings_frame(settings={}, ack=True)
        events = server.receive_data(ack.serialize())

        assert len(events) == 1
        assert isinstance(events[0], h2.events.SettingsAcknowledged)
        assert server.streams[1].inbound_flow_control_window == LARGEST_FLOW_CONTROL_WINDOW
        assert not server.data_to_send()

    def test_local_settings_ack_skips_reserved_local_stream(self, frame_factory) -> None:
        server = h2.connection.H2Connection(
            config=h2.config.H2Configuration(client_side=False),
        )
        server.initiate_connection()
        server.receive_data(frame_factory.preamble())

        req = frame_factory.build_headers_frame(EXAMPLE_REQUEST_HEADERS, stream_id=1)
        server.receive_data(req.serialize())
        server.push_stream(1, 2, EXAMPLE_REQUEST_HEADERS)
        assert server.streams[1].state_machine.state == StreamState.OPEN
        assert server.streams[2].state_machine.state == StreamState.RESERVED_LOCAL

        server.update_settings({h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: 1280})
        ack = frame_factory.build_settings_frame(settings={}, ack=True)
        server.receive_data(ack.serialize())

        # Active OPEN stream 1 is adjusted; RESERVED_LOCAL stream 2 is not.
        assert server.streams[1].inbound_flow_control_window == 1280
        assert server.streams[2].inbound_flow_control_window == DEFAULT_WINDOW

    def test_local_settings_ack_updates_half_closed_local_and_reserved_remote(
        self, frame_factory,
    ) -> None:
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(1, EXAMPLE_REQUEST_HEADERS, end_stream=True)

        pp = frame_factory.build_push_promise_frame(
            stream_id=1,
            promised_stream_id=2,
            headers=EXAMPLE_REQUEST_HEADERS,
        )
        c.receive_data(pp.serialize())
        assert c.streams[1].state_machine.state == StreamState.HALF_CLOSED_LOCAL
        assert c.streams[2].state_machine.state == StreamState.RESERVED_REMOTE

        c.update_settings({h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: 1280})
        ack = frame_factory.build_settings_frame(settings={}, ack=True)
        c.receive_data(ack.serialize())

        assert c.streams[1].inbound_flow_control_window == 1280
        assert c.streams[2].inbound_flow_control_window == 1280

    @pytest.mark.parametrize("target_stream", [1, 2])
    def test_local_settings_ack_overflow_still_errors_on_active_inbound_states(
        self, frame_factory, target_stream: int,
    ) -> None:
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(1, EXAMPLE_REQUEST_HEADERS, end_stream=True)

        pp = frame_factory.build_push_promise_frame(
            stream_id=1,
            promised_stream_id=2,
            headers=EXAMPLE_REQUEST_HEADERS,
        )
        c.receive_data(pp.serialize())

        increment = LARGEST_FLOW_CONTROL_WINDOW - DEFAULT_WINDOW
        c.increment_flow_control_window(increment=increment, stream_id=target_stream)

        c.update_settings(
            {h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: DEFAULT_WINDOW + 1},
        )
        c.clear_outbound_data_buffer()
        ack = frame_factory.build_settings_frame(settings={}, ack=True)
        with pytest.raises(h2.exceptions.FlowControlError):
            c.receive_data(ack.serialize())

        expected = frame_factory.build_goaway_frame(
            last_stream_id=2,
            error_code=h2.errors.ErrorCodes.FLOW_CONTROL_ERROR,
        )
        assert c.data_to_send() == expected.serialize()


def test_peer_to_peer_initial_window_increase_after_half_close() -> None:
    """
    End-to-end client/server check: increasing INITIAL_WINDOW_SIZE after a
    stream with a maxed upload window has half-closed does not kill either peer.
    """
    client = h2.connection.H2Connection()
    server = h2.connection.H2Connection(
        config=h2.config.H2Configuration(client_side=False),
    )

    client.initiate_connection()
    server.initiate_connection()
    server.receive_data(client.data_to_send())
    client.receive_data(server.data_to_send())
    server.receive_data(client.data_to_send())
    client.receive_data(server.data_to_send())

    # Client opens stream 1, server opens its upload window to the maximum,
    # then client finishes uploading (HALF_CLOSED_LOCAL / HALF_CLOSED_REMOTE).
    client.send_headers(1, EXAMPLE_REQUEST_HEADERS)
    server.receive_data(client.data_to_send())

    server.increment_flow_control_window(
        LARGEST_FLOW_CONTROL_WINDOW - DEFAULT_WINDOW,
        stream_id=1,
    )
    client.receive_data(server.data_to_send())

    client.end_stream(1)
    server.receive_data(client.data_to_send())

    # Server increases INITIAL_WINDOW_SIZE; neither peer may raise FlowControlError.
    server.update_settings({h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: 131072})
    client_events = client.receive_data(server.data_to_send())
    assert any(isinstance(e, h2.events.RemoteSettingsChanged) for e in client_events)

    server_events = server.receive_data(client.data_to_send())
    assert any(isinstance(e, h2.events.SettingsAcknowledged) for e in server_events)

    # Stream 1 can still complete its response and new stream 3 uses the new window.
    server.send_headers(1, EXAMPLE_RESPONSE_HEADERS, end_stream=True)
    client.receive_data(server.data_to_send())

    client.send_headers(3, EXAMPLE_REQUEST_HEADERS)
    assert client.streams[3].outbound_flow_control_window == 131072
    server.receive_data(client.data_to_send())
    assert server.streams[3].inbound_flow_control_window == 131072
