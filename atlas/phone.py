"""Single-owner, read-only browser calls behind a private HTTPS reverse proxy."""
from datetime import datetime
from hashlib import sha256
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
from threading import Lock, Thread
from time import time
import re

from .assistant import Assistant, paused
from .audio import Audio
from .config import Settings
from .model import Ollama
from .radar import Radar
from .intent import control
from .runtime import inference_slot
from .store import Store

MODEL = Path("data/vosk-model-small-es-0.42")
MAX_PCM = 16000 * 2 * 16


def notify(topic):
    if not re.fullmatch("[a-f0-9]{48}", topic):
        raise ValueError("Tema incorrecto")
    conn = HTTPSConnection("ntfy.sh", timeout=12)
    try:
        conn.request("POST", "/" + topic, b"Abre tu marcador privado para responder.",
                     {"Title": "ATLAS quiere hablar contigo", "Priority": "default", "Cache": "no"})
        with conn.getresponse() as r:
            if r.status != 200:
                raise RuntimeError("Aviso rechazado")
    finally:
        conn.close()


class Alerts:
    def __init__(self, radar, topic, send=notify):
        self.radar, self.topic, self.send = radar, topic, send

    def tick(self, now):
        if not 10 <= now.hour < 20 or paused(self.radar.store):
            return False
        rows = self.radar.store.queries("SELECT value FROM radar_cache WHERE id='phone'")
        state = json.loads(rows[0]["value"]) if rows else {}
        today = now.date().isoformat()
        if state.get("date") == today:
            return False
        leads = self.radar.leads()
        keys = [sha256(i["key"].encode()).hexdigest() for i in leads if not i["remote"]]
        seen = set(state.get("seen", []))
        new = [k for k in keys if k not in seen]
        if not new:
            return False
        self.send(self.topic)
        with self.radar.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO radar_cache VALUES ('phone',?,?)",
                       (int(time()), json.dumps({"date": today, "first": new[0], "seen": sorted(seen.union(keys))})))
        return True


def monitor(alerts):
    from time import sleep
    while True:
        try:
            if alerts.tick(datetime.now()):
                print("Aviso enviado. No se ha compartido la ficha.", flush=True)
        except Exception:
            print("No se pudo completar el aviso. Se reintentará más tarde.", flush=True)
            sleep(3300)
        sleep(300)


class Call:
    def __init__(self, radar, gateway):
        self.bot = Assistant(radar, gateway)
        self.audio = Audio()
        self.audio.cinema = True
        self.asr = None
        self.lock = Lock()
        self.session = None
        self.last = 0

    def transcribe(self, pcm):
        from vosk import Model, KaldiRecognizer, SetLogLevel
        with inference_slot():
            if self.asr is None:
                SetLogLevel(-1)
                self.asr = Model(str(MODEL))
            decoder = KaldiRecognizer(self.asr, 16000)
            decoder.AcceptWaveform(pcm)
            return json.loads(decoder.FinalResult()).get("text", "")

    def reply(self, action, session, pcm):
        with self.lock:
            if paused(self.bot.store):
                raise RuntimeError("Gaming")
            if action == "/start":
                self.bot.history.clear()
                rows = self.bot.store.queries("SELECT value FROM radar_cache WHERE id='phone'")
                wanted = json.loads(rows[0]["value"]).get("first") if rows else None
                leads = self.bot.radar.leads()
                self.bot.position = next((i for i, lead in enumerate(leads)
                                          if sha256(lead["key"].encode()).hexdigest() == wanted), 0)
                self.session = session
                text = ""
                response = ("Soy Atlas. " + self.bot.answer("informe breve")
                            if leads else
                            "Soy Atlas. Estoy en línea. El radar está vacío. ¿Qué quieres revisar?")
            else:
                if session != self.session or time() - self.last > 600:
                    raise ValueError("Sesión caducada")
                if action == "/end":
                    self.session = None
                    self.bot.history.clear()
                    return "", "", b""
                text = self.transcribe(pcm)
                action = control(text)
                if action == "end":
                    self.session = None
                    self.bot.history.clear()
                    return "", "", b""
                if not text or action == "pause":
                    self.last = time()
                    return "", "", b""
                response = self.bot.answer(text)
            self.last = time()
            with inference_slot():
                return text, response, self.audio._synthesize(response)


def handler(call, token):
    page = Path(__file__).with_name("phone.html").read_bytes()

    class Phone(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(20)

        def send_data(self, status, data=b"", mime="text/plain"):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.send_data(200, page, "text/html; charset=utf-8") if self.path == "/" else self.send_data(404)

        def do_POST(self):
            import base64
            if self.path not in {"/start", "/turn", "/end"}:
                return self.send_data(404)
            auth = self.headers.get("Authorization", "")
            session = self.headers.get("X-Call", "")
            if not secrets.compare_digest(auth.encode(), ("Bearer " + token).encode()):
                return self.send_data(403)
            if not re.fullmatch("[0-9a-f]{32}", session):
                return self.send_data(400)
            if self.headers.get("Transfer-Encoding"):
                return self.send_data(400)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not (0 < n <= MAX_PCM and n % 2 == 0 if self.path == "/turn" else n == 0):
                    return self.send_data(413)
                pcm = self.rfile.read(n)
                if len(pcm) != n:
                    raise ValueError()
                heard, answer, wav = call.reply(self.path, session, pcm)
            except ValueError:
                return self.send_data(409)
            except Exception:
                return self.send_data(503)
            obj = {"heard": heard, "text": answer, "audio": base64.b64encode(wav).decode(),
                   "ended": call.session is None}
            self.send_data(200, json.dumps(obj).encode(), "application/json")
    return Phone


def main():
    import qrcode
    settings = Settings.load(None)
    radar = Radar(Store(settings.data_dir))
    call = Call(radar, Ollama(settings))
    if not call.audio.piper_path or not MODEL.joinpath("am/final.mdl").is_file():
        raise SystemExit("Faltan modelos. Usa LLAMADAS.cmd.")
    url = input("URL HTTPS privada de Tailscale Serve > ").strip().rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9.-]+\.ts\.net", url):
        raise SystemExit("Usa la dirección HTTPS de tu PC sin ruta ni puerto.")
    token = secrets.token_urlsafe(32)
    server = ThreadingHTTPServer(("127.0.0.1", 8765), handler(call, token))
    weekly = input("¿Actualizar automáticamente el registro y las webs cada semana? [s/N] ").strip().lower() == "s"
    if input("¿Activar avisos genéricos en ntfy.sh? [s/N] ").strip().lower() == "s":
        path = settings.data_dir / "ntfy-topic.txt"
        if not path.exists():
            path.write_text(secrets.token_hex(24), encoding="ascii")
        topic = path.read_text(encoding="ascii").strip()
        print("Suscríbete en ntfy a este tema aleatorio. Es público, evita compartirlo:", topic)
        input("Cuando esté listo, pulsa Intro. El primer lote también puede generar un aviso.")
        Thread(target=monitor, args=(Alerts(radar, topic),), daemon=True).start()
    if weekly:
        from .desk import watch
        Thread(target=watch, args=(radar, radar.refresh), daemon=True).start()
    qr = qrcode.QRCode(border=4)
    qr.add_data(url + "#" + token)
    qr.print_ascii(invert=True)
    print("Escanea en privado al iniciar el servidor. El QR da acceso hasta cerrar esta ventana.")
    print("Listo. Ctrl+C para terminar y revocar el QR.")
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
