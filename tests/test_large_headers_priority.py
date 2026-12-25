"""Regression test for oversized HEADERS frames carrying inline priority."""

from __future__ import annotations

import pytest

from h2.config import H2Configuration
from h2.connection import H2Connection
from h2.events import RequestReceived


def _new_connection(client_side: bool) -> H2Connection:
    return H2Connection(H2Configuration(client_side=client_side))


def _large_headers() -> list[tuple[str, str]]:
    # SETTINGS_MAX_FRAME_SIZE cannot go below 16384 bytes (RFC 7540 6.5.2),
    # so the header block has to exceed that to span frames. HPACK Huffman
    # encodes "~" in 13 bits, making 20,000 of them a ~32 KB field block,
    # without the uncompressible random payload the first revision used.
    return [
        (":method", "GET"),
        (":scheme", "https"),
        (":authority", "example.com"),
        (":path", "/"),
        ("x-large", "~" * 20000),
    ]


def _frame_lengths(data: bytes) -> list[int]:
    lengths = []
    offset = 0
    while offset < len(data):
        body_len = int.from_bytes(data[offset : offset + 3], "big")
        lengths.append(body_len)
        offset += 9 + body_len
    assert offset == len(data)
    return lengths


@pytest.mark.parametrize("priority_weight", [16, None])
def test_large_headers_with_optional_priority(
    priority_weight: int | None,
) -> None:
    """Large header blocks must fit alongside optional inline priority."""
    client = _new_connection(client_side=True)
    server = _new_connection(client_side=False)

    client.initiate_connection()
    server.initiate_connection()
    server.receive_data(client.data_to_send())
    client.receive_data(server.data_to_send())
    client.clear_outbound_data_buffer()

    priority_kwargs = {} if priority_weight is None else {"priority_weight": priority_weight}
    client.send_headers(1, _large_headers(), end_stream=True, **priority_kwargs)

    frame_size = client.max_outbound_frame_size
    data = client.data_to_send()
    lengths = _frame_lengths(data)
    # The header block must really span frames, or the regression cannot show.
    assert len(lengths) > 1
    assert all(length <= frame_size for length in lengths)

    events = server.receive_data(data)
    requests = [event for event in events if isinstance(event, RequestReceived)]
    assert len(requests) == 1
    if priority_weight is None:
        assert requests[0].priority_updated is None
    else:
        assert requests[0].priority_updated is not None
        assert requests[0].priority_updated.weight == priority_weight
