"""Personal SIP pilot. Ubuntu 24.04 / Python 3.12 / Asterisk 20."""
import argparse
import asyncio
import base64
from collections import deque
from datetime import datetime
import http.client
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import struct
import tempfile
import time
from uuid import uuid4
import wave
from zoneinfo import ZoneInfo

from .audio import Audio

SPOOL = Path("/var/spool/asterisk")
STATE = Path("/var/lib/atlas-sip")
CONFIG = Path("/etc/atlas-sip.json")
PORT = 19092
SILENCE = bytes(320)
CHECK_SILENCE = 180
WAIT_AFTER_CHECK = 60


def user(name):
    if not re.fullmatch(r"[a-z][a-z0-9._-]{2,62}", name):
        raise ValueError("Nombre Linphone inválido. Usa el identificador de usuario sin dominio.")
    return name


def validate(config):
    if user(config["owner"]) == user(config["caller"]):
        raise ValueError("Las dos cuentas deben ser distintas.")
    if not re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev", config["host"]):
        raise ValueError("Usa el host workers.dev de tu despliegue.")
    if not re.fullmatch("[a-zA-Z0-9_-]{32,128}", config["key"]):
        raise ValueError("ATLAS_KEY inválida.")
    if type(config.get("daily_limit", 1)) is not int or config.get("daily_limit", 1) < -1:
        raise ValueError("Límite inválido.")
    return config


def due(now, event, last):
    today = now.date().isoformat()
    return 10 <= now.hour < 20 and event == today and last != today


def reserve(folder, date):
    try:
        with (folder / ("attempt-" + date)).open("x") as f:
            f.write("reserved\n")
        return True
    except FileExistsError:
        return False


def daily_slot(folder, now, limit):
    """Local Canary time. Retry preparation within the hour, never redial."""
    if limit == 0 or now.hour != 16:
        return None
    marker = "brief-" + now.date().isoformat()
    return None if (folder / ("attempt-" + marker)).exists() else marker


def slot(folder, now, batch, limit):
    """Reserve at most one call per fresh batch. Keep old daily markers valid."""
    day = now.date().isoformat()
    if not due(now, batch.get("date"), None) or limit == 0 or now.hour in (15, 16):
        return None
    event = batch.get("event")
    if event is not None and (type(event) is not int or not 0 < event < 10**14):
        return None
    marker = day if event is None else f"{day}-{event}"
    attempts = list(folder.glob("attempt-" + day + "*"))
    brief = folder / ("attempt-brief-" + day)
    if brief.exists() and now.timestamp() - brief.stat().st_mtime < 3600:
        return None
    if (limit > 0 and len(attempts) >= limit) or (folder / ("attempt-" + marker)).exists():
        return None
    if any(now.timestamp() - p.stat().st_mtime < 3600 for p in attempts):
        return None
    return marker


def enqueue(owner, identifier, spool=SPOOL):
    # No CallerID, SIP URI, port, or application comes from the model or the Worker.
    body = (f"Channel: PJSIP/atlas/sip:{user(owner)}@sip.linphone.org\n"
            "CallerID: ATLAS\nMaxRetries: 0\nWaitTime: 32\nApplication: AudioSocket\n"
            f"Data: {identifier},127.0.0.1:{PORT}\n")
    with tempfile.NamedTemporaryFile(mode="w", dir=spool / "tmp", delete=False) as f:
        f.write(body)
    dest = spool / "outgoing" / f"atlas-{identifier}.call"
    os.replace(f.name, dest)
    return dest


def post(config, route, payload):
    conn = http.client.HTTPSConnection(config["host"], timeout=22)
    try:
        conn.request("POST", "/" + route, json.dumps(payload).encode(),
                     {"Authorization": "Bearer " + config["key"], "Content-Type": "application/json"})
        with conn.getresponse() as r:
            if r.status != 200:
                raise RuntimeError(f"Worker HTTP {r.status}")
            data = json.loads(r.read(16384))
            if not isinstance(data, dict):
                raise ValueError("Respuesta inválida")
            return data
    finally:
        conn.close()


