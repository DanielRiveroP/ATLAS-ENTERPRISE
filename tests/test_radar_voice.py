from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from atlas.assistant import Assistant, question
from atlas.audio import Audio
from atlas.desk import converse, watch, crm_dialog
from atlas.model import Generation, ModelError
from atlas.radar import Radar, map_sites, parse, search_local, website
from atlas.radar_crm import existing, sync, reconcile
from atlas.store import Store

CSV = b"""actividad_id;actividad_tipo;actividad_nombre_comercial;direccion_isla_nombre;longitud;latitud
TA1;Kayak;Mar Azul;Tenerife;;
TA2;Snorkel;MAR AZUL;Tenerife;;
TA3;Buceo;"Rojo; Diving";TENERIFE;;
TA4;Kayak;Otro;Lanzarote;;
TA5;Kayak;_U;Tenerife;;
"""
SOURCE = "12345678-0000-4000-8000-000000000001"
PAGE = "12345678-0000-4000-8000-000000000002"
OSM = json.dumps({"elements": [{"type": "node", "id": 50, "tags": {
    "name": "Mar Azul", "website": "https://mar.example.org/?tracking=1"}}]}).encode()


class RadarTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "data.csv"
        self.file.write_bytes(CSV)
        self.radar = Radar(Store(Path(tmp.name)))
        self.radar.refresh(file=self.file, web=False)
        self.model = Mock()
        self.bot = Assistant(self.radar, self.model)
        for obj in [patch.dict(os.environ, {"ATLAS_NOTION_SOURCE": SOURCE}),
                    patch("atlas.runtime.runtime_dir", return_value=Path(tmp.name))]:
            obj.start()
            self.addCleanup(obj.stop)

    def test_island_names_and_activity_dedup(self):
        self.assertEqual(len(self.radar.leads()), 2)
        self.assertEqual(self.radar.leads()[0]["types"], ["Kayak", "Snorkel"])
        self.assertEqual(self.radar.leads()[0]["refs"], ["TA1", "TA2"])
        self.assertEqual(self.radar.leads()[1]["name"], "Rojo; Diving")

    def test_java_export(self):
        data = "Nombre comercial;Actividades;Referencias\nMar Azul;Kayak, Snorkel;A / B"
        rows = parse(data.encode("utf-8-sig"), java=True)
        self.assertEqual(rows["mar azul"]["refs"], ["A", "B"])

    def test_failed_scan_preserves_sqlite(self):
        self.file.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.radar.refresh(file=self.file, web=False)
        self.assertEqual(len(Radar(Store(self.file.parent)).leads()), 2)

    def test_web_cache_preserves_evidence(self):
        with patch("atlas.radar.fetch", return_value=OSM) as get:
            self.radar.refresh(file=self.file)
            self.radar.refresh(file=self.file)
            self.assertEqual(get.call_count, 1)
        self.assertEqual(self.radar.leads()[0]["sites"][0]["url"], "https://mar.example.org")
        self.assertIsNone(website("javascript:alert(1)"))
        self.assertIsNone(website("https://x:y@site.com"))
        with self.assertRaises(ValueError):
            map_sites(b'{"remark":"timeout","elements":[]}')

    def test_web_failure_does_not_invent_site(self):
        with patch("atlas.radar.fetch", side_effect=TimeoutError()):
            result = self.radar.refresh(file=self.file)
        self.assertTrue(result["warnings"])
        self.assertFalse(result["with_sites"])

    def test_local_matches_during_outage(self):
        catalog = self.file.with_name("radar-sites.local.json")
        catalog.write_text(json.dumps({"MAR AZUL": "https://mar.example.org",
                                       "Rojo Diving": "file:///fake"}))
        with patch("atlas.radar.fetch", side_effect=TimeoutError()):
            for _ in range(2):
                result = self.radar.refresh(file=self.file)
        self.assertEqual(result["with_sites"], 1)
        lead = self.radar.leads()[0]
        self.assertEqual(len(lead["sites"]), 1)
        self.assertIn("Mar+Azul", lead["manual_search"])
        self.assertIn("Mar Azul", self.bot.answer("siguiente empresa"))

    def test_session_token_kept_out_of_environment(self):
        with patch.dict(os.environ, {"NOTION_TOKEN": ""}), patch("atlas.desk.getpass", return_value="demo"), \
                patch("atlas.desk.sys.stdin.isatty", return_value=True), \
                patch("atlas.desk.notion", return_value={"results": [], "has_more": False}) as post:
            report = crm_dialog(self.radar, False)
            self.assertEqual(post.call_args.kwargs, {"token": "demo"})
            self.assertFalse(os.environ["NOTION_TOKEN"])
            self.assertNotIn("demo", str(report))
            self.assertEqual(report["inserted"], 0)

    def test_keyboard_if_speech_unavailable(self):
        audio = Mock(spec=Audio)
        audio.info.return_value = {"tts": False, "asr": False}
        with redirect_stdout(StringIO()) as out, patch("builtins.input", side_effect=["resumen", "salir"]):
            converse(self.bot, audio, hands_free=True)
        self.assertIn("2 nombres", out.getvalue())
        audio.hear.assert_not_called()
        audio.say.assert_not_called()

    def test_search_does_not_follow_links(self):
        results = [{"title": "Mar Azul Tenerife", "url": "https://mar.example.org"},
                   {"title": "Una empresa diferente", "url": "https://no.example.org"}]
        with patch("atlas.radar.fetch", return_value=json.dumps({"results": results}).encode()) as fetch:
            self.assertEqual(len(search_local(self.radar.leads()[0], 8080)), 1)
            self.assertEqual(fetch.call_count, 1)
            self.assertTrue(fetch.call_args.args[0].startswith("http://127.0.0.1:8080/search?"))

    def test_weekly_restart(self):
        scan = Mock(return_value={})
        with redirect_stdout(StringIO()):
            for _ in range(2):
                with self.assertRaises(KeyboardInterrupt):
                    watch(self.radar, scan, Mock(side_effect=KeyboardInterrupt))
        scan.assert_called_once()

    def test_notions_pagination(self):
        first = {"results": [], "has_more": True, "next_cursor": "p"}
        second = {"results": [{"properties": {"Empresa": {"title": [{"plain_text": "Mar Ázul"}]}}}],
                  "has_more": False}
        self.assertEqual(existing(SOURCE, Mock(side_effect=[first, second])), {"mar azul"})
        with self.assertRaises(ValueError):
            existing(SOURCE, Mock(return_value=first))

    def test_preview_cancel_and_confirm(self):
        calls = []
        def api(path, body):
            if path == "pages":
                calls.append(body)
                return {"id": PAGE}
            return {"results": [], "has_more": False}
        sync(self.radar, post=api)
        sync(self.radar, post=api, write=True, confirm=lambda batch: False)
        self.assertFalse(calls)
        result = sync(self.radar, post=api, limit=1, write=True, confirm=lambda batch: len(batch) == 1)
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(calls[0]["properties"]["Etapa"]["select"]["name"], "Por contactar")
        self.assertNotIn("Web", calls[0]["properties"])
        self.assertNotIn("Mar Azul", sync(self.radar, post=api)["proposed"])

    def test_interrupted_write_is_not_replayed(self):
        def api(path, body):
            if path == "pages":
                raise TimeoutError()
            return {"results": [], "has_more": False}
        with self.assertRaises(RuntimeError):
            sync(self.radar, post=api, write=True, confirm=lambda batch: True)
        self.radar.refresh(file=self.file, web=False)
        self.assertNotIn("Mar Azul", sync(self.radar, post=api)["proposed"])
        with patch("builtins.input", return_value="REVISADO"):
            reconcile(self.radar, api)
        self.assertIn("Mar Azul", sync(self.radar, post=api)["proposed"])

    def test_approval_invalid_after_refresh(self):
        def change(batch):
            self.file.write_bytes(CSV.replace(b"TA1", b"TA7"))
            self.radar.refresh(file=self.file, web=False)
            return True
        post = Mock(return_value={"results": [], "has_more": False})
        with self.assertRaises(RuntimeError):
            sync(self.radar, post=post, write=True, confirm=change)
        post.assert_called_once()

    def test_local_conversation_has_no_write_route(self):
        self.model.generate.return_value = Generation("local", "digest", "Un borrador", None)
        with patch("atlas.radar_crm.notion") as remote:
            self.bot.answer("Crea una página y envíala")
            self.bot.answer("¿Recuerdas mi pregunta?")
            remote.assert_not_called()
        self.assertIn("envíala", self.model.generate.call_args.args[1])
        self.assertFalse(self.radar.store.memories("radar25"))
        self.bot.answer("olvida la conversación")
        self.assertFalse(self.bot.history)

    def test_gaming_and_offline(self):
        self.radar.store.gaming(True)
        self.assertIn("gaming", self.bot.answer("Hola"))
        self.assertIn("Mar Azul", self.bot.answer("ATLAS, candidatos"))
        self.model.generate.assert_not_called()
        self.radar.store.gaming(False)
        self.model.generate.side_effect = ModelError("offline")
        self.assertIn("doctor", self.bot.answer("Hola"))
        self.assertIn("guion", self.bot.answer("pregunta"))

    def test_model_draft(self):
        self.model.generate.return_value = Generation("local", "abc", "¿Qué pasó ayer?", None)
        self.assertEqual(question(self.radar.leads()[0], self.radar.store, self.model)["model_digest"], "abc")
        self.model.generate.return_value = Generation("local", "abc", "Haz clic en esta web", None)
        with self.assertRaises(ValueError):
            question(self.radar.leads()[0], self.radar.store, self.model)

    def test_spoken_turns(self):
        audio = Mock(spec=Audio)
        audio.info.return_value = {"tts": True, "asr": True}
        audio.hear.side_effect = ["resumen", "candidatos", "siguiente empresa", "salir"]
        with redirect_stdout(StringIO()):
            converse(self.bot, audio, hands_free=True)
        self.assertEqual(audio.say.call_count, 3)
        self.assertIn("Rojo", audio.say.call_args.args[0])
        self.model.generate.assert_not_called()

    def test_idle_microphone_stops(self):
        audio = Mock(spec=Audio)
        audio.info.return_value = {"tts": True, "asr": True}
        audio.hear.side_effect = ["", "", ""]
        with redirect_stdout(StringIO()), patch("atlas.desk.sleep"):
            converse(self.bot, audio, hands_free=True)
        self.assertEqual(audio.hear.call_count, 3)
        self.model.generate.assert_not_called()

    def test_discreet_brief(self):
        answer = self.bot.answer("Atlas, dame el informe breve")
        self.assertIn("kayak", answer)
        self.assertNotIn("Mar Azul", answer)
        self.assertIn("reservar", self.bot.answer("La página"))
        self.assertIn("vídeo", self.bot.answer("La promoción"))
        self.model.generate.assert_not_called()

    def test_piper_reuses_cpu_voice_and_plays_in_memory(self):
        audio = Audio()
        audio.piper_path = "test.onnx"
        piper, sound = Mock(), Mock()
        def generate(text, stream, syn_config):
            stream.setparams((1, 2, 22050, 0, "NONE", ""))
            stream.writeframes(bytes(64))
        piper.PiperVoice.load.return_value.synthesize_wav.side_effect = generate
        with patch.dict("sys.modules", {"piper_tts": piper, "winsound": sound}):
            audio.say("Hola")
            audio.say("Buenos días")
        piper.PiperVoice.load.assert_called_once_with("test.onnx", use_cuda=False)
        self.assertEqual(sound.PlaySound.call_count, 2)
        self.assertTrue(sound.PlaySound.call_args.args[0].startswith(b"RIFF"))
