"""End-to-end check of the upstream adapter with real engines.

Synthesises a short film (speech via espeak-ng, silence between lines), writes
a subtitle with the true timings, shifts it by a known amount, and checks that
each engine brings it back. This is the regression gate for upstream (`assy`)
version bumps. Skipped when espeak-ng or ffmpeg is missing.
"""

import array
import asyncio
import importlib.util
import os
import re
import shutil
import subprocess
import wave
from pathlib import Path

import platformdirs
import pytest

from app.engine import EngineProcess, run_engine



def _engine_dir(name: str) -> Path:
    """Where upstream looks for an engine: its package if writable, else the user data folder."""
    resources = Path(importlib.util.find_spec("main").origin).parent / "resources"
    base = resources if os.access(resources, os.W_OK) else Path(
        platformdirs.user_data_dir("AutoSubSync", appauthor=False))
    return base / name


def _lapse_exe() -> Path:
    return _engine_dir("lapse") / "lapse"


def _has_whisper() -> bool:
    return all((_engine_dir("whisper") / name).is_file() for name in ("whisper-cli", "ggml-base.bin"))


def _pinned_lapse_version() -> str:
    script = Path(__file__).parents[2] / "scripts" / "prebake_engines.py"
    return re.search(r'^LAPSE_VERSION = "(.+)"$', script.read_text(encoding="utf-8"), re.M).group(1)


# CI sets this, so a missing lapse fails there instead of skipping.
REQUIRE_LAPSE = os.environ.get("SUBSYNCLAB_REQUIRE_LAPSE") == "1"

pytestmark = pytest.mark.skipif(
    not (shutil.which("espeak-ng") and shutil.which("ffmpeg")),
    reason="needs espeak-ng and ffmpeg",
)

SENTENCES = [
    "The weather is quite lovely this morning.",
    "I think we should leave before it gets dark.",
    "Nobody told me the bridge was closed.",
    "She walked slowly along the river bank.",
    "Please bring the documents to my office tomorrow.",
    "That was the strangest thing I have ever seen.",
    "We have been waiting here for almost an hour.",
    "The train to the city leaves at noon.",
    "He opened the door and looked outside.",
    "Everything will be fine if we stay together.",
    "Could you tell me where the station is?",
    "They finally reached the top of the hill.",
]
# Irregular gaps between line starts: evenly spaced lines look alike at every
# multiple of the spacing, which speech-rhythm aligners (suba) rightly call ambiguous.
GAPS = [6.0, 4.5, 7.5, 5.0, 8.0, 4.0, 6.5, 5.5, 7.0, 4.5, 8.5, 5.0]
STARTS = [3.0 + sum(GAPS[:i]) for i in range(len(SENTENCES))]
FIRST = 3.0
SHIFT_MS = 7000
RATE = 22050


def _srt_time(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def _parse_starts(text: str) -> list[float]:
    starts = []
    for h, m, s, ms in re.findall(r"(\d+):(\d+):(\d+),(\d+) -->", text):
        starts.append(int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000)
    return starts


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    d = tmp_path_factory.mktemp("film")
    total = STARTS[-1] + 8
    samples = array.array("h", bytes(2 * int(total * RATE)))
    cues, truth = [], []
    for i, text in enumerate(SENTENCES):
        wav = d / f"s{i}.wav"
        subprocess.run(["espeak-ng", "-v", "en", "-s", "150", "-w", str(wav), text], check=True)
        with wave.open(str(wav)) as w:
            assert w.getframerate() == RATE and w.getnchannels() == 1
            data = array.array("h", w.readframes(w.getnframes()))
        start = STARTS[i]
        offset = int(start * RATE)
        samples[offset:offset + len(data)] = data
        end = start + len(data) / RATE
        truth.append(start)
        cues.append((start, end, text))
    audio = d / "full.wav"
    with wave.open(str(audio), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes(samples.tobytes())
    video = d / "film.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:r=5",
         "-i", str(audio), "-shortest", "-c:v", "libx264", "-c:a", "aac", str(video)], check=True)

    def srt(shift: float) -> str:
        return "".join(f"{n}\n{_srt_time(s + shift)} --> {_srt_time(e + shift)}\n{t}\n\n"
                       for n, (s, e, t) in enumerate(cues, 1))

    (d / "shifted.srt").write_text(srt(SHIFT_MS / 1000), encoding="utf-8")
    return d, truth


