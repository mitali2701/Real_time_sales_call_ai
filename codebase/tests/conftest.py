"""Pytest isolation fixtures for CNV-004 legacy characterisation tests.

All tests run against temporary working directories with external AI models,
Ollama subprocesses, and audio capture hardware mocked so no real model
downloads, inference calls, microphone access, or repo-root writes occur.
"""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path
from typing import Callable, Iterator
from unittest import mock

import pytest

CODEBASE_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture
def isolated_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run a test with CWD isolated to a temporary directory."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def codebase_import_env(
    isolated_cwd: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """Expose codebase/ on sys.path temporarily and restore imported modules."""
    codebase_str = str(CODEBASE_DIR)
    if codebase_str not in sys.path:
        monkeypatch.syspath_prepend(codebase_str)

    managed_prefixes = (
        "stt",
        "utils",
        "nlp",
        "ai_reasoning",
        "report_generator",
    )
    pre_existing = set(sys.modules)

    yield isolated_cwd

    for mod_name in list(sys.modules):
        if mod_name not in pre_existing and (
            mod_name in managed_prefixes
            or any(mod_name.startswith(f"{p}.") for p in managed_prefixes)
        ):
            sys.modules.pop(mod_name, None)


@pytest.fixture
def mocked_external_deps(
    codebase_import_env: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, object]:
    """Install deterministic mocks for whisper, sounddevice, and scipy."""
    fake_model = mock.MagicMock()
    fake_model.transcribe.return_value = {"text": "  hello from mocked whisper  "}

    fake_whisper = types.ModuleType("whisper")
    fake_whisper.load_model = mock.MagicMock(return_value=fake_model)

    fake_sd = types.ModuleType("sounddevice")
    fake_sd.rec = mock.MagicMock(return_value=[0, 1, 2])
    fake_sd.wait = mock.MagicMock()

    fake_scipy = types.ModuleType("scipy")
    fake_scipy_io = types.ModuleType("scipy.io")
    fake_wavfile = types.ModuleType("scipy.io.wavfile")

    def _fake_wav_write(path: str, _fs: int, _data: object) -> None:
        Path(path).write_bytes(b"RIFF_MOCK_WAV")

    fake_wavfile.write = mock.MagicMock(side_effect=_fake_wav_write)

    for name, mod in (
        ("whisper", fake_whisper),
        ("sounddevice", fake_sd),
        ("scipy", fake_scipy),
        ("scipy.io", fake_scipy_io),
        ("scipy.io.wavfile", fake_wavfile),
    ):
        monkeypatch.setitem(sys.modules, name, mod)

    return {
        "tmp_path": codebase_import_env,
        "whisper": fake_whisper,
        "whisper_model": fake_model,
        "sounddevice": fake_sd,
        "wavfile": fake_wavfile,
    }


@pytest.fixture
def reload_module() -> Callable[[str], types.ModuleType]:
    """Import or reload a module cleanly inside the isolated environment."""

    def _load(name: str) -> types.ModuleType:
        if name in sys.modules:
            return importlib.reload(sys.modules[name])
        return importlib.import_module(name)

    return _load
