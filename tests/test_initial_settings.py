"""
Test that settings announced at connection start bound what is accepted.
"""

from __future__ import annotations

import pytest

import h2.config
import h2.connection
import h2.events
import h2.exceptions
import h2.settings
from h2.settings import SettingCodes

REQUEST_HEADERS = [
    (":method", "GET"),
    (":scheme", "https"),
    (":authority", "a"),
    (":path", "/"),
]


def _connected(
    settings: dict[SettingCodes, int],
    *,
    client_side: bool = False,
) -> h2.connection.H2Connection:
    """Return an initiated connection whose local settings were replaced."""
    connection = h2.connection.H2Connection(
        h2.config.H2Configuration(client_side=client_side),
    )
    connection.local_settings = h2.settings.Settings(
        client=client_side,
        initial_values=settings,
    )
    connection.initiate_connection()
    return connection


def _exchange(
    settings: dict[SettingCodes, int],
) -> tuple[h2.connection.H2Connection, h2.connection.H2Connection]:
    """Return a client and a server which have announced their settings."""
    client = h2.connection.H2Connection()
    server = _connected(settings)
    client.initiate_connection()
    client.receive_data(server.data_to_send())
    server.receive_data(client.data_to_send())
    return client, server


class TestInitialSettings:
    """
    Test that values replaced in local_settings before initiate_connection
    are applied to the connection, not only announced.
    """

    def test_announced_max_frame_size_is_applied(self) -> None:
        client, server = _exchange({SettingCodes.MAX_FRAME_SIZE: 20000})

        assert server.max_inbound_frame_size == 20000
        client.send_headers(1, REQUEST_HEADERS)
        client.send_data(1, b"a" * 20000)
        events = server.receive_data(client.data_to_send())

        assert isinstance(events[-1], h2.events.DataReceived)
        assert len(events[-1].data) == 20000

    def test_announced_header_table_size_is_applied(self) -> None:
        client, server = _exchange({SettingCodes.HEADER_TABLE_SIZE: 65536})

        assert server.decoder.max_allowed_table_size == 65536
        client.send_headers(1, REQUEST_HEADERS)
        events = server.receive_data(client.data_to_send())

        assert isinstance(events[-1], h2.events.RequestReceived)

    def test_smaller_header_table_size_waits_for_the_acknowledgement(self) -> None:
        # The peer may keep using the old size until it acknowledges ours.
        server = _connected({SettingCodes.HEADER_TABLE_SIZE: 0})

        assert server.decoder.max_allowed_table_size == 4096

    def test_announced_max_header_list_size_is_applied(self) -> None:
        client, server = _exchange({SettingCodes.MAX_HEADER_LIST_SIZE: 200000})

        assert server.decoder.max_header_list_size == 200000
        client.send_headers(1, [*REQUEST_HEADERS, ("x", "y" * 100_000)])
        events = server.receive_data(client.data_to_send())

        assert isinstance(events[-1], h2.events.RequestReceived)

    def test_smaller_max_header_list_size_is_enforced(self) -> None:
        client, server = _exchange({SettingCodes.MAX_HEADER_LIST_SIZE: 100})
        client.send_headers(1, [*REQUEST_HEADERS, ("x", "y" * 500)])

        with pytest.raises(h2.exceptions.DenialOfServiceError):
            server.receive_data(client.data_to_send())

    def test_client_side_initial_settings_are_applied(self) -> None:
        client = _connected(
            {
                SettingCodes.MAX_FRAME_SIZE: 20000,
                SettingCodes.HEADER_TABLE_SIZE: 8192,
                SettingCodes.MAX_HEADER_LIST_SIZE: 200000,
            },
            client_side=True,
        )

        assert client.max_inbound_frame_size == 20000
        assert client.decoder.max_allowed_table_size == 8192
        assert client.decoder.max_header_list_size == 200000
