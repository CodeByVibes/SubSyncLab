"""End-to-end check of the upstream adapter with real engines.

Synthesises a short film (speech via espeak-ng, silence between lines), writes
a subtitle with the true timings, shifts it by a known amount, and checks that
each engine brings it back. This is the regression gate for upstream (`assy`)
version bumps. Skipped when espeak-ng or ffmpeg is missing.
"""

import array
import asyncio
import re
import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from app.engine import EngineProcess, run_engine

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
SPACING = 6.0  # seconds between line starts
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
    total = FIRST + SPACING * len(SENTENCES) + 3
    samples = array.array("h", bytes(2 * int(total * RATE)))
    cues, truth = [], []
    for i, text in enumerate(SENTENCES):
        wav = d / f"s{i}.wav"
        subprocess.run(["espeak-ng", "-v", "en", "-s", "150", "-w", str(wav), text], check=True)
        with wave.open(str(wav)) as w:
            assert w.getframerate() == RATE and w.getnchannels() == 1
            data = array.array("h", w.readframes(w.getnframes()))
        start = FIRST + i * SPACING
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


@pytest.mark.parametrize("tool", ["alass", "ffsubsync"])
def test_engine_recovers_known_offset(film, tool):
    d, truth = film
    out_dir = d / f"out_{tool}"
    out_dir.mkdir(exist_ok=True)
    request = {
        "op": "sync", "tool": tool, "video": str(d / "film.mp4"), "subtitle": str(d / "shifted.srt"),
        "output": str(out_dir / "synced.srt"), "encoding": None, "embedded_subtitles": False,
        "shift_ms": None, "config": {},
    }
    events: list[dict] = []
    result = asyncio.run(run_engine(request, events.append, EngineProcess()))

    assert result["ok"], result["message"]
    assert any(e["type"] == "log" for e in events)
    starts = _parse_starts(Path(result["output"]).read_text(encoding="utf-8-sig"))
    assert len(starts) == len(truth)
    worst = max(abs(a - b) for a, b in zip(starts, truth))
    assert worst < 0.6, f"{tool}: worst cue is {worst:.2f}s from the truth"


def test_manual_shift(film):
    d, truth = film
    request = {"op": "shift", "tool": "shift", "video": str(d / "film.mp4"), "subtitle": str(d / "shifted.srt"),
               "output": str(d / "shift_out.srt"), "shift_ms": -SHIFT_MS, "config": {}}
    result = asyncio.run(run_engine(request, lambda e: None, EngineProcess()))
    assert result["ok"], result["message"]
    starts = _parse_starts(Path(result["output"]).read_text(encoding="utf-8-sig"))
    assert max(abs(a - b) for a, b in zip(starts, truth)) < 0.01
