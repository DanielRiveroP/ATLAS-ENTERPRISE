from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import json

from atlas.benchmark import CASES, DESKTOP_CANDIDATES, benchmark, code_score
from atlas.config import Settings
from atlas.hardware import GPU, Hardware, ResourcesBusy
from atlas.model import Generation, ModelError, Ollama
from atlas.research import profile
from atlas.research_store import ResearchStore
from atlas.runtime import GENERATE, execute, gaming_flag, inference_slot, WorkerBusy
from atlas.store import Store


def host(vram: int, free_vram: int | None = None, free_ram: int = 10000) -> Hardware:
    gpus = (GPU("fixture", vram, vram if free_vram is None else free_vram),) if vram else ()
    return Hardware("Windows", "fixture", 16384, free_ram, gpus)


class HardwareTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = self.root / "atlas.toml"
        self.config.touch()
        locked = patch("atlas.runtime.runtime_dir", return_value=self.root / "runtime")
        locked.start()
        self.addCleanup(locked.stop)

    def test_selects_hardware_profiles_without_changing_configuration(self):
        for capacity, name, model in (
            (0, "cpu", "qwen2.5:1.5b"), (4096, "laptop", "qwen2.5:1.5b"),
            (8192, "desktop8", "qwen2.5:7b"), (12288, "desktop12", "qwen2.5:7b"),
        ):
            settings = Settings.load(self.config, hardware=host(capacity))
            self.assertEqual((settings.hardware_profile, settings.model_for("research")), (name, model))
        desktop = Settings.load(self.config, hardware=host(8192))
        self.assertEqual(desktop.model_for("coding"), "qwen2.5-coder:7b")
        self.config.write_text('hardware_profile="desktop8"\n[models]\nresearch="qwen3:8b"\n')
        picked = Settings.load(self.config, hardware=host(4096))
        self.assertEqual(picked.model_for("research"), "qwen3:8b")
        self.assertEqual(picked.model_for("coding"), "qwen2.5-coder:7b")
        self.config.write_text('model="qwen2.5:1.5b"\n')
        legacy = Settings.load(self.config, hardware=host(8192))
        self.assertEqual(legacy.model_for("coding"), "qwen2.5:1.5b")

    def test_resource_checks_distinguish_pressure_from_an_incompatible_gpu(self):
        settings = Settings.load(self.config, hardware=host(8192))
        adapter = Ollama(settings)
        with self.assertRaises(ModelError):
            adapter._admit("qwen3:8b", 5200000000, host(4096), {})
        with self.assertRaises(ResourcesBusy):
            adapter._admit("qwen3:8b", 5200000000, host(8192, 1500), {})
        with self.assertRaises(ResourcesBusy):
            adapter._admit("qwen3:8b", 5200000000, host(8192, free_ram=700), {})
        adapter._admit("qwen3:8b", 5200000000, host(8192, 1700), {"size": 6300000000, "size_vram": 6300000000})

    def test_releases_previous_model_before_generating_and_honors_ttl(self):
        settings = Settings.load(self.config, hardware=host(8192))
        adapter = Ollama(settings)
        names = ["qwen2.5:7b", "qwen2.5-coder:7b"]
        installed = [{"model": name, "digest": "a" * 64, "size": 4700000000,
                      "details": {"format": "gguf"}} for name in names]
        running = [{"model": names[0]}]
        requests = []

        def request(path, data=None):
            if path == "/api/tags":
                return {"models": installed}
            if path == "/api/ps":
                return {"models": running[:]}
            requests.append(data)
            if "prompt" not in data:
                running.clear()
                return {"done": True, "done_reason": "unload"}
            return {"done": True, "done_reason": "stop", "response": "ok", "model": data["model"]}

        with patch.object(adapter, "_request", side_effect=request), patch(
            "atlas.model.detect", return_value=host(8192)
        ):
            adapter.generate(None, "Hola", purpose="coding")
        self.assertEqual([row["model"] for row in requests], names)
        self.assertEqual([row["keep_alive"] for row in requests], [0, 60])

    def test_insufficient_ram_keeps_job_durable_and_resources_can_recover(self):
        class Adapter:
            def generate(self, model, prompt, *, purpose=None):
                raise ResourcesBusy("Poca RAM libre")

        store = Store(self.root / "source")
        job = store.enqueue("p", *GENERATE, "k", {"model": None, "prompt": "Hi"})
        self.assertEqual(execute(store, Adapter())["state"], "deferred")
        row = store.jobs("p")[0]
        self.assertEqual((row["state"], row["attempts"]), ("queued", 0))
        self.assertEqual(execute(store, Adapter())["state"], "idle")
        backup = self.root / "destination"
        backup.mkdir()
        store.backup(backup / "atlas.sqlite3")
        restored = Store(backup)
        with patch("atlas.store.time", return_value=row["not_before"] + 1):
            gateway = unittest.mock.Mock()
            gateway.generate.return_value = Generation("qwen2.5:1.5b", "a" * 64, "ok", "stop")
            self.assertEqual(execute(restored, gateway)["id"], job)
        self.assertEqual(restored.jobs("p")[0]["state"], "done")

    def test_gaming_is_shared_and_rebind_preserves_ids_and_memory(self):
        first = Store(self.root / "first")
        second = Store(self.root / "second")
        job = first.enqueue("p", *GENERATE, "key", {"model": "qwen3:8b", "prompt": "Hi"})
        first.remember("p", "nota")
        ResearchStore(first).schedule("p", profile("qwen3:8b", "tema", ["software"]), 24)
        gaming_flag(True)
        self.assertEqual(execute(second, None)["state"], "paused")
        gaming_flag(False)
        self.assertEqual(first.follow_profile("p")["affected_jobs"], 1)
        row = first.jobs("p")[0]
        self.assertEqual(row["id"], job)
        self.assertIsNone(row["payload"]["model"])
        self.assertIsNone(ResearchStore(first).schedules()[0]["payload"]["model"])
        self.assertEqual(first.memories("p")[0]["text"], "nota")
        with inference_slot(), self.assertRaises(WorkerBusy):
            execute(second, None)

    def test_benchmark_checks_behavior_without_executing_generated_code(self):
        good = "def total(price, quantity, discount):\n    return max(0, price * quantity - discount)"
        self.assertEqual(code_score(good), len(CASES))
        self.assertLess(code_score(good.replace(" - ", " + ")), len(CASES))
        self.assertEqual(code_score(good.replace("max", "exec")), 0)

    def test_benchmark_compares_all_desktop8_candidates_and_records_metrics(self):
        settings = Settings.load(self.config, hardware=host(8192))

        class Adapter:
            def version(self):
                return "test"

            def unload(self):
                pass

            def generate(self, model, prompt, *, schema=None, purpose=None):
                if schema is not None:
                    fields = {key: "Probar avisos de citas de talleres" for key in schema["properties"]}
                    fields["senal"] = "E1"
                    response = json.dumps(fields)
                else:
                    response = "def total(price, quantity, discount):\n    return max(0, price * quantity - discount)"
                return Generation(model, "a" * 64, response, "stop", 20, 1_000_000_000, 500_000_000, 50_000_000)

        with patch("atlas.benchmark.detect", return_value=host(8192)):
            report = benchmark(Adapter(), settings, [], 1)
        self.assertEqual([trial["model"] for trial in report["trials"]], list(DESKTOP_CANDIDATES))
        self.assertTrue(all(trial["research"]["structured"] for trial in report["trials"]))
        self.assertTrue(all(trial["coding"]["passed_static_cases"] == len(CASES) for trial in report["trials"]))
        self.assertEqual(report["trials"][0]["coding"]["tokens_per_second"], 40)


if __name__ == "__main__":
    unittest.main()
