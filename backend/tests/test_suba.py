"""The suba adapter, tested against a stand-in `main.py` (no real suba needed)."""

import asyncio
from pathlib import Path

from app.engine import EngineProcess, run_engine

STUB_OK = '''
import sys
args = sys.argv[1:]
out = args[args.index("-o") + 1]
open(out, "w", encoding="utf-8").write(open(args[0], encoding="utf-8").read())
print("Parsed 2 subtitle entries")
print("  cut found at 00:10:00.000: +1.000 s before it, +2.000 s after it")
print("  SYNC OFFSET: +1.250 s   (+1250 ms)")
print("=" * 58)
'''
STUB_REFUSE = '''
import sys
print("Parsed 2 subtitle entries")
print()
print("Ambiguous alignment: the best offset beats the runner-up by only 1.02x.", file=sys.stderr)
sys.exit(1)
'''


def _run(tmp_path: Path, stub: str | None, subtitle: bytes = b"1\n00:00:01,000 --> 00:00:02,000\nh\xe4j\n\n",
         encoding: str | None = None, name: str = "in.srt"):
    suba = tmp_path / "suba"
    suba.mkdir()
    if stub is not None:
        (suba / "main.py").write_text(stub)
    sub = tmp_path / name
    sub.write_bytes(subtitle)
    out = tmp_path / "out" / "synced.srt"
    out.parent.mkdir()
    request = {"op": "sync", "tool": "suba", "video": str(tmp_path / "v.mkv"), "subtitle": str(sub),
               "output": str(out), "encoding": encoding, "config": {}, "suba_dir": str(suba)}
    events: list[dict] = []
    result = asyncio.run(run_engine(request, events.append, EngineProcess()))
    return result, events, out


def test_success_reports_offset_and_flags_cuts_for_review(tmp_path):
    result, events, out = _run(tmp_path, STUB_OK)
    assert result["ok"], result["message"]
    assert result["message"] == "shifted by +1.250 s"
    assert result["needs_review"] is True  # a cut was found: look at it in the player
    assert "häj" in out.read_text(encoding="utf-8")  # Latin-1 input was detected and reached suba as UTF-8
    logs = [e["line"] for e in events if e["type"] == "log"]
    assert any("SYNC OFFSET" in line for line in logs)
    assert not any(set(line) <= {"="} for line in logs)


def test_refusal_becomes_a_failed_result_with_the_reason(tmp_path):
    result, _, out = _run(tmp_path, STUB_REFUSE)
    assert not result["ok"] and not out.exists()
    assert result["message"].startswith("Ambiguous alignment")


STUB_ERROR = '''
import sys
print("Parsed 2 subtitle entries")
print("error: these subtitles run out at 00:00:07.000.\\n       That is usually one disc.", file=sys.stderr)
sys.exit(1)
'''


def test_error_line_is_the_message_without_earlier_output(tmp_path):
    result, _, _ = _run(tmp_path, STUB_ERROR)
    assert not result["ok"]
    assert result["message"] == "these subtitles run out at 00:00:07.000. That is usually one disc."


def test_missing_install_is_explained(tmp_path):
    result, _, _ = _run(tmp_path, None)
    assert not result["ok"]
    assert "suba is not installed" in result["message"]


UTF8_SWEDISH = "1\n00:00:01,000 --> 00:00:02,000\nhäj på dig, så länge\n\n".encode()


def test_output_encoding_choice_does_not_change_how_input_is_read(tmp_path):
    # "Latin-1" in the UI is the output encoding for upstream's engines; reading
    # this UTF-8 file as Latin-1 would garble it (häj -> hÃ¤j).
    result, events, out = _run(tmp_path, STUB_OK, subtitle=b"\xef\xbb\xbf" + UTF8_SWEDISH, encoding="latin_1")
    assert result["ok"], result["message"]
    text = out.read_text(encoding="utf-8")
    assert "häj på dig, så länge" in text and not text.startswith("\ufeff")
    assert not any("could not decode" in e.get("line", "") for e in events)


def test_formats_suba_cannot_read_are_converted_to_srt_first(tmp_path):
    sbv = b"0:00:01.000,0:00:02.500\nHello there\n\n0:00:04.000,0:00:05.000\nGoodbye\n"
    result, _, out = _run(tmp_path, STUB_OK, subtitle=sbv, name="in.sbv")
    assert result["ok"], result["message"]
    text = out.read_text(encoding="utf-8")
    assert "00:00:01,000 --> 00:00:02,500" in text and "Goodbye" in text
