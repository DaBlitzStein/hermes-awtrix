"""A small MQTT 3.1.1 publisher for the AWTRIX plugin.

Only what the plugin needs: connect, subscribe, publish (QoS 0 and 1), read
incoming PUBLISH packets and disconnect. Standard library only, so the plugin
installs with no extra packages — the same choice the upstream `mqtt` plugin
makes for its own client.

Why not paho: AWTRIX NG answers every command on `<topic>/result`. Publishing
without reading that answer cannot tell "the broker took it" from "the clock
accepted it", and this plugins' tools report which one happened.
"""

from __future__ import annotations

import os
import socket
import ssl
import struct
import time
from typing import Iterable, List, Optional, Tuple

CONNECT = 1
CONNACK = 2
PUBLISH = 3
PUBACK = 4
SUBSCRIBE = 8
SUBACK = 9
PINGREQ = 12
PINGRESP = 13
DISCONNECT = 14


class MQTTError(RuntimeError):
    """Any protocol or connection failure, with the server's reason when known."""


def _encode_length(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n % 128
        n //= 128
        if n:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _encode_string(value: str) -> bytes:
    raw = value.encode("utf-8")
    if len(raw) > 65535:
        raise MQTTError("MQTT string longer than 65535 bytes")
    return struct.pack("!H", len(raw)) + raw


def _decode_string(buf: bytes, offset: int) -> Tuple[str, int]:
    if offset + 2 > len(buf):
        raise MQTTError("truncated string length")
    (length,) = struct.unpack_from("!H", buf, offset)
    offset += 2
    if offset + length > len(buf):
        raise MQTTError("truncated string body")
    return buf[offset:offset + length].decode("utf-8", "replace"), offset + length


class MQTTClient:
    def __init__(self, host: str, port: int = 1883, *, username: Optional[str] = None,
                 password: Optional[str] = None, client_id: Optional[str] = None,
                 use_tls: bool = False, ca_file: Optional[str] = None,
                 keepalive: int = 60, timeout: float = 5.0):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.client_id = client_id or "hermes-awtrix-" + os.urandom(3).hex()
        self.use_tls = use_tls
        self.ca_file = ca_file
        self.keepalive = keepalive
        self.timeout = timeout
        self._sock: Optional[socket.socket] = None
        self._packet_id = 0
        self._buffer = b""
        self.pending: List[Tuple[str, str]] = []

    # -- wire helpers -----------------------------------------------------
    def _next_packet_id(self) -> int:
        self._packet_id = (self._packet_id % 65535) + 1
        return self._packet_id

    def _send(self, packet_type: int, flags: int, body: bytes) -> None:
        if self._sock is None:
            raise MQTTError("not connected")
        header = bytes([(packet_type << 4) | flags]) + _encode_length(len(body))
        self._sock.sendall(header + body)

    def _recv_exact(self, n: int) -> bytes:
        assert self._sock is not None
        chunks = []
        remaining = n
        while remaining:
            chunk = self._sock.recv(remaining)
            if not chunk:
                raise MQTTError("broker closed the connection")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _read_packet(self) -> Tuple[int, int, bytes]:
        first = self._recv_exact(1)[0]
        packet_type = first >> 4
        flags = first & 0x0F
        multiplier = 1
        length = 0
        for _ in range(4):
            byte = self._recv_exact(1)[0]
            length += (byte & 0x7F) * multiplier
            if not byte & 0x80:
                break
            multiplier *= 128
        else:
            raise MQTTError("malformed remaining length")
        return packet_type, flags, self._recv_exact(length) if length else b""

    # -- public API -------------------------------------------------------
    def connect(self) -> None:
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        if self.use_tls:
            # Verification stays on. A self-signed broker certificate needs its CA
            # passed in AWTRIX_MQTT_CA; there is deliberately no "skip checks" switch.
            context = ssl.create_default_context(cafile=self.ca_file or None)
            sock = context.wrap_socket(sock, server_hostname=self.host)
        sock.settimeout(self.timeout)
        self._sock = sock

        flags = 0x02  # clean session
        payload = _encode_string(self.client_id)
        if self.username:
            flags |= 0x80
            payload += _encode_string(self.username)
        if self.password:
            flags |= 0x40
            payload += _encode_string(self.password)
        body = _encode_string("MQTT") + bytes([4, flags]) + struct.pack("!H", self.keepalive) + payload
        self._send(CONNECT, 0, body)

        try:
            packet_type, _, response = self._read_packet()
        except socket.timeout as exc:
            raise MQTTError("broker did not answer CONNECT in time") from exc
        if packet_type != CONNACK or len(response) != 2:
            raise MQTTError("expected CONNACK, got packet type %d" % packet_type)
        if response[1] != 0:
            raise MQTTError(_connack_reason(response[1]))

    def subscribe(self, topic: str) -> None:
        packet_id = self._next_packet_id()
        body = struct.pack("!H", packet_id) + _encode_string(topic) + bytes([0])
        self._send(SUBSCRIBE, 0x02, body)
        while True:
            packet_type, flags, response = self._read_packet()
            if packet_type == SUBACK:
                if len(response) < 2 or struct.unpack_from("!H", response, 0)[0] != packet_id:
                    raise MQTTError("unexpected SUBACK")
                return
            if packet_type == PUBLISH:
                # A retained message can share the read with the SUBACK; keep it
                # for wait_for instead of dropping it here.
                self.pending.append(self._handle_publish(flags, response))
            # Anything else is not our answer (rare, but legal).

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        body = _encode_string(topic)
        packet_id = None
        if qos > 0:
            packet_id = self._next_packet_id()
            body += struct.pack("!H", packet_id)
        body += payload.encode("utf-8")
        flags = (qos << 1) | (1 if retain else 0)
        self._send(PUBLISH, flags, body)
        if qos == 1:
            while True:
                packet_type, _, response = self._read_packet()
                if packet_type == PUBACK:
                    if len(response) >= 2 and struct.unpack_from("!H", response, 0)[0] == packet_id:
                        return
                elif packet_type == PINGRESP:
                    continue

    def _handle_publish(self, flags: int, body: bytes) -> Tuple[str, str]:
        """Decode an incoming PUBLISH, acknowledge QoS 1, return (topic, text)."""
        topic, offset = _decode_string(body, 0)
        qos = (flags >> 1) & 0x03
        if qos > 0:
            packet_id = struct.unpack_from("!H", body, offset)[0]
            offset += 2
            self._send(PUBACK, 0, struct.pack("!H", packet_id))
        return topic, body[offset:].decode("utf-8", "replace")

    def wait_for(self, topics: Iterable[str], timeout: float) -> List[Tuple[str, str]]:
        """Return the first PUBLISH matching *topics*, or [] after *timeout*."""
        wanted = list(topics)
        deadline = time.monotonic() + timeout
        while True:
            if self.pending:
                topic, text = self.pending.pop(0)
                if not wanted or any(_matches(topic, pattern) for pattern in wanted):
                    return [(topic, text)]
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return []
            assert self._sock is not None
            self._sock.settimeout(min(remaining, self.timeout))
            try:
                packet_type, flags, body = self._read_packet()
            except socket.timeout:
                return []
            if packet_type == PUBLISH:
                topic, text = self._handle_publish(flags, body)
                if not wanted or any(_matches(topic, pattern) for pattern in wanted):
                    return [(topic, text)]
            elif packet_type == PINGRESP:
                continue

    def disconnect(self) -> None:
        if self._sock is None:
            return
        try:
            self._send(DISCONNECT, 0, b"")
        except OSError:
            pass
        try:
            self._sock.close()
        finally:
            self._sock = None

    def __enter__(self) -> "MQTTClient":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.disconnect()


def _matches(topic: str, pattern: str) -> bool:
    if pattern == topic:
        return True
    p_parts = pattern.split("/")
    t_parts = topic.split("/")
    for index, part in enumerate(p_parts):
        if part == "#":
            return True
        if index >= len(t_parts):
            return False
        if part != "+" and part != t_parts[index]:
            return False
    return len(p_parts) == len(t_parts)


def _connack_reason(code: int) -> str:
    return {
        1: "unacceptable protocol version",
        2: "client identifier rejected",
        3: "server unavailable",
        4: "bad user name or password",
        5: "not authorised",
    }.get(code, "connection refused (code %d)" % code)
