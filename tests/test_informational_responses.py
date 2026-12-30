"""
Tests that validate that hyper-h2 correctly handles informational (1XX)
responses in its state machine.
"""
from __future__ import annotations

import pytest

import h2.config
import h2.connection
import h2.errors
import h2.events
import h2.exceptions
import h2.stream


class TestReceivingInformationalResponses:
    """
    Tests for receiving informational responses.
    """

    example_request_headers = [
        (b":authority", b"example.com"),
        (b":path", b"/"),
        (b":scheme", b"https"),
        (b":method", b"GET"),
        (b"expect", b"100-continue"),
    ]
    example_informational_headers = [
        (b":status", b"100"),
        (b"server", b"fake-serv/0.1.0"),
    ]
    example_response_headers = [
        (b":status", b"200"),
        (b"server", b"fake-serv/0.1.0"),
    ]
    example_trailers = [
        (b"trailer", b"you-bet"),
    ]

    @pytest.mark.parametrize("end_stream", [True, False])
    def test_single_informational_response(self, frame_factory, end_stream) -> None:
        """
        When receiving a informational response, the appropriate event is
        signaled.
        """
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(
            stream_id=1,
            headers=self.example_request_headers,
            end_stream=end_stream,
        )

        f = frame_factory.build_headers_frame(
            headers=self.example_informational_headers,
            stream_id=1,
        )
        events = c.receive_data(f.serialize())

        assert len(events) == 1
        event = events[0]

        assert isinstance(event, h2.events.InformationalResponseReceived)
        assert event.headers == self.example_informational_headers
        assert event.stream_id == 1

    @pytest.mark.parametrize("end_stream", [True, False])
    def test_receiving_multiple_header_blocks(self, frame_factory, end_stream) -> None:
        """
        At least three header blocks can be received: informational, headers,
        trailers.
        """
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(
            stream_id=1,
            headers=self.example_request_headers,
            end_stream=end_stream,
        )

        f1 = frame_factory.build_headers_frame(
            headers=self.example_informational_headers,
            stream_id=1,
        )
        f2 = frame_factory.build_headers_frame(
            headers=self.example_response_headers,
            stream_id=1,
        )
        f3 = frame_factory.build_headers_frame(
            headers=self.example_trailers,
            stream_id=1,
            flags=["END_STREAM"],
        )
        events = c.receive_data(
            f1.serialize() + f2.serialize() + f3.serialize(),
        )

        assert len(events) == 4

        assert isinstance(events[0], h2.events.InformationalResponseReceived)
        assert events[0].headers == self.example_informational_headers
        assert events[0].stream_id == 1

        assert isinstance(events[1], h2.events.ResponseReceived)
        assert events[1].headers == self.example_response_headers
        assert events[1].stream_id == 1

        assert isinstance(events[2], h2.events.TrailersReceived)
        assert events[2].headers == self.example_trailers
        assert events[2].stream_id == 1

    @pytest.mark.parametrize("end_stream", [True, False])
    def test_receiving_multiple_informational_responses(self,
                                                        frame_factory,
                                                        end_stream) -> None:
        """
        More than one informational response is allowed.
        """
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(
            stream_id=1,
            headers=self.example_request_headers,
            end_stream=end_stream,
        )

        f1 = frame_factory.build_headers_frame(
            headers=self.example_informational_headers,
            stream_id=1,
        )
        f2 = frame_factory.build_headers_frame(
            headers=[(":status", "101")],
            stream_id=1,
        )
        events = c.receive_data(f1.serialize() + f2.serialize())

        assert len(events) == 2

        assert isinstance(events[0], h2.events.InformationalResponseReceived)
        assert events[0].headers == self.example_informational_headers
        assert events[0].stream_id == 1

        assert isinstance(events[1], h2.events.InformationalResponseReceived)
        assert events[1].headers == [(b":status", b"101")]
        assert events[1].stream_id == 1

    @pytest.mark.parametrize("end_stream", [True, False])
    def test_receive_provisional_response_with_end_stream(self,
                                                          frame_factory,
                                                          end_stream) -> None:
        """
        Receiving provisional responses with END_STREAM set causes
        ProtocolErrors.
        """
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(
            stream_id=1,
            headers=self.example_request_headers,
            end_stream=end_stream,
        )
        c.clear_outbound_data_buffer()

        f = frame_factory.build_headers_frame(
            headers=self.example_informational_headers,
            stream_id=1,
            flags=["END_STREAM"],
        )

        with pytest.raises(h2.exceptions.ProtocolError):
            c.receive_data(f.serialize())

        expected = frame_factory.build_goaway_frame(
            last_stream_id=0,
            error_code=1,
        )
        assert c.data_to_send() == expected.serialize()

    @pytest.mark.parametrize("end_stream", [True, False])
    def test_receiving_out_of_order_headers(self, frame_factory, end_stream) -> None:
        """
        When receiving a informational response after the actual response
        headers we consider it a ProtocolError and raise it.
        """
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(
            stream_id=1,
            headers=self.example_request_headers,
            end_stream=end_stream,
        )

        f1 = frame_factory.build_headers_frame(
            headers=self.example_response_headers,
            stream_id=1,
        )
        f2 = frame_factory.build_headers_frame(
            headers=self.example_informational_headers,
            stream_id=1,
        )
        c.receive_data(f1.serialize())
        c.clear_outbound_data_buffer()

        with pytest.raises(h2.exceptions.ProtocolError):
            c.receive_data(f2.serialize())

        expected = frame_factory.build_goaway_frame(
            last_stream_id=0,
            error_code=1,
        )
        assert c.data_to_send() == expected.serialize()


