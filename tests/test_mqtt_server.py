"""Tests for the embedded EcoFlow Local MQTT TLS server."""

from __future__ import annotations

import asyncio
import json
import ssl
import sys
from pathlib import Path

import pytest

# Allow importing mqtt_server directly without requiring Home Assistant installed
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "ecoflow_local"))

from mqtt_server import (
    EcoFlowMqttServer,
    _encode_utf8,
    _encode_varint,
    ensure_self_signed_cert,
    is_peer_allowed,
    parse_allowed_networks,
    parse_allowed_serials,
)


def _build_connect_v5(client_id: str) -> bytes:
    body = bytearray()
    body.extend(_encode_utf8("MQTT"))
    body.append(5)  # protocol version 5
    body.append(0x02)  # clean start
    body.extend((90).to_bytes(2, "big"))  # keepalive
    body.append(0)  # properties length = 0
    body.extend(_encode_utf8(client_id))
    return b"\x10" + _encode_varint(len(body)) + bytes(body)


def _build_connect_v4(client_id: str) -> bytes:
    body = bytearray()
    body.extend(_encode_utf8("MQTT"))
    body.append(4)  # protocol version 3.1.1
    body.append(0x02)
    body.extend((60).to_bytes(2, "big"))
    body.extend(_encode_utf8(client_id))
    return b"\x10" + _encode_varint(len(body)) + bytes(body)


def _build_subscribe_v5(pkt_id: int, topic: str, qos: int = 0) -> bytes:
    body = bytearray(pkt_id.to_bytes(2, "big"))
    body.append(0)  # properties length = 0
    body.extend(_encode_utf8(topic))
    body.append(qos)
    return b"\x82" + _encode_varint(len(body)) + bytes(body)


def _build_publish_v5(topic: str, payload: bytes) -> bytes:
    body = bytearray(_encode_utf8(topic))
    body.append(0)  # properties length = 0
    body.extend(payload)
    return b"\x30" + _encode_varint(len(body)) + bytes(body)


def test_cert_generation(tmp_path: Path) -> None:
    cert_path, key_path = ensure_self_signed_cert(tmp_path / "certs")
    assert cert_path.exists()
    assert key_path.exists()
    # Second call reuses existing files
    c2, k2 = ensure_self_signed_cert(tmp_path / "certs")
    assert c2 == cert_path and k2 == key_path


