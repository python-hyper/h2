"""
Tests that a pushed stream remembers the method from its pushed request.
"""

from __future__ import annotations

import h2.config
import h2.connection
import h2.events


def test_pushed_head_response_with_content_length(frame_factory) -> None:
    """
    A HEAD response on a pushed stream may carry a non-zero content-length.
    """
    config = h2.config.H2Configuration(header_encoding=False)
    c = h2.connection.H2Connection(config=config)
    c.initiate_connection()
    c.send_headers(
        1,
        [
            (b":method", b"GET"),
            (b":scheme", b"https"),
            (b":authority", b"example.com"),
            (b":path", b"/"),
        ],
    )

    push = frame_factory.build_push_promise_frame(
        stream_id=1,
        promised_stream_id=2,
        headers=[
            (b":method", b"HEAD"),
            (b":scheme", b"https"),
            (b":authority", b"example.com"),
            (b":path", b"/resource"),
        ],
        flags=["END_HEADERS"],
    )
    response = frame_factory.build_headers_frame(
        stream_id=2,
        headers=[(b":status", b"200"), (b"content-length", b"1234")],
    )
    end = frame_factory.build_data_frame(
        stream_id=2,
        data=b"",
        flags=["END_STREAM"],
    )

    events = c.receive_data(push.serialize() + response.serialize() + end.serialize())

    assert any(isinstance(event, h2.events.ResponseReceived) for event in events)
    assert any(isinstance(event, h2.events.StreamEnded) for event in events)
