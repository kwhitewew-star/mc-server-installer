"""Minimal RCON client (the Source RCON protocol Minecraft servers speak when enable-rcon=true)."""

from __future__ import annotations

import socket
import struct
import threading


class RconError(Exception):
    pass


class Rcon:
    AUTH, CMD, RESP = 3, 2, 0

    def __init__(self, host: str, port: int, password: str, timeout: float = 5.0):
        self.host, self.port, self.password, self.timeout = host, port, password, timeout
        self.sock: socket.socket | None = None
        self._id = 0
        self._lock = threading.Lock()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *a):
        self.close()

    def connect(self) -> None:
        if not self.password:
            raise RconError("RCON password is empty")
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as e:
            raise RconError(f"cannot connect to RCON at {self.host}:{self.port}: {e}") from e
        self._send(self.AUTH, self.password)
        for _i in range(3):                             # some servers send an empty response first
            got, kind, _b = self._recv()
            if kind == 2:                               # SERVERDATA_AUTH_RESPONSE
                if got == -1:
                    self.close()
                    raise RconError("wrong RCON password")
                return
        self.close()
        raise RconError("no RCON login answer")

    def close(self) -> None:
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def _send(self, kind: int, body: str) -> int:
        assert self.sock
        self._id += 1
        data = struct.pack("<ii", self._id, kind) + body.encode("utf-8") + b"\0\0"
        self.sock.sendall(struct.pack("<i", len(data)) + data)
        return self._id

    def _read(self, n: int) -> bytes:
        assert self.sock
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise RconError("RCON connection closed")
            buf += chunk
        return buf

    def _recv(self) -> tuple[int, int, str]:
        (size,) = struct.unpack("<i", self._read(4))
        if size < 10 or size > 1 << 20:
            raise RconError("bad RCON packet")
        data = self._read(size)
        rid, kind = struct.unpack("<ii", data[:8])
        return rid, kind, data[8:-2].decode("utf-8", "replace")

    def command(self, cmd: str) -> str:
        with self._lock:
            if not self.sock:
                self.connect()
            try:
                self._send(self.CMD, cmd)
                _rid, _k, body = self._recv()
                return body
            except (OSError, RconError):
                self.close()
                raise