SUBA_DIR = os.environ.get("SUBSYNCLAB_SUBA_DIR", "/opt/suba")


@pytest.mark.parametrize("tool", [
    "alass", "ffsubsync",
    pytest.param("lapse", marks=pytest.mark.skipif(
        not (REQUIRE_LAPSE or _lapse_exe().is_file()), reason="lapse is not installed (see README Develop)")),
    pytest.param("suba", marks=pytest.mark.skipif(
        not Path(SUBA_DIR, "main.py").is_file(), reason="suba is not installed (SUBSYNCLAB_SUBA_DIR)")),
])
def test_engine_recovers_known_offset(film, tool):
    d, truth = film
    out_dir = d / f"out_{tool}"
    out_dir.mkdir(exist_ok=True)
    request = {
        "op": "sync", "tool": tool, "video": str(d / "film.mp4"), "subtitle": str(d / "shifted.srt"),
        "output": str(out_dir / "synced.srt"), "encoding": None, "embedded_subtitles": False,
        "shift_ms": None, "config": {}, "suba_dir": SUBA_DIR,
    }
    events: list[dict] = []
    result = asyncio.run(run_engine(request, events.append, EngineProcess()))

    assert result["ok"], result["message"]
    assert any(e["type"] == "log" for e in events)
    starts = _parse_starts(Path(result["output"]).read_text(encoding="utf-8-sig"))
    assert len(starts) == len(truth)
    worst = max(abs(a - b) for a, b in zip(starts, truth))
    assert worst < 0.6, f"{tool}: worst cue is {worst:.2f}s from the truth"


@pytest.mark.skipif(not (REQUIRE_LAPSE or _lapse_exe().is_file()), reason="lapse is not installed")
def test_lapse_is_the_pinned_version():
    out = subprocess.run([str(_lapse_exe()), "--version"], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == _pinned_lapse_version()


@pytest.mark.skipif(not (REQUIRE_LAPSE or (_lapse_exe().is_file() and _has_whisper())),
                    reason="lapse or whisper is not installed (see README Develop)")
def test_lapse_filters_speech_with_whisper(film, tmp_path, monkeypatch):
    # Without this check upstream would download the newest whisper instead.
    assert _has_whisper(), "the pinned whisper is not installed"
    # lapse reuses cached words, which would hide a whisper-cli that no longer runs.
    monkeypatch.setenv("LAPSE_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("LAPSE_WHISPER_CLI", raising=False)
    d, truth = film
    request = {
        "op": "sync", "tool": "lapse", "video": str(d / "film.mp4"), "subtitle": str(d / "shifted.srt"),
        "output": str(tmp_path / "synced.srt"), "encoding": None, "embedded_subtitles": False,
        "shift_ms": None, "config": {"lapse_use_whisper": True},
    }
    events: list[dict] = []
    result = asyncio.run(run_engine(request, events.append, EngineProcess()))

    assert result["ok"], result["message"]
    log = "\n".join(e["line"] for e in events if e["type"] == "log")
    # lapse succeeds even when whisper-cli fails ("heard 0 words"), and ignores
    # what it heard below 50 words.
    heard = re.search(r"Whisper heard (\d+) words", log)
    assert heard and int(heard.group(1)) >= 50, log
    starts = _parse_starts(Path(result["output"]).read_text(encoding="utf-8-sig"))
    assert len(starts) == len(truth)
    assert max(abs(a - b) for a, b in zip(starts, truth)) < 0.6


def test_manual_shift(film):
    d, truth = film
    request = {"op": "shift", "tool": "shift", "video": str(d / "film.mp4"), "subtitle": str(d / "shifted.srt"),
               "output": str(d / "shift_out.srt"), "shift_ms": -SHIFT_MS, "config": {}}
    result = asyncio.run(run_engine(request, lambda e: None, EngineProcess()))
    assert result["ok"], result["message"]
    starts = _parse_starts(Path(result["output"]).read_text(encoding="utf-8-sig"))
    assert max(abs(a - b) for a, b in zip(starts, truth)) < 0.01