def pcm_wav(pcm):
    out = BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(pcm)
    return base64.b64encode(out.getvalue()).decode("ascii")


class Voice:
    def __init__(self, config):
        self.config = config
        self.position = 0
        self.lead_id = None
        self.history = []
        self.audio = Audio()
        self.audio.piper_path = "/opt/atlas/voice/es_ES-davefx-medium.onnx"
        self.audio.cinema = True

    def turn(self, pcm=None, event=None):
        data = post(self.config, "start" if pcm is None else "turn",
                    {"position": self.position, "history": self.history, "alert": event is not None,
                     "event": event, "leadId": self.lead_id,
                     "pcm": "" if pcm is None else pcm_wav(pcm)})
        if data.get("ended"):
            return None
        text = data.get("text", "")[:440]
        if not text:
            return b""
        self.position = data.get("position", 0)
        self.lead_id = data.get("leadId")
        self.history = (self.history + [[data.get("heard", ""), text]])[-8:]
        return self.speak(text)

    def briefing(self):
        try:
            data = post(self.config, "brief", {})
            text = data["text"][:440]
            if not isinstance(text, str) or not text:
                raise ValueError()
            self.lead_id = data.get("leadId")
            self.history = [["Informe de las cuatro", text]]
        except (KeyError, TypeError, OSError, ValueError, RuntimeError, http.client.HTTPException):
            text = "Son las cuatro. No he podido consultar el radar. El informe queda pendiente."
        return self.speak(text)

    def speak(self, text):
        import audioop  # VM only. Ubuntu 24.04 uses CPython 3.12.
        with wave.open(BytesIO(self.audio._synthesize(text)), "rb") as w:
            if (w.getnchannels(), w.getsampwidth()) != (1, 2):
                raise ValueError("Se necesita PCM mono de 16 bits.")
            return audioop.ratecv(w.readframes(w.getnframes()), 2, 1, w.getframerate(), 8000, None)[0]


class Detector:
    def __init__(self):
        self.pre = deque(maxlen=12)
        self.frames = []
        self.loud = self.quiet = 0

    def feed(self, frame, playing):
        samples = struct.unpack("<160h", frame)
        active = math.sqrt(sum(x*x for x in samples)/160) > (1450 if playing else 620)
        if not self.frames:
            self.pre.append(frame)
            self.loud = self.loud + 1 if active else 0
            if self.loud < (8 if playing else 4):
                return False, None
            self.frames = list(self.pre)
            self.pre.clear()
        else:
            self.frames.append(frame)
        self.quiet = 0 if active else self.quiet + 1
        if self.quiet < 36 and len(self.frames) < 700:
            return True, None
        pcm = b"".join(self.frames)
        self.__init__()
        return True, pcm


async def packet(reader):
    kind, length = struct.unpack("!BH", await reader.readexactly(3))
    if length > 4096:
        raise ValueError("Trama de audio inválida.")
    return kind, await reader.readexactly(length)