def test_mqtt_v5_end_to_end(tmp_path: Path) -> None:
    async def _run() -> None:
        cert_path, key_path = ensure_self_signed_cert(tmp_path / "certs")
        received: list[tuple[str, str, bytes]] = []
        connected: list[str] = []
        disconnected: list[str] = []

        server = EcoFlowMqttServer(
            host="127.0.0.1",
            port=0,
            cert_path=cert_path,
            key_path=key_path,
            on_message=lambda cid, t, p: received.append((cid, t, p)),
            on_connect=lambda cid: connected.append(cid),
            on_disconnect=lambda cid: disconnected.append(cid),
        )
        await server.start()
        try:
            client_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            client_ssl.check_hostname = False
            client_ssl.verify_mode = ssl.CERT_NONE

            reader, writer = await asyncio.open_connection(
                "127.0.0.1", server.port, ssl=client_ssl, server_hostname="mqtt-e.ecoflow.com"
            )

            # 1. CONNECT v5 -> CONNACK v5
            writer.write(_build_connect_v5("R331TEST0001"))
            await writer.drain()
            connack = await asyncio.wait_for(reader.readexactly(5), timeout=3)
            assert connack == b"\x20\x03\x00\x00\x00"
            assert connected == ["R331TEST0001"]
            assert server.is_connected("R331TEST0001")

            # 2. SUBSCRIBE -> SUBACK
            writer.write(_build_subscribe_v5(1, "/sys/80/R331TEST0001/thing/property/set", 0))
            await writer.drain()
            suback = await asyncio.wait_for(reader.readexactly(6), timeout=3)
            assert suback == b"\x90\x04\x00\x01\x00\x00"

            # 3. Client PUBLISH -> server callback
            telemetry = json.dumps({"typeCode": "pdStatus", "params": {"soc": 85}}).encode()
            writer.write(_build_publish_v5("/sys/80/R331TEST0001/thing/property/post", telemetry))
            await writer.drain()
            await asyncio.sleep(0.05)
            assert len(received) == 1
            assert received[0][0] == "R331TEST0001"
            assert received[0][1] == "/sys/80/R331TEST0001/thing/property/post"
            assert json.loads(received[0][2])["params"]["soc"] == 85

            # 4. PINGREQ -> PINGRESP
            writer.write(b"\xc0\x00")
            await writer.drain()
            pingresp = await asyncio.wait_for(reader.readexactly(2), timeout=3)
            assert pingresp == b"\xd0\x00"

            # 5. Server -> Client PUBLISH (SET command)
            cmd = json.dumps({"id": 42, "operateType": "lcdCfg", "params": {"delayOff": 60}}).encode()
            ok = await server.publish("R331TEST0001", "/sys/80/R331TEST0001/thing/property/set", cmd, qos=1)
            assert ok is True
            hdr = await asyncio.wait_for(reader.readexactly(1), timeout=3)
            assert (hdr[0] >> 4) == 3  # PUBLISH
            # Read remaining length (single byte for this small packet)
            rem_len = (await reader.readexactly(1))[0]
            pkt_body = await reader.readexactly(rem_len)
            assert b"/sys/80/R331TEST0001/thing/property/set" in pkt_body
            assert b'"delayOff": 60' in pkt_body or b'"delayOff":60' in pkt_body

            # 6. DISCONNECT
            writer.write(b"\xe0\x00")
            await writer.drain()
            writer.close()
            await asyncio.sleep(0.05)
            assert disconnected == ["R331TEST0001"]
        finally:
            await server.stop()

    asyncio.run(_run())


def test_mqtt_v4_connect(tmp_path: Path) -> None:
    async def _run() -> None:
        cert_path, key_path = ensure_self_signed_cert(tmp_path / "certs")
        server = EcoFlowMqttServer(
            host="127.0.0.1",
            port=0,
            cert_path=cert_path,
            key_path=key_path,
            on_message=lambda *_: None,
        )
        await server.start()
        try:
            client_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            client_ssl.check_hostname = False
            client_ssl.verify_mode = ssl.CERT_NONE
            reader, writer = await asyncio.open_connection(
                "127.0.0.1", server.port, ssl=client_ssl
            )
            writer.write(_build_connect_v4("R331V4"))
            await writer.drain()
            connack = await asyncio.wait_for(reader.readexactly(4), timeout=3)
            assert connack == b"\x20\x02\x00\x00"
            writer.close()
        finally:
            await server.stop()

    asyncio.run(_run())


def test_stop_does_not_deadlock_with_active_client(tmp_path: Path) -> None:
    async def _run() -> None:
        cert_path, key_path = ensure_self_signed_cert(tmp_path / "certs")
        server = EcoFlowMqttServer(
            host="127.0.0.1",
            port=0,
            cert_path=cert_path,
            key_path=key_path,
            on_message=lambda *_: None,
        )
        await server.start()
        client_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client_ssl.check_hostname = False
        client_ssl.verify_mode = ssl.CERT_NONE
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", server.port, ssl=client_ssl
        )
        # Empty client_id in MQTT v5 should receive Assigned Client Identifier (0x12)
        writer.write(_build_connect_v5(""))
        await writer.drain()
        hdr = await asyncio.wait_for(reader.readexactly(2), timeout=3)
        assert hdr[0] == 0x20
        body = await asyncio.wait_for(reader.readexactly(hdr[1]), timeout=3)
        assert body[0:2] == b"\x00\x00"
        assert b"\x12" in body[2:]

        # Keep client open and verify server.stop() finishes promptly without deadlock
        await asyncio.wait_for(server.stop(), timeout=3)
        writer.close()

    asyncio.run(_run())


