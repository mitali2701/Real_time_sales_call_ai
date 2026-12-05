"""Smoke import and runtime-directory tests for CNV-003.

Isolates heavyweight or hardware-bound dependencies (Whisper, sounddevice,
scipy) with mocks so imports and directory creation are verified without
downloading models, accessing a microphone, or invoking Ollama.
"""

from __future__ import annotations

import importlib
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

CODEBASE_DIR = Path(__file__).resolve().parent.parent


class _FakeUploadedFile:
    def __init__(self, name: str, payload: bytes) -> None:
        self.name = name
        self._buf = io.BytesIO(payload)

    def read(self) -> bytes:
        return self._buf.read()


class SmokeImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._added_path = str(CODEBASE_DIR) not in sys.path
        if self._added_path:
            sys.path.insert(0, str(CODEBASE_DIR))

    def tearDown(self) -> None:
        for mod_name in [
            "stt.whisper_stt",
            "stt",
            "utils.audio_utils",
            "utils.mic_recorder",
            "utils.report_utils",
            "utils",
            "nlp.ollama_sales_engine",
            "nlp",
            "ai_reasoning.prompt_templates",
            "ai_reasoning",
            "report_generator",
        ]:
            sys.modules.pop(mod_name, None)
        if self._added_path and str(CODEBASE_DIR) in sys.path:
            sys.path.remove(str(CODEBASE_DIR))

    def test_internal_package_imports_resolve(self) -> None:
        fake_whisper = types.ModuleType("whisper")
        fake_model = mock.MagicMock()
        fake_whisper.load_model = mock.MagicMock(return_value=fake_model)

        fake_sd = types.ModuleType("sounddevice")
        fake_sd.rec = mock.MagicMock(return_value=b"")
        fake_sd.wait = mock.MagicMock()

        fake_scipy = types.ModuleType("scipy")
        fake_scipy_io = types.ModuleType("scipy.io")
        fake_wavfile = types.ModuleType("scipy.io.wavfile")
        fake_wavfile.write = mock.MagicMock()

        with mock.patch.dict(
            sys.modules,
            {
                "whisper": fake_whisper,
                "sounddevice": fake_sd,
                "scipy": fake_scipy,
                "scipy.io": fake_scipy_io,
                "scipy.io.wavfile": fake_wavfile,
            },
        ):
            whisper_stt = importlib.import_module("stt.whisper_stt")
            audio_utils = importlib.import_module("utils.audio_utils")
            mic_recorder = importlib.import_module("utils.mic_recorder")
            report_utils = importlib.import_module("utils.report_utils")
            ollama_engine = importlib.import_module("nlp.ollama_sales_engine")
            prompt_templates = importlib.import_module("ai_reasoning.prompt_templates")
            report_generator = importlib.import_module("report_generator")

            self.assertTrue(callable(whisper_stt.transcribe))
            fake_whisper.load_model.assert_called_once_with("base")
            self.assertTrue(callable(audio_utils.save_uploaded_audio))
            self.assertTrue(callable(mic_recorder.mic_recorder))
            self.assertTrue(callable(report_utils.generate_report))
            self.assertTrue(callable(ollama_engine.analyze_customer))
            self.assertTrue(callable(prompt_templates.sales_prompt))
            self.assertTrue(callable(report_generator.generate_summary))

    def test_audio_directory_created_at_runtime(self) -> None:
        fake_sd = types.ModuleType("sounddevice")
        fake_sd.rec = mock.MagicMock(return_value=b"")
        fake_sd.wait = mock.MagicMock()

        fake_scipy = types.ModuleType("scipy")
        fake_scipy_io = types.ModuleType("scipy.io")
        fake_wavfile = types.ModuleType("scipy.io.wavfile")

        def _fake_write(path: str, _fs: int, _data: object) -> None:
            Path(path).write_bytes(b"RIFF")

        fake_wavfile.write = _fake_write

        with mock.patch.dict(
            sys.modules,
            {
                "sounddevice": fake_sd,
                "scipy": fake_scipy,
                "scipy.io": fake_scipy_io,
                "scipy.io.wavfile": fake_wavfile,
            },
        ):
            audio_utils = importlib.import_module("utils.audio_utils")
            mic_recorder_mod = importlib.import_module("utils.mic_recorder")

            with tempfile.TemporaryDirectory() as tmpdir:
                old_cwd = os.getcwd()
                try:
                    os.chdir(tmpdir)
                    self.assertFalse((Path(tmpdir) / "audio").exists())
                    saved = audio_utils.save_uploaded_audio(
                        _FakeUploadedFile("sample.wav", b"data")
                    )
                    self.assertTrue((Path(tmpdir) / "audio").is_dir())
                    self.assertTrue(Path(saved).is_file())
                finally:
                    os.chdir(old_cwd)

            with tempfile.TemporaryDirectory() as tmpdir:
                old_cwd = os.getcwd()
                try:
                    os.chdir(tmpdir)
                    self.assertFalse((Path(tmpdir) / "audio").exists())
                    recorded = mic_recorder_mod.mic_recorder()
                    self.assertTrue((Path(tmpdir) / "audio").is_dir())
                    self.assertTrue(Path(recorded).is_file())
                finally:
                    os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
