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
from sip.prepare import profile, dialplan, SERVICE


class SipTest(unittest.TestCase):
    def test_daily_report_separate_from_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for month in (1, 7):
                now = datetime(2027, month, 5, 16)
                day = now.date().isoformat()
                batch = {"date": day, "event": 1}
                self.assertIsNone(sip.daily_slot(folder, now, 0))
                self.assertIsNone(sip.daily_slot(folder, now.replace(hour=15), -1))
                self.assertIsNone(sip.slot(folder, now.replace(hour=15), batch, -1))
                self.assertTrue(sip.reserve(folder, day + "-1"))
                marker = sip.daily_slot(folder, now, 1)
                self.assertEqual(marker, "brief-" + day)
                self.assertTrue(sip.reserve(folder, marker))
                self.assertIsNone(sip.daily_slot(folder, now.replace(minute=15), -1))
                self.assertIsNone(sip.slot(folder, now, batch, -1))

    def test_brief_offline(self):
        voice = sip.Voice({})
        with patch.object(sip, "post", side_effect=OSError), patch.object(voice, "speak") as speak:
            voice.briefing()
            self.assertIn("pendiente", speak.call_args.args[0])

    def test_owner_route(self):
        config = {"caller":"mybot", "owner":"user.one", "incoming_id":str(uuid4())}
        route = dialplan(config)
        self.assertIn("exten => mybot,1", route)
        self.assertIn("^user[.]one$", route)
        self.assertIn("^sip[.]linphone[.]org$", route)
        self.assertIn("AudioSocket("+config["incoming_id"]+",127.0.0.1:19093)", route)
        with self.assertRaises(ValueError):
            dialplan({**config, "owner":"bad*"})

    def test_seventh_relevant_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = datetime(2026, 12, 21, 18)
            for i in range(6):
                p = Path(tmp)/("attempt-2026-12-21-"+str(i))
                p.touch()
                import os
                os.utime(p, (1,1))
            event = {"date":"2026-12-21", "event":7}
            self.assertTrue(sip.slot(Path(tmp), now, event, -1))
            self.assertIsNone(sip.slot(Path(tmp), now, event, 6))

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
    async def test_long_active_call_and_unanswered_silence(self):
        # A controlled clock tests long conversations without making a real call.
        from unittest.mock import AsyncMock
        reader = asyncio.StreamReader()
        writer = Mock()
        writer.drain = AsyncMock()
        voice = Mock()
        voice.turn.return_value = b"v"*320
        voice.speak.return_value = b"a"*320
        now = [0]
        task = asyncio.create_task(sip.bridge(reader, writer, voice, b"", lambda: now[0]))
        async def until(predicate):
            for _ in range(150):
                if predicate():
                    return
                await asyncio.sleep(.01)
            self.fail("Audio did not advance")
        try:
            await until(lambda: writer.write.called)
            for i in range(1,7):
                now[0] = i*120
                reader.feed_data((b"\x10\x01\x40"+b"\x00\x0c"*160)*12 +
                                 (b"\x10\x01\x40"+sip.SILENCE)*36)
                await until(lambda: voice.turn.call_count == i)
                await asyncio.sleep(.06)
                self.assertFalse(task.done())
            voice.speak.assert_not_called()
            now[0] += 181
            await until(lambda: voice.speak.called)
            await asyncio.sleep(.08)
            self.assertFalse(task.done())
            now[0] += 61
            await asyncio.wait_for(task, 2)
            voice.speak.assert_called_once()
            self.assertIn("TimeoutStartSec=infinity", SERVICE)
        finally:
            if not task.done():
                reader.feed_eof()
                await task

    async def test_incoming_call(self):
        ident = uuid4()
        ready = asyncio.Event()
        listeners = {}
        real_server = asyncio.start_server

        async def open_local(callback, address, port):
            server = await real_server(callback, address, 0)
            listeners[port] = server.sockets[0].getsockname()[1]
            ready.set()
            return server

        with patch.object(sip.asyncio, "start_server", open_local), patch.object(sip, "Voice") as voice:
            voice.return_value.speak.return_value = b"v"*320
            service = asyncio.create_task(sip.incoming({"incoming_id":str(ident)}))
            try:
                await asyncio.wait_for(ready.wait(), 3)
                for incoming in (uuid4(), ident):
                    r,w = await asyncio.open_connection("127.0.0.1", listeners[sip.PORT+1])
                    w.write(b"\x01\x00\x10"+incoming.bytes)
                    if incoming == ident:
                        self.assertEqual(await asyncio.wait_for(sip.packet(r), 3), (16,b"v"*320))
                        w.write(b"\x00\x00\x00")
                    else:
                        self.assertEqual(await asyncio.wait_for(r.read(), 3), b"")
                    w.close()
                    await w.wait_closed()
            finally:
                service.cancel()
                await asyncio.gather(service, return_exceptions=True)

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