def test_parse_allowed_networks_and_serials() -> None:
    nets = parse_allowed_networks("192.168.1.50, 192.168.1.1/32, 10.0.0.0/24")
    assert len(nets) == 3
    assert is_peer_allowed("192.168.1.50", nets)
    assert is_peer_allowed("::ffff:192.168.1.50", nets)
    assert is_peer_allowed("192.168.1.1", nets)
    assert is_peer_allowed("10.0.0.42", nets)
    assert not is_peer_allowed("192.168.1.99", nets)
    assert not is_peer_allowed("not-an-ip", nets)

    with pytest.raises(ValueError):
        parse_allowed_networks("")
    with pytest.raises(ValueError):
        parse_allowed_networks("0.0.0.0/0")
    with pytest.raises(ValueError):
        parse_allowed_networks("::/0")
    with pytest.raises(ValueError):
        parse_allowed_networks("not-a-network")

    serials = parse_allowed_serials("r331test0001, R331TEST0002")
    assert serials == frozenset({"R331TEST0001", "R331TEST0002"})
    with pytest.raises(ValueError):
        parse_allowed_serials("   ")


def test_rejects_unauthorized_peer_ip(tmp_path: Path) -> None:
    async def _run() -> None:
        cert_path, key_path = ensure_self_signed_cert(tmp_path / "certs")
        received: list[tuple[str, str, bytes]] = []
        connected: list[str] = []

        # Allow only 192.0.2.1 (TEST-NET-1), so 127.0.0.1 must be rejected
        server = EcoFlowMqttServer(
            host="127.0.0.1",
            port=0,
            cert_path=cert_path,
            key_path=key_path,
            on_message=lambda cid, t, p: received.append((cid, t, p)),
            on_connect=lambda cid: connected.append(cid),
            allowed_networks=parse_allowed_networks("192.0.2.1"),
        )
        await server.start()
        try:
            client_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            client_ssl.check_hostname = False
            client_ssl.verify_mode = ssl.CERT_NONE

            reader, writer = await asyncio.open_connection(
                "127.0.0.1", server.port, ssl=client_ssl
            )
            writer.write(_build_connect_v5("R331ROGUE"))
            try:
                await writer.drain()
            except (ConnectionResetError, BrokenPipeError):
                pass
            data = await asyncio.wait_for(reader.read(16), timeout=3)
            assert data == b""
            assert connected == []
            assert received == []
            assert not server.is_connected("R331ROGUE")
            writer.close()
        finally:
            await server.stop()

    asyncio.run(_run())


def test_rejects_unauthorized_client_id_without_dropping_existing(tmp_path: Path) -> None:
    async def _run() -> None:
        cert_path, key_path = ensure_self_signed_cert(tmp_path / "certs")
        server = EcoFlowMqttServer(
            host="127.0.0.1",
            port=0,
            cert_path=cert_path,
            key_path=key_path,
            on_message=lambda *_: None,
            allowed_networks=parse_allowed_networks("127.0.0.1"),
            allowed_client_ids=["R331ALLOWED"],
        )
        await server.start()
        try:
            client_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            client_ssl.check_hostname = False
            client_ssl.verify_mode = ssl.CERT_NONE

            r1, w1 = await asyncio.open_connection("127.0.0.1", server.port, ssl=client_ssl)
            w1.write(_build_connect_v5("R331ALLOWED"))
            await w1.drain()
            assert await asyncio.wait_for(r1.readexactly(5), timeout=3) == b"\x20\x03\x00\x00\x00"

            r2, w2 = await asyncio.open_connection("127.0.0.1", server.port, ssl=client_ssl)
            w2.write(_build_connect_v5("R331ROGUE"))
            await w2.drain()
            # MQTT v5 CONNACK Not Authorized (0x87)
            assert await asyncio.wait_for(r2.readexactly(5), timeout=3) == b"\x20\x03\x00\x87\x00"
            assert not server.is_connected("R331ROGUE")
            assert server.is_connected("R331ALLOWED")
            w2.close()
            w1.close()
        finally:
            await server.stop()

    asyncio.run(_run())
