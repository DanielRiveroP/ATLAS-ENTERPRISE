from datetime import datetime
import asyncio
import base64
from io import BytesIO
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4
import wave

from atlas import sip
from sip.prepare import profile


class SipTest(unittest.TestCase):
    def test_only_one_per_local_day(self):
        day = "2026-12-21"
        self.assertFalse(sip.due(datetime(2026, 12, 21, 9), day, None))
        self.assertFalse(sip.due(datetime(2026, 12, 21, 20), day, None))
        self.assertFalse(sip.due(datetime(2026, 12, 21, 12), "2026-12-20", None))
        self.assertTrue(sip.due(datetime(2026, 12, 21, 12), day, None))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(sip.reserve(Path(tmp), day))
            self.assertFalse(sip.reserve(Path(tmp), day))

    def test_outbound_spool(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("tmp", "outgoing"):
                (root / name).mkdir()
            ident = uuid4()
            data = sip.enqueue("owner", ident, root).read_text()
            self.assertIn("PJSIP/atlas/sip:owner@sip.linphone.org\n", data)
            self.assertIn("MaxRetries: 0", data)
            self.assertIn(f"{ident},127.0.0.1:19092", data)
            for bad in ["+34999999999", "123", "user@example.org", "bob\nData: 1", "test;transport=udp"]:
                with self.assertRaises(ValueError):
                    sip.enqueue(bad, ident, root)

    def test_config(self):
        d = {"caller": "mybot", "owner": "owner", "host": "atlas.mine.workers.dev", "key": "a"*40}
        self.assertEqual(sip.validate(d), d)
        for k, v in [("host", "malicious.example"), ("caller", "owner"), ("key", "")]:
            with self.assertRaises(ValueError):
                sip.validate({**d, k: v})
        p = profile("mybot", "Example_ONLY_123", "8.8.8.8")
        self.assertIn("verify_server=yes", p)
        self.assertIn("media_encryption_optimistic=no", p)
        self.assertIn(r"5061\;transport=tls\;lr", p)
        with self.assertRaises(ValueError):
            profile("mybot", "bad\n[section]", "8.8.8.8")

    def test_cut_and_send_audio(self):
        frame = struct.pack("<160h", *([2800]*160))
        det = sip.Detector()
        for _ in range(7):
            self.assertEqual(det.feed(frame, True), (False, None))
        self.assertTrue(det.feed(frame, True)[0])
        for _ in range(36):
            _, pcm = det.feed(sip.SILENCE, False)
        self.assertTrue(pcm.startswith(frame*8))
        with wave.open(BytesIO(base64.b64decode(sip.pcm_wav(pcm))), "rb") as wav:
            self.assertEqual(wav.getframerate(), 8000)
            self.assertEqual(wav.readframes(wav.getnframes()), pcm)

    def test_silence_and_hangup_skip_synthesis(self):
        voice = sip.Voice({})
        voice.audio = Mock()
        with patch("atlas.sip.post", side_effect=[{"ended": False}, {"ended": True}]):
            self.assertEqual(voice.turn(sip.SILENCE), b"")
            self.assertIsNone(voice.turn(sip.SILENCE))
        voice.audio._synthesize.assert_not_called()


class SocketTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_loopback(self):
        # Exercise the TCP protocol on an ephemeral port with no SIP client.
        done = asyncio.Event()
        frames = []
        voice = Mock()
        voice.turn.return_value = None

        async def handler(reader, writer):
            frames.append(await sip.packet(reader))
            await sip.bridge(reader, writer, voice, b"a"*3200)
            writer.close()
            done.set()

        async with await asyncio.start_server(handler, "127.0.0.1", 0) as server:
            reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
            ident = uuid4().bytes
            writer.write(b"\x01\x00\x10" + ident)
            self.assertEqual(await asyncio.wait_for(sip.packet(reader), 2), (16, b"a"*320))
            writer.write((b"\x10\x01\x40"+b"\x00\x0c"*160)*12 + (b"\x10\x01\x40"+sip.SILENCE)*36)
            await writer.drain()
            await asyncio.wait_for(done.wait(), 4)
            self.assertEqual(frames, [(1, ident)])
            voice.turn.assert_called_once()
            writer.close()
            await writer.wait_closed()