class TestSendingInformationalResponses:
    """
    Tests for sending informational responses.
    """

    example_request_headers = [
        (":authority", "example.com"),
        (":path", "/"),
        (":scheme", "https"),
        (":method", "GET"),
        ("expect", "100-continue"),
    ]
    bytes_example_request_headers = [
        (b":authority", b"example.com"),
        (b":path", b"/"),
        (b":scheme", b"https"),
        (b":method", b"GET"),
        (b"expect", b"100-continue"),
    ]
    informational_headers = [
        (":status", "100"),
        ("server", "fake-serv/0.1.0"),
    ]
    bytes_informational_headers = [
        (b":status", b"100"),
        (b"server", b"fake-serv/0.1.0"),
    ]
    example_response_headers = [
        (b":status", b"200"),
        (b"server", b"fake-serv/0.1.0"),
    ]
    example_trailers = [
        (b"trailer", b"you-bet"),
    ]
    server_config = h2.config.H2Configuration(client_side=False)

    @pytest.mark.parametrize(
        "hdrs", [informational_headers, bytes_informational_headers],
    )
    @pytest.mark.parametrize(
        "request_headers", [example_request_headers, bytes_example_request_headers],
    )
    @pytest.mark.parametrize("end_stream", [True, False])
    def test_single_informational_response(self,
                                           frame_factory,
                                           hdrs,
                                           request_headers,
                                           end_stream) -> None:
        """
        When sending a informational response, the appropriate frames are
        emitted.
        """
        c = h2.connection.H2Connection(config=self.server_config)
        c.initiate_connection()
        c.receive_data(frame_factory.preamble())
        flags = ["END_STREAM"] if end_stream else []
        f = frame_factory.build_headers_frame(
            headers=request_headers,
            stream_id=1,
            flags=flags,
        )
        c.receive_data(f.serialize())
        c.clear_outbound_data_buffer()
        frame_factory.refresh_encoder()

        c.send_headers(
            stream_id=1,
            headers=hdrs,
        )

        f = frame_factory.build_headers_frame(
            headers=hdrs,
            stream_id=1,
        )
        assert c.data_to_send() == f.serialize()

    @pytest.mark.parametrize(
        "hdrs", [informational_headers, bytes_informational_headers],
    )
    @pytest.mark.parametrize(
        "request_headers", [example_request_headers, bytes_example_request_headers],
    )
    @pytest.mark.parametrize("end_stream", [True, False])
    def test_sending_multiple_header_blocks(self,
                                            frame_factory,
                                            hdrs,
                                            request_headers,
                                            end_stream) -> None:
        """
        At least three header blocks can be sent: informational, headers,
        trailers.
        """
        c = h2.connection.H2Connection(config=self.server_config)
        c.initiate_connection()
        c.receive_data(frame_factory.preamble())
        flags = ["END_STREAM"] if end_stream else []
        f = frame_factory.build_headers_frame(
            headers=request_headers,
            stream_id=1,
            flags=flags,
        )
        c.receive_data(f.serialize())
        c.clear_outbound_data_buffer()
        frame_factory.refresh_encoder()

        # Send the three header blocks.
        c.send_headers(
            stream_id=1,
            headers=hdrs,
        )
        c.send_headers(
            stream_id=1,
            headers=self.example_response_headers,
        )
        c.send_headers(
            stream_id=1,
            headers=self.example_trailers,
            end_stream=True,
        )

        # Check that we sent them properly.
        f1 = frame_factory.build_headers_frame(
            headers=hdrs,
            stream_id=1,
        )
        f2 = frame_factory.build_headers_frame(
            headers=self.example_response_headers,
            stream_id=1,
        )
        f3 = frame_factory.build_headers_frame(
            headers=self.example_trailers,
            stream_id=1,
            flags=["END_STREAM"],
        )
        assert (
            c.data_to_send() ==
            f1.serialize() + f2.serialize() + f3.serialize()
        )

    @pytest.mark.parametrize(
        "hdrs", [informational_headers, bytes_informational_headers],
    )
    @pytest.mark.parametrize(
        "request_headers", [example_request_headers, bytes_example_request_headers],
    )
    @pytest.mark.parametrize("end_stream", [True, False])
    def test_sending_multiple_informational_responses(self,
                                                      frame_factory,
                                                      hdrs,
                                                      request_headers,
                                                      end_stream) -> None:
        """
        More than one informational response is allowed.
        """
        c = h2.connection.H2Connection(config=self.server_config)
        c.initiate_connection()
        c.receive_data(frame_factory.preamble())
        flags = ["END_STREAM"] if end_stream else []
        f = frame_factory.build_headers_frame(
            headers=request_headers,
            stream_id=1,
            flags=flags,
        )
        c.receive_data(f.serialize())
        c.clear_outbound_data_buffer()
        frame_factory.refresh_encoder()

        # Send two informational responses.
        c.send_headers(
            stream_id=1,
            headers=hdrs,
        )
        c.send_headers(
            stream_id=1,
            headers=[(b":status", b"101")],
        )

        # Check we sent them both.
        f1 = frame_factory.build_headers_frame(
            headers=hdrs,
            stream_id=1,
        )
        f2 = frame_factory.build_headers_frame(
            headers=[(":status", "101")],
            stream_id=1,
        )
        assert c.data_to_send() == f1.serialize() + f2.serialize()

    @pytest.mark.parametrize(
        "hdrs", [informational_headers, bytes_informational_headers],
    )
    @pytest.mark.parametrize(
        "request_headers", [example_request_headers, bytes_example_request_headers],
    )
    @pytest.mark.parametrize("end_stream", [True, False])
    def test_send_provisional_response_with_end_stream(self,
                                                       frame_factory,
                                                       hdrs,
                                                       request_headers,
                                                       end_stream) -> None:
        """
        Sending provisional responses with END_STREAM set causes
        ProtocolErrors.
        """
        c = h2.connection.H2Connection(config=self.server_config)
        c.initiate_connection()
        c.receive_data(frame_factory.preamble())
        flags = ["END_STREAM"] if end_stream else []
        f = frame_factory.build_headers_frame(
            headers=request_headers,
            stream_id=1,
            flags=flags,
        )
        c.receive_data(f.serialize())

        with pytest.raises(h2.exceptions.ProtocolError):
            c.send_headers(
                stream_id=1,
                headers=hdrs,
                end_stream=True,
            )

    @pytest.mark.parametrize(
        "hdrs", [informational_headers, bytes_informational_headers],
    )
    @pytest.mark.parametrize(
        "request_headers", [example_request_headers, bytes_example_request_headers],
    )
    @pytest.mark.parametrize("end_stream", [True, False])
    def test_reject_sending_out_of_order_headers(self,
                                                 frame_factory,
                                                 hdrs,
                                                 request_headers,
                                                 end_stream) -> None:
        """
        When sending an informational response after the actual response
        headers we consider it a ProtocolError and raise it.
        """
        c = h2.connection.H2Connection(config=self.server_config)
        c.initiate_connection()
        c.receive_data(frame_factory.preamble())
        flags = ["END_STREAM"] if end_stream else []
        f = frame_factory.build_headers_frame(
            headers=request_headers,
            stream_id=1,
            flags=flags,
        )
        c.receive_data(f.serialize())

        c.send_headers(
            stream_id=1,
            headers=self.example_response_headers,
        )

        with pytest.raises(h2.exceptions.ProtocolError):
            c.send_headers(
                stream_id=1,
                headers=hdrs,
            )


