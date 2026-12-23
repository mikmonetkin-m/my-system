"""Local contract tests. Transport responses are simulated; FFmpeg is real."""
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from factory_worker import run_local_project
from storyboard import STORYBOARD_SCHEMA


class StoryboardAdaptersTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="youtube-adapter-test-")
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.media = self.project / "input/media"
        self.media.mkdir(parents=True)
        self._ffmpeg("-f", "lavfi", "-i", "sine=duration=1.2", str(self.project / "input/voice.mp3"))
        self._image("a.jpg", "red")
        self._image("z.jpg", "blue")
        whisper = patch("factory_worker.run_whisper_timestamps", return_value=[
            {"start": 0, "end": 0.5, "word": "Первая фраза."},
            {"start": 0.65, "end": 1.1, "word": "Вторая фраза."},
        ])
        whisper.start()
        self.addCleanup(whisper.stop)

    def _ffmpeg(self, *args):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args], check=True)

    def _image(self, name, color):
        self._ffmpeg("-f", "lavfi", "-i", f"color={color}:s=320x180",
                     "-frames:v", "1", str(self.media / name))

    def _run(self, name):
        settings = {"YT_FACTORY_VISION_ADAPTER": name, "YT_FACTORY_VISION_MODEL": "test-model"}
        with patch.dict("os.environ", settings):
            return run_local_project(self.project)

    def _read(self, file):
        return json.loads((self.project / file).read_text(encoding="utf-8"))

    def _reply(self, second_asset="input/media/z.jpg", missing=False):
        request = {"kind": "generation", "prompt": "Вторая иллюстрация", "filename": "second.jpg"}
        return {"scenes": [
            {"phrase_id": 0, "visual": "Первый кадр", "asset": "input/media/z.jpg", "overlays": [], "request": None, "repeat_reason": None,
             "beats": [{"cue": "Первая", "action": "Показать иллюстрацию"}]},
            {"phrase_id": 1, "visual": "Второй кадр", "asset": None if missing else second_asset,
             "overlays": [], "request": request if missing else None,
             "repeat_reason": "Проверка новой детали", "beats": [{"cue": "Вторая", "action": "Показать деталь"}]},
        ]}

    def test_saved_codex_plan_renders_with_adapter_disabled(self):
        real_run = subprocess.run

        def codex_cli(args, **kwargs):
            if args[0] != "/test/bin/codex":
                return real_run(args, **kwargs)
            if args[1:3] == ["login", "status"]:
                return subprocess.CompletedProcess(args, 0, "Logged in using ChatGPT", "")
            self.assertIn("read-only", args)
            self.assertEqual(args.count("--image"), 2)
            schema = Path(args[args.index("--output-schema") + 1])
            self.assertEqual(json.loads(schema.read_text()), STORYBOARD_SCHEMA)
            output = Path(args[args.index("--output-last-message") + 1])
            output.write_text(json.dumps(self._reply(missing=True)), encoding="utf-8")
            return subprocess.CompletedProcess(args, 0, "model: test-model", "")

        with patch("storyboard_codex.shutil.which", return_value="/test/bin/codex"), patch(
            "storyboard_codex.subprocess.run", side_effect=codex_cli
        ):
            self.assertEqual(self._run("codex"), 2)
        self.assertEqual(self._read("missing_assets.json")["status"], "waiting_for_assets")
        self.assertEqual(self._read("storyboard.json")["adapter"], "codex")
        self.assertFalse((self.project / "draft.mp4").exists())

        saved_plan = (self.project / "storyboard.json").read_bytes()
        self._image("second.jpg", "green")
        with patch("storyboard.select_adapter", side_effect=AssertionError("adapter called")):
            self.assertEqual(self._run("disabled"), 0)
        self.assertTrue((self.project / "draft.mp4").is_file())
        self.assertEqual((self.project / "storyboard.json").read_bytes(), saved_plan)
        self.assertEqual(self._read("timeline.json")["scenes"][0]["asset"], "input/media/z.jpg")

    def test_ollama_selected_by_setting_uses_same_contract(self):
        def reply(request, *, timeout):
            data = json.loads(request.data)
            self.assertEqual(data["format"], STORYBOARD_SCHEMA)
            self.assertEqual(len(data["messages"][0]["images"]), 2)
            return io.BytesIO(json.dumps({
                "model": "fixture-ollama", "message": {"content": json.dumps(self._reply())},
            }).encode())

        with patch("storyboard_adapters.urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = reply
            self.assertEqual(self._run("ollama"), 0)
        self.assertEqual(self._read("storyboard.json")["model"], "fixture-ollama")
        self.assertEqual(self._read("storyboard.json")["adapter"], "ollama")
        self.assertEqual(self._read("timeline.json")["scenes"][0]["asset"], "input/media/z.jpg")

    def test_failure_and_invalid_asset_wait_without_fallback(self):
        with patch("storyboard_adapters.urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = OSError("test unavailable")
            self.assertEqual(self._run("ollama"), 2)
            self.assert_waiting_for_model()

            opener.return_value.open.side_effect = None
            opener.return_value.open.return_value = io.BytesIO(json.dumps({
                "message": {"content": json.dumps(self._reply(second_asset="../outside.jpg"))},
            }).encode())
            self.assertEqual(self._run("ollama"), 2)
            self.assert_waiting_for_model()

    def test_script_plan_binds_after_voice_arrives(self):
        voice = self.project / "input/voice.mp3"
        staged_voice = voice.rename(self.project / "voice.staged")
        (self.project / "input/story.txt").write_text("Первая фраза. Вторая фраза.", encoding="utf-8")
        reply = self._reply()
        reply["scenes"][1]["arrows"] = [{"cue": "Вторая", "x1": 0.2, "y1": 0.8, "x2": 0.6, "y2": 0.3}]
        with patch("storyboard_adapters.urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(json.dumps({
                "message": {"content": json.dumps(reply)},
            }).encode())
            self.assertEqual(self._run("ollama"), 2)
        self.assertEqual(self._read("missing_assets.json")["status"], "waiting_for_voice")
        self.assertTrue(all(p["start"] is None for p in self._read("storyboard.json")["phrases"]))
        self.assertFalse((self.project / "draft.mp4").exists())
        staged_voice.rename(voice)
        with patch("storyboard.select_adapter", side_effect=AssertionError("adapter called")):
            self.assertEqual(self._run("disabled"), 0)
        plan = self._read("storyboard.json")
        self.assertEqual(plan["scenes"][1]["arrows"][0]["at"], .65)
        self.assertTrue((self.project / "draft.mp4").is_file())

    def assert_waiting_for_model(self):
        self.assertEqual(self._read("missing_assets.json")["status"], "waiting_for_model")
        self.assertEqual(self._read("storyboard.json")["scenes"], [])
        self.assertFalse((self.project / "timeline.json").exists())
        self.assertFalse((self.project / "draft.mp4").exists())
