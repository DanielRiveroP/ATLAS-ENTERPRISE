from datetime import datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import Mock, patch

from atlas.phone import Alerts, Call, handler, MAX_PCM
from atlas.intent import control
from atlas.radar import Radar
from atlas.store import Store


class MobileTest(TestCase):
    def test_control_language(self):
        for phrase in ("¡Atlas, para!", "parar", "oye espera un momento",
                       "por favor deja de hablar", "silencio", "detente", "para ya"):
            self.assertEqual(control(phrase), "pause")
        for phrase in ("cuelga", "Atlas, termina la llamada", "vamos a colgar", "corta la llamada"):
            self.assertEqual(control(phrase), "end")
        for phrase in ("no cuelgues", "¿para qué sirve?", "campaña para Tenerife", "no pares"):
            self.assertEqual(control(phrase), "")

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.radar = Radar(Store(Path(tmp.name)))
        self.file = Path(tmp.name) / "in.csv"
        self.file.write_bytes(b"actividad_id;actividad_tipo;actividad_nombre_comercial;direccion_isla_nombre\n"
                              b"1;Kayak;Marca Secreta;Tenerife\n")
        self.radar.refresh(file=self.file, web=False)
        runtime = patch("atlas.runtime.runtime_dir", return_value=Path(tmp.name))
        runtime.start()
        self.addCleanup(runtime.stop)

    def test_alert_window_restart_and_new_names(self):
        send = Mock()
        a = Alerts(self.radar, "topic", send)
        self.assertFalse(a.tick(datetime(2026, 1, 1, 9)))
        self.radar.store.gaming(True)
        self.assertFalse(a.tick(datetime(2026, 1, 1, 13)))
        self.radar.store.gaming(False)
        self.assertTrue(a.tick(datetime(2026, 1, 1, 13)))
        self.assertFalse(Alerts(self.radar, "topic", send).tick(datetime(2026, 1, 2, 13)))
        self.file.write_bytes(self.file.read_bytes() + b"2;Buceo;Otra;Tenerife\n")
        self.radar.refresh(file=self.file, web=False)
        self.assertFalse(a.tick(datetime(2026, 1, 1, 14)))
        self.assertTrue(a.tick(datetime(2026, 1, 2, 13)))
        self.assertEqual(send.call_count, 2)
        send.assert_called_with("topic")

    def test_call_privacy_and_hangup(self):
        call = Call(self.radar, Mock())
        call.audio._synthesize = Mock(return_value=b"wav")
        call.transcribe = Mock(side_effect=["la pagina", "cuelga"])
        self.assertNotIn("Marca Secreta", call.reply("/start", "a", b"")[1])
        with self.assertRaises(ValueError):
            call.reply("/turn", "b", b"xx")
        self.assertIn("reservar", call.reply("/turn", "a", b"xx")[1])
        self.assertFalse(call.reply("/turn", "a", b"xx")[2])
        self.assertIsNone(call.session)

    def test_no_alert_recorded_on_error(self):
        when = datetime(2026, 2, 1, 12)
        with self.assertRaises(OSError):
            Alerts(self.radar, "topic", Mock(side_effect=OSError())).tick(when)
        self.assertTrue(Alerts(self.radar, "topic", Mock()).tick(when))

    def test_http_local_only(self):
        call = Mock()
        call.reply.return_value = ("", "Atlas", b"wav")
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(call, "credential")) as http:
            thread = Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                def post(path, auth, data=b""):
                    conn = HTTPConnection(*http.server_address, timeout=4)
                    try:
                        conn.request("POST", path, data, {"Authorization": "Bearer " + auth, "X-Call": "a"*32})
                        reply = conn.getresponse()
                        return reply.status, reply.read()
                    finally:
                        conn.close()
                self.assertEqual(post("/start", "bad")[0], 403)
                self.assertEqual(post("/turn", "credential", b"x")[0], 413)
                self.assertEqual(post("/turn", "credential", bytes(MAX_PCM+2))[0], 413)
                self.assertEqual(post("/sync", "credential")[0], 404)
                call.reply.assert_not_called()
                status, body = post("/start", "credential")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["text"], "Atlas")
            finally:
                http.shutdown()
                thread.join()
