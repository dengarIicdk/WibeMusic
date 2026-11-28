"""Обнаружение Hub в домашней сети — чтобы на телефоне не вводить адрес руками.

Приложение шлёт широковещательный UDP-пакет на порт [PORT], Hub отвечает юникостом: имя компьютера,
версию и порт. Адрес сервера телефон берёт из адреса ответа, поэтому это работает с любым сетевым
интерфейсом и не зависит от того, какой у компьютера IP.

Общение одностороннее и без секретов: в ответе только имя и порт, никаких токенов. Отвечаем лишь на
точный запрос [MAGIC], чтобы не участвовать в чужом трафике.
"""

from __future__ import annotations

import asyncio
import json
import logging
import socket

log = logging.getLogger(__name__)

MAGIC = b"WIBEMUSIC-DISCOVER"
PORT = 8099


def payload(version: str, port: int) -> bytes:
    """Ответ телефона: имя компьютера и порт. `ascii` — чтобы разбор на Kotlin не зависел от кодировки."""
    try:
        name = socket.gethostname()
    except OSError:
        name = "WibeMusic"
    return json.dumps({"app": "wibemusic", "version": version, "port": port, "name": name},
                      ensure_ascii=True).encode("ascii")


class _Responder(asyncio.DatagramProtocol):
    def __init__(self, answer: bytes) -> None:
        self.answer = answer
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if data.strip().upper() != MAGIC:
            return
        if self.transport is not None:
            self.transport.sendto(self.answer, addr)

    def error_received(self, exc: Exception) -> None:  # сеть мигнула — не повод падать
        log.debug("discovery udp error: %s", exc)


async def start(version: str, port: int, *, listen_port: int = PORT) -> asyncio.DatagramTransport | None:
    """Поднять отвечающий сокет. Возвращает транспорт для остановки или None, если порт занят."""
    loop = asyncio.get_running_loop()
    try:
        transport, _ = await loop.create_datagram_endpoint(
            lambda: _Responder(payload(version, port)),
            local_addr=("0.0.0.0", listen_port),
            reuse_port=False,
        )
    except OSError as e:  # порт занят другим процессом или запрещён политикой
        log.info("discovery: udp %s не слушается (%s) — телефон найдёт сервер по IP", listen_port, e)
        return None
    log.info("discovery: телефон найдёт сервер сам (udp %s)", listen_port)
    return transport  # type: ignore[return-value]