async def bridge(reader, writer, voice, greeting, clock=time.monotonic):
    detector, buffer, output = Detector(), bytearray(), bytearray(greeting)
    running = True
    pending = None
    last = clock()
    prompted = False

    async def stream():
        nonlocal running, pending, last, prompted
        while running:
            if pending and pending.done():
                reply = pending.result()
                pending = None
                if reply is None:
                    running = False
                    return
                output.extend(reply)
                last = clock()
            if output or pending:
                last = clock()
            elif prompted and clock() - last >= WAIT_AFTER_CHECK:
                running = False
                return
            elif not prompted and clock() - last >= CHECK_SILENCE:
                prompted = True
                pending = asyncio.create_task(asyncio.to_thread(
                    voice.speak, "¿Sigues ahí? Si quieres continuar, te escucho."))
            frame = bytes(output[:320]).ljust(320, b"\0")
            del output[:320]
            writer.write(b"\x10\x01\x40" + frame)
            await writer.drain()
            await asyncio.sleep(.02)

    async def listen():
        nonlocal pending, last, prompted
        while running:
            kind, data = await packet(reader)
            if kind in (0, 255):
                return
            if kind != 16 or pending:
                continue
            buffer.extend(data)
            while len(buffer) >= 320:
                cut, pcm = detector.feed(buffer[:320], bool(output))
                del buffer[:320]
                if cut:
                    output.clear()
                    prompted = False
                    last = clock()
                if pcm:
                    pending = asyncio.create_task(asyncio.to_thread(voice.turn, pcm))
                    buffer.clear()
                    break

    tasks = [asyncio.create_task(stream()), asyncio.create_task(listen())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            t.result()
    finally:
        if pending:
            tasks.append(pending)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def dial(config, voice, greeting, date=None):
    identifier = uuid4()
    accepted, finished = asyncio.Event(), asyncio.Event()

    async def connect(reader, writer):
        active = False
        try:
            kind, incoming = await asyncio.wait_for(packet(reader), 3)
            if accepted.is_set() or kind != 1 or incoming != identifier.bytes:
                return
            active = True
            accepted.set()
            await bridge(reader, writer, voice, greeting)
        except (OSError, EOFError, ValueError, RuntimeError, http.client.HTTPException):
            print("Audio finalizado o no disponible.")
        finally:
            writer.close()
            if active:
                finished.set()

    async with await asyncio.start_server(connect, "127.0.0.1", PORT):
        if date and not reserve(STATE, date):
            return
        path = enqueue(config["owner"], identifier)
        try:
            await asyncio.wait_for(accepted.wait(), timeout=42)
            print("Canal de audio conectado.", flush=True)
            await finished.wait()
        except TimeoutError:
            print("Sin respuesta al marcar. No se repite.")
            if not date:
                raise SystemExit(2)
        finally:
            path.unlink(missing_ok=True)


async def incoming(config):
    """Only Asterisk on loopback can relay a call with the configured identifier."""
    from uuid import UUID
    expected = UUID(config["incoming_id"]).bytes
    voice = Voice(config)
    greeting = await asyncio.to_thread(voice.speak, "Aquí Atlas. Te escucho.")
    busy = asyncio.Lock()

    async def accept(reader, writer):
        try:
            kind, identifier = await asyncio.wait_for(packet(reader), 3)
            if kind != 1 or identifier != expected or busy.locked():
                return
            async with busy:
                # The outgoing service binds PORT for the duration of a call too.
                async with await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", PORT):
                    session = Voice(config)
                    session.audio = voice.audio
                    await bridge(reader, writer, session, greeting)
        except (OSError, EOFError, ValueError, RuntimeError, http.client.HTTPException):
            pass
        finally:
            writer.close()

    async with await asyncio.start_server(accept, "127.0.0.1", PORT + 1) as service:
        await service.serve_forever()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "test", "poll", "receive"])
    action = parser.parse_args().action
    config = validate(json.loads(CONFIG.read_text()))
    if action == "receive":
        asyncio.run(incoming(config))
        return
    now = datetime.now(ZoneInfo("Atlantic/Canary"))
    today = now.date().isoformat()
    marker = None
    event = None
    if action == "poll":
        limit = config.get("daily_limit", 1)
        if not limit or not due(now, today, None):
            return
        marker = daily_slot(STATE, now, limit)
        if not marker:
            if now.hour in (15, 16):
                return
            batch = post(config, "pending", {})
            marker = slot(STATE, now, batch, limit)
            event = batch.get("event")
            if not marker or not event:
                return
    elif action == "check":
        if "date" not in post(config, "pending", {}):
            raise RuntimeError("Actualiza el Worker de ATLAS antes de probar.")
    if action == "test" and input("Llamar a tu cuenta " + config["owner"] + ". Escribe LLAMAR > ") != "LLAMAR":
        return
    voice = Voice(config)
    greeting = voice.briefing() if marker and event is None else voice.turn(event=event)
    if not greeting:
        raise RuntimeError("Sin locución inicial. No se marca.")
    if action == "check":
        print("Worker y síntesis correctos. No se ha realizado una llamada.")
        return
    asyncio.run(dial(config, voice, greeting, marker))


if __name__ == "__main__":
    main()