class TestPushedInformationalResponses:
    """
    Pushed responses can start with informational headers (RFC 9113 §8.4.2).
    """

    example_request_headers = [
        (":method", "GET"),
        (":scheme", "https"),
        (":authority", "example.com"),
        (":path", "/"),
    ]
    early_hints = [(b":status", b"103")]
    example_response_headers = [(b":status", b"200")]
    server_config = h2.config.H2Configuration(client_side=False)

    def _push_stream(self) -> tuple[h2.connection.H2Connection, h2.connection.H2Connection]:
        client = h2.connection.H2Connection()
        server = h2.connection.H2Connection(config=self.server_config)
        client.initiate_connection()
        client.send_headers(1, self.example_request_headers, end_stream=True)
        server.initiate_connection()
        server.receive_data(client.data_to_send())
        server.push_stream(1, 2, self.example_request_headers)
        return client, server

    def _receive_push(self, frame_factory) -> h2.connection.H2Connection:
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(1, self.example_request_headers, end_stream=True)
        c.clear_outbound_data_buffer()
        promise = frame_factory.build_push_promise_frame(
            stream_id=1, promised_stream_id=2, headers=self.example_request_headers,
        )
        c.receive_data(promise.serialize())
        return c

    def test_pushed_response_round_trip(self) -> None:
        """The promise, early hints and final response can arrive together."""
        client, server = self._push_stream()
        server.send_headers(2, [(":status", "103")])
        server.send_headers(2, [(":status", "200")], end_stream=True)

        events = client.receive_data(server.data_to_send())
        assert [type(event) for event in events] == [
            h2.events.RemoteSettingsChanged,
            h2.events.SettingsAcknowledged,
            h2.events.PushedStreamReceived,
            h2.events.InformationalResponseReceived,
            h2.events.ResponseReceived,
            h2.events.StreamEnded,
        ]
        assert events[2].pushed_stream_id == 2
        assert events[3].headers == self.early_hints
        assert events[4].headers == self.example_response_headers
        assert events[4].stream_ended is events[5]
        assert all(event.stream_id == 2 for event in events[3:])
        assert server.open_outbound_streams == client.open_inbound_streams == 0

    def test_sending_multiple_informational_responses(self, frame_factory) -> None:
        """The first informational response opens the promised stream."""
        client, server = self._push_stream()
        client.receive_data(server.data_to_send())
        assert server.streams[2].state_machine.state == h2.stream.StreamState.RESERVED_LOCAL
        assert server.open_outbound_streams == 0

        for headers in (self.early_hints, [(b":status", b"100")]):
            server.send_headers(2, headers)
            assert server.streams[2].state_machine.state == h2.stream.StreamState.HALF_CLOSED_REMOTE
            assert server.open_outbound_streams == 1
            expected = frame_factory.build_headers_frame(headers, stream_id=2)
            data = server.data_to_send()
            assert data == expected.serialize()
            client.receive_data(data)

        trailers = [(b"trailer", b"you-bet")]
        server.send_headers(2, self.example_response_headers)
        server.send_data(2, b"data")
        server.send_headers(2, trailers, end_stream=True)

        events = client.receive_data(server.data_to_send())
        assert [type(event) for event in events] == [
            h2.events.ResponseReceived,
            h2.events.DataReceived,
            h2.events.TrailersReceived,
            h2.events.StreamEnded,
        ]
        assert all(event.stream_id == 2 for event in events)
        assert events[0].headers == self.example_response_headers
        assert events[1].data == b"data"
        assert events[2].headers == trailers
        assert events[2].stream_ended is events[3]
        assert server.open_outbound_streams == client.open_inbound_streams == 0

    def test_receiving_multiple_informational_responses(self, frame_factory) -> None:
        """Each interim response fires an event on the same pushed stream."""
        c = self._receive_push(frame_factory)
        assert c.streams[2].state_machine.state == h2.stream.StreamState.RESERVED_REMOTE
        assert c.open_inbound_streams == 0

        for headers in (self.early_hints, [(b":status", b"100")]):
            f = frame_factory.build_headers_frame(headers, stream_id=2)
            events = c.receive_data(f.serialize())
            assert c.streams[2].state_machine.state == h2.stream.StreamState.HALF_CLOSED_LOCAL
            assert c.open_inbound_streams == 1
            assert len(events) == 1
            assert isinstance(events[0], h2.events.InformationalResponseReceived)
            assert events[0].headers == headers
            assert events[0].stream_id == 2

        assert c.data_to_send() == b""

    def test_send_informational_response_with_end_stream(self) -> None:
        _, server = self._push_stream()
        with pytest.raises(h2.exceptions.ProtocolError, match="Cannot set END_STREAM"):
            server.send_headers(2, self.early_hints, end_stream=True)

    def test_send_informational_response_after_final_response(self) -> None:
        _, server = self._push_stream()
        server.send_headers(2, self.example_response_headers)
        with pytest.raises(h2.exceptions.ProtocolError, match="after final response"):
            server.send_headers(2, self.early_hints)

    def test_receive_informational_response_with_end_stream(self, frame_factory) -> None:
        c = self._receive_push(frame_factory)
        f = frame_factory.build_headers_frame(self.early_hints, stream_id=2, flags=["END_STREAM"])
        with pytest.raises(h2.exceptions.ProtocolError, match="Cannot set END_STREAM"):
            c.receive_data(f.serialize())

        expected = frame_factory.build_goaway_frame(
            last_stream_id=2, error_code=h2.errors.ErrorCodes.PROTOCOL_ERROR,
        )
        assert c.data_to_send() == expected.serialize()

    def test_receive_informational_response_after_final_response(self, frame_factory) -> None:
        c = self._receive_push(frame_factory)
        final = frame_factory.build_headers_frame(self.example_response_headers, stream_id=2)
        c.receive_data(final.serialize())
        f = frame_factory.build_headers_frame(self.early_hints, stream_id=2)
        with pytest.raises(h2.exceptions.ProtocolError, match="after final response"):
            c.receive_data(f.serialize())

        expected = frame_factory.build_goaway_frame(
            last_stream_id=2, error_code=h2.errors.ErrorCodes.PROTOCOL_ERROR,
        )
        assert c.data_to_send() == expected.serialize()

    def test_receive_data_before_final_response(self, frame_factory) -> None:
        c = self._receive_push(frame_factory)
        f = frame_factory.build_headers_frame(self.early_hints, stream_id=2)
        c.receive_data(f.serialize())

        data = frame_factory.build_data_frame(b"data", stream_id=2)
        with pytest.raises(h2.exceptions.ProtocolError, match="cannot receive data before headers"):
            c.receive_data(data.serialize())

        expected = frame_factory.build_goaway_frame(
            last_stream_id=2, error_code=h2.errors.ErrorCodes.PROTOCOL_ERROR,
        )
        assert c.data_to_send() == expected.serialize()
