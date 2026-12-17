from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
from threading import Event, Thread
import unittest

from atlas.config import Settings
from atlas.model import ModelError, Ollama
from atlas.store import Store

MODEL = "qwen2.5:1.5b"
DIGEST = "a" * 64
ROOT = Path(__file__).resolve().parents[1]


class LoopbackHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def send_json(self, result, status=200):
        body = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        backend = self.server
        match self.path:
            case "/api/version":
                self.send_json({"version": "test-server"})
            case "/api/tags":
                if backend.redirect:
                    self.send_response(302)
                    self.send_header("Location", "https://example.invalid/")
                    self.end_headers()
                    return
                item = {"model": MODEL, "digest": DIGEST, "size": 986061892, "details": {"format": "gguf"}}
                if backend.remote:
                    item["remote_host"] = "https://example.invalid/"
                self.send_json({"models": [item]})
            case "/api/ps":
                self.send_json({"models": [{"model": MODEL}] if backend.loaded else []})
            case _:
                self.send_json({}, 404)

    def do_POST(self):
        backend = self.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        backend.requests.append(body)
        if self.path != "/api/generate":
            self.send_json({}, 404)
        elif "prompt" not in body:
            backend.loaded = False
            self.send_json({"done": True, "done_reason": "unload"})
        else:
            backend.started.set()
            backend.release.wait(timeout=12)
            self.send_json({
                "done": not backend.incomplete, "model": MODEL, "done_reason": "stop",
                "response": "Respuesta de prueba",
            })


@contextmanager
def local_server():
    with ThreadingHTTPServer(("127.0.0.1", 0), LoopbackHandler) as server:
        server.requests = []
        server.remote = server.redirect = server.loaded = server.incomplete = False
        server.started = Event()
        server.release = Event()
        server.release.set()
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.release.set()
            server.shutdown()
            thread.join(timeout=5)


class CoreTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = self.root / "atlas.toml"
        self.data = self.root / "data"

    def command(self, *args, config=None):
        # Keep the subprocess-level CLI tests independent of the host's real memory pressure.
        launch = (
            "from unittest.mock import patch; from atlas.hardware import Hardware,GPU; "
            "from atlas.__main__ import main; "
            "machine=Hardware('test','test',16384,12000,(GPU('test',4096,4096),)); "
            "patch('atlas.config.detect', return_value=machine).start(); "
            "patch('atlas.model.detect', return_value=machine).start(); raise SystemExit(main())"
        )
        return [sys.executable, "-c", launch, "--config", str(config or self.config), *args]

    def cli_env(self):
        return os.environ | {name: str(self.root) for name in ("TMPDIR", "TMP", "TEMP")}

    def cli(self, *args, code=0, config=None):
        result = subprocess.run(
            self.command(*args, config=config), cwd=ROOT, timeout=15,
            capture_output=True, text=True, encoding="utf-8", env=self.cli_env(),
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return json.loads(result.stdout) if result.stdout else result.stderr

    def configure(self, port=11434):
        self.config.write_text(f"ollama_port = {port}\ntimeout_seconds = 9\n", encoding="utf-8")

    def start_worker(self):
        process = subprocess.Popen(
            self.command("work"), cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", env=self.cli_env(),
        )

        def cleanup():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=5)

        self.addCleanup(cleanup)
        return process

    def test_round_trip_across_cli_processes_with_audit_and_memory(self):
        with local_server() as server:
            self.configure(server.server_port)
            job = self.cli("enqueue", "negocio-a", "Texto con eñes", "--key", "id-A")
            self.assertEqual(self.cli("enqueue", "negocio-a", "Texto con eñes", "--key", "id-A"), job)
            self.assertIn("clave", self.cli("enqueue", "negocio-a", "Otro", "--key", "id-A", code=1))
            self.cli("remember", "negocio-a", "Dato confirmado")
            self.assertEqual(self.cli("memory", "negocio-b"), [])
            self.assertEqual(self.cli("memory", "negocio-a")[0]["text"], "Dato confirmado")
            self.assertEqual(self.cli("doctor")["digest"], DIGEST)
            result = self.cli("work")
            self.assertEqual(result["result"]["text"], "Respuesta de prueba")
            self.assertEqual(self.cli("jobs", "negocio-a")[0]["result"]["digest"], DIGEST)
            self.assertEqual(self.cli("work"), {"state": "idle"})
            self.assertEqual(server.requests[0]["keep_alive"], 0)
            self.assertEqual(server.requests[0]["options"], {"num_ctx": 3072, "num_predict": 512})
            self.assertEqual(len(server.requests), 1)
            events = [entry["event"] for entry in self.cli("audit")]
            self.assertEqual(events, ["job.done", "job.running", "memory.saved", "job.queued"])

    def test_gaming_freezes_pending_work_and_unloads_model(self):
        with local_server() as server:
            self.configure(server.server_port)
            server.loaded = True
            work = self.cli("enqueue", "p", "Pending")
            self.assertTrue(self.cli("gaming", "on")["atlas_models_unloaded"])
            self.assertEqual(self.cli("work"), {"state": "paused"})
            self.assertEqual(self.cli("jobs", "p")[0]["state"], "queued")
            self.assertFalse(server.loaded)
            self.assertEqual(server.requests, [{"model": MODEL, "keep_alive": 0, "stream": False}])
            self.cli("gaming", "off")
            self.assertEqual(self.cli("work")["id"], work["id"])

    def test_gaming_during_active_work_blocks_second_worker(self):
        with local_server() as server:
            self.configure(server.server_port)
            self.cli("enqueue", "p", "First")
            self.cli("enqueue", "p", "Second")
            server.release.clear()
            process = self.start_worker()
            self.assertTrue(server.started.wait(timeout=5))
            self.assertIn("worker activo", self.cli("work", code=1))
            self.assertIn("worker activo", self.cli("gaming", "on", code=1))
            self.assertTrue(self.cli("status")["gaming"])
            server.release.set()
            output, error = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, error)
            self.assertEqual(json.loads(output)["state"], "done")
            self.assertTrue(self.cli("gaming", "on")["atlas_models_unloaded"])
            self.assertEqual(self.cli("work"), {"state": "paused"})
            self.cli("gaming", "off")
            self.assertEqual(self.cli("work")["state"], "done")
            self.assertEqual([body["prompt"] for body in server.requests], ["First", "Second"])

    def test_worker_recovers_after_a_real_process_kill(self):
        with local_server() as server:
            self.configure(server.server_port)
            job = self.cli("enqueue", "p", "Durable")
            server.release.clear()
            process = self.start_worker()
            self.assertTrue(server.started.wait(timeout=5))
            process.kill()
            process.communicate(timeout=5)
            server.release.set()
            self.assertEqual(self.cli("jobs", "p")[0]["state"], "running")
            self.assertEqual(self.cli("work")["id"], job["id"])
            self.assertEqual(self.cli("jobs", "p")[0]["attempts"], 2)
            events = [entry["event"] for entry in self.cli("audit")]
            self.assertIn("job.requeued", events)

    def test_abandoned_attempts_are_bounded(self):
        self.configure()
        store = Store(self.data)
        store.enqueue("p", "generate", 1, "key", {"prompt": "Lost", "model": MODEL})
        self.assertIsNotNone(store.claim({("generate", 1)}))
        self.assertIsNotNone(store.claim({("generate", 1)}))
        self.assertIsNone(store.claim({("generate", 1)}))
        self.assertEqual(self.cli("jobs", "p")[0]["state"], "failed")

    def test_unsupported_capability_is_rejected_by_worker(self):
        with local_server() as server:
            self.configure(server.server_port)
            Store(self.data).enqueue("p", "publish", 1, "key", {})
            result = self.cli("work", code=1)
            self.assertEqual(result["state"], "failed")
            self.assertIn("capacidad", result["error"])
            self.assertEqual(server.requests, [])

    def test_remote_inventory_and_redirect_do_not_trigger_generation(self):
        with local_server() as server:
            adapter = Ollama(Settings(self.data, ollama_port=server.server_port))
            server.remote = True
            with self.assertRaises(ModelError):
                adapter.generate(MODEL, "neither sent nor logged")
            server.redirect = True
            with self.assertRaisesRegex(ModelError, "302"):
                adapter.generate(MODEL, "neither sent nor logged")
            self.assertEqual(server.requests, [])

    def test_invalid_or_unreachable_model_is_reported_as_failed(self):
        with local_server() as server:
            self.configure(server.server_port)
            server.incomplete = True
            self.cli("enqueue", "p", "Incomplete")
            self.assertEqual(self.cli("work", code=1)["state"], "failed")
        with socket.socket() as endpoint:
            endpoint.bind(("127.0.0.1", 0))
            self.configure(endpoint.getsockname()[1])
            self.cli("enqueue", "p", "Offline")
            self.assertIn("no disponible", self.cli("work", code=1)["error"])

    def test_backup_restores_jobs_memory_and_audit_and_will_not_overwrite(self):
        self.configure()
        self.cli("enqueue", "p", "Durable")
        self.cli("remember", "p", "Persistent")
        restore = self.root / "restore"
        restore.mkdir()
        target = restore / "atlas.sqlite3"
        self.cli("backup", str(target))
        self.cli("backup", str(target), code=1)
        restored_config = self.root / "restored.toml"
        restored_config.write_text('data_dir = "restore"\n', encoding="utf-8")
        for command in (("memory", "p"), ("jobs", "p"), ("audit",)):
            self.assertEqual(self.cli(*command), self.cli(*command, config=restored_config))

    def test_database_uses_rollback_journal(self):
        self.configure()
        self.cli("init")
        connection = sqlite3.connect(self.data / "atlas.sqlite3")
        try:
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            self.assertEqual(connection.execute("PRAGMA quick_check").fetchone()[0], "ok")
        finally:
            connection.close()

    def test_configuration_rejects_external_endpoint_and_invalid_limits(self):
        for config in ('ollama_url = "https://example.invalid"\n', 'ollama_port = true\n',
                       'model = "qwen3:cloud"\n', 'output_tokens = 4096\n'):
            with self.subTest(config=config):
                self.config.write_text(config, encoding="utf-8")
                with self.assertRaises(ValueError):
                    Settings.load(self.config)


if __name__ == "__main__":
    unittest.main()
