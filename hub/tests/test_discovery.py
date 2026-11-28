"""Поиск сервера в локальной сети: ответ на broadcast-пакет телефона (UDP 8099)."""

from __future__ import annotations

import asyncio
import json
import socket

import pytest

from app import discovery


def _client() -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setblocking(False)
    s.bind(("127.0.0.1", 0))
    return s


async def test_responder_answers_magic_with_port_and_name():
    transport = await discovery.start("0.4.2", 8080, listen_port=0)
    assert transport is not None
    port = transport.get_extra_info("socket").getsockname()[1]
    loop = asyncio.get_running_loop()
    client = _client()
    try:
        await loop.sock_sendto(client, discovery.MAGIC, ("127.0.0.1", port))
        raw = await asyncio.wait_for(loop.sock_recv(client, 2048), 2)
        answer = json.loads(raw.decode("ascii"))
        assert answer["app"] == "wibemusic"
        assert answer["version"] == "0.4.2"
        assert answer["port"] == 8080
        assert answer["name"]
    finally:
        client.close()
        transport.close()


async def test_other_packets_are_ignored():
    transport = await discovery.start("0.4.2", 8080, listen_port=0)
    assert transport is not None
    port = transport.get_extra_info("socket").getsockname()[1]
    loop = asyncio.get_running_loop()
    client = _client()
    try:
        await loop.sock_sendto(client, b"hello there", ("127.0.0.1", port))
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(loop.sock_recv(client, 2048), 0.4)
    finally:
        client.close()
        transport.close()


def test_payload_is_ascii_so_kotlin_parses_it_without_encoding():
    raw = discovery.payload("0.4.2", 8080)
    raw.decode("ascii")  # не должно бросать
    assert json.loads(raw)["port"] == 8080


async def test_busy_port_does_not_stop_the_hub():
    first = await discovery.start("0.4.2", 8080, listen_port=0)
    assert first is not None
    port = first.get_extra_info("socket").getsockname()[1]
    try:
        # второй экземпляр на том же порту просто промолчит, а не уронит приложение
        assert await discovery.start("0.4.2", 8080, listen_port=port) is None
    finally:
        first.close()
