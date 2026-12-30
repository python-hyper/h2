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

    @pytest.mark.parametrize("status", [b"100", b"103"])
    @pytest.mark.parametrize("clear_streams", [True, False])
    def test_informational_response_after_send_reset(
        self, frame_factory, status, clear_streams,
    ) -> None:
        """
        Cancelling a request while a 1xx response is in flight leaves the
        connection and its header decoder usable on other streams.
        """
        client = h2.connection.H2Connection()
        server = h2.connection.H2Connection(
            config=h2.config.H2Configuration(client_side=False),
        )
        client.initiate_connection()
        client.send_headers(1, self.example_request_headers, end_stream=True)
        server.initiate_connection()
        server.receive_data(client.data_to_send())
        client.receive_data(server.data_to_send())

        shared_header = (b"link", b"</style.css>; rel=preload")
        server.send_headers(1, [(b":status", status), shared_header])
        client.reset_stream(1, error_code=h2.errors.ErrorCodes.CANCEL)
        server.receive_data(client.data_to_send())
        if clear_streams:
            _ = client.open_outbound_streams

        events = client.receive_data(server.data_to_send())
        rst_frame = frame_factory.build_rst_stream_frame(
            1, h2.errors.ErrorCodes.STREAM_CLOSED,
        )
        assert not events
        assert client.data_to_send() == rst_frame.serialize()

        # The server reuses the HPACK entry from the discarded response.
        client.send_headers(3, self.example_request_headers, end_stream=True)
        server.receive_data(client.data_to_send())
        headers = [(b":status", b"200"), shared_header]
        server.send_headers(3, headers, end_stream=True)
        response, ended = client.receive_data(server.data_to_send())
        assert isinstance(response, h2.events.ResponseReceived)
        assert response.stream_id == 3
        assert response.headers == headers
        assert isinstance(ended, h2.events.StreamEnded)

    @pytest.mark.parametrize("flags", [[], ["PRIORITY"]])
    @pytest.mark.parametrize("clear_streams", [True, False])
    def test_informational_response_after_recv_reset(
        self, frame_factory, flags, clear_streams,
    ) -> None:
        """
        A 1xx response after a remote reset only triggers RST_STREAM,
        even when the HEADERS frame carries priority information.
        """
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(1, self.example_request_headers)
        c.clear_outbound_data_buffer()

        rst_frame = frame_factory.build_rst_stream_frame(1)
        c.receive_data(rst_frame.serialize())
        if clear_streams:
            _ = c.open_inbound_streams

        f = frame_factory.build_headers_frame(
            self.example_informational_headers, flags=flags,
        )
        events = c.receive_data(f.serialize())
        rst_frame = frame_factory.build_rst_stream_frame(
            1, h2.errors.ErrorCodes.STREAM_CLOSED,
        )
        assert not events
        assert c.data_to_send() == rst_frame.serialize()

    @pytest.mark.parametrize("send_end_first", [True, False])
    @pytest.mark.parametrize("clear_streams", [True, False])
    def test_informational_response_after_end_stream(
        self, frame_factory, send_end_first, clear_streams,
    ) -> None:
        """
        A 1xx response after both peers have sent END_STREAM is a connection
        error of type STREAM_CLOSED, whichever peer ended the stream last.
        """
        c = h2.connection.H2Connection()
        c.initiate_connection()
        c.send_headers(1, self.example_request_headers, end_stream=send_end_first)
        f = frame_factory.build_headers_frame(
            self.example_response_headers, flags=["END_STREAM"],
        )
        c.receive_data(f.serialize())
        if not send_end_first:
            c.end_stream(1)
        if clear_streams:
            _ = c.open_outbound_streams
        c.clear_outbound_data_buffer()

        f = frame_factory.build_headers_frame(self.example_informational_headers)
        with pytest.raises(h2.exceptions.StreamClosedError) as e:
            c.receive_data(f.serialize())
        assert e.value.stream_id == 1

        f = frame_factory.build_goaway_frame(
            last_stream_id=0,
            error_code=h2.errors.ErrorCodes.STREAM_CLOSED,
        )
        assert c.data_to_send() == f.serialize()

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
