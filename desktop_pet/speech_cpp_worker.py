"""Bridge from the pet's JSON-lines TTS protocol to speech.cpp's worker.

Used by the packaged Intel/AMD/NVIDIA-friendly build.  It launches the small
native `speech.exe worker` (ggml Vulkan/CPU), sends one Irodori-TTS-v5-MF Q8_0
request at a time, and writes the returned PCM as a WAV for the existing UI.
No PyTorch or CUDA runtime is required in this path.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
TTS_CPP_DIR = ROOT / "tts_cpp"
DEFAULT_EXE = TTS_CPP_DIR / "speech.exe"
DEFAULT_MODEL = TTS_CPP_DIR / "models" / "Irodori-TTS-1.3B-MF-v5-Q8_0.gguf"
DEFAULT_VOICE = TTS_CPP_DIR / "voices" / "amadeus.voice.gguf"
VOICE_NAME = "amadeus"
PEAK_LIMIT = 0.95


def send(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def log(message: str) -> None:
    # stdout is the protocol; keep diagnostics on stderr (the UI sends that to
    # tts_worker.log).
    print(message, file=sys.stderr, flush=True)


def _read_json_line(stream) -> dict | None:
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            log(f"speech.cpp non-json output: {line[:400]}")
            continue
        if isinstance(value, dict):
            return value
        log(f"speech.cpp non-object output: {line[:400]}")


def _find_sample_rate(info: dict, default: int = 48000) -> int:
    """Find the model sample rate in the release's nested model information."""
    stack = [info]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            for key in ("sample_rate", "sampleRate", "rate"):
                value = item.get(key)
                if isinstance(value, (int, float)) and 8000 <= value <= 96000:
                    return int(value)
            stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
        elif isinstance(item, list):
            stack.extend(v for v in item if isinstance(v, (dict, list)))
    return default


def _finish_audio(raw_pcm: bytes, sample_rate: int, out: Path) -> dict:
    """Turn speech.cpp's PCM16 chunks into the WAV shape the UI expects."""
    pcm = np.frombuffer(raw_pcm, dtype="<i2").astype(np.float32) / 32768.0
    if pcm.size == 0:
        raise RuntimeError("speech.cpp returned no audio samples")
    raw_peak = float(np.max(np.abs(pcm)))
    gain = 1.0
    if raw_peak > PEAK_LIMIT:
        gain = PEAK_LIMIT / raw_peak
        pcm = pcm * gain
    fade_in = min(pcm.size, int(sample_rate * 0.003))
    fade_out = min(pcm.size, int(sample_rate * 0.025))
    if fade_in > 1:
        pcm[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)
    if fade_out > 1:
        pcm[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), pcm, sample_rate, subtype="PCM_16")
    return {
        "raw_peak": round(raw_peak, 4),
        "gain": round(gain, 4),
        "peak_after": round(float(np.max(np.abs(pcm))), 4),
        "duration": round(float(pcm.size) / float(sample_rate), 4),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="mf", choices=["mf"])
    parser.add_argument("--speech-exe", default=str(DEFAULT_EXE))
    parser.add_argument("--gguf", default=str(DEFAULT_MODEL))
    parser.add_argument("--voice", default=str(DEFAULT_VOICE))
    parser.add_argument("--device", default="")
    args = parser.parse_args()

    exe = Path(args.speech_exe)
    gguf = Path(args.gguf)
    voice = Path(args.voice)
    if not exe.exists():
        send({"type": "fatal", "error": f"speech.cpp executable not found: {exe}"})
        return 1
    if not gguf.exists():
        send({"type": "fatal", "error": f"GGUF model not found: {gguf}"})
        return 1
    if not voice.exists():
        send({"type": "fatal", "error": f"voice file not found: {voice}"})
        return 1

    send({"type": "loading", "model": "irodori-tts-v5-mf Q8_0 (speech.cpp)"})
    env = os.environ.copy()
    env["SPEECH_NO_UPDATE_CHECK"] = "1"
    env.setdefault("PYTHONUTF8", "1")
    cmd = [str(exe), "worker", str(gguf), "--add-voice", f"{VOICE_NAME}={voice}"]
    if args.device:
        cmd.extend(["--device", args.device])
    started = time.perf_counter()
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=None,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert proc.stdout is not None and proc.stdin is not None

    ready = None
    while True:
        msg = _read_json_line(proc.stdout)
        if msg is None:
            send({"type": "fatal", "error": "speech.cpp worker exited before ready"})
            return 1
        if msg.get("type") == "ready":
            ready = msg
            break
        if msg.get("type") in ("fatal", "error"):
            send({"type": "fatal", "error": str(msg.get("error") or msg.get("message") or msg)})
            return 1
        log(f"speech.cpp startup event: {json.dumps(msg, ensure_ascii=False)[:1500]}")

    model_info = ready.get("model", {})
    sample_rate = _find_sample_rate(model_info)
    log(
        "speech.cpp ready: "
        + json.dumps(
            {
                "version": ready.get("version"),
                "protocol": ready.get("protocol"),
                "device": model_info.get("device") if isinstance(model_info, dict) else None,
                "sample_rate": sample_rate,
            },
            ensure_ascii=False,
        )
    )
    send(
        {
            "type": "ready",
            "model": "speech.cpp",
            "speech_cpp_version": ready.get("version"),
            "sample_rate": sample_rate,
            "device": model_info.get("device") if isinstance(model_info, dict) else None,
            "load_seconds": round(time.perf_counter() - started, 3),
        }
    )

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = request.get("type")
        if kind == "quit":
            try:
                proc.stdin.close()
                proc.wait(timeout=5.0)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
            send({"type": "bye"})
            return 0
        if kind != "say":
            send({"type": "error", "id": request.get("id"), "error": f"unknown request type: {kind}"})
            continue

        request_id = str(request.get("id") or "say")
        out = Path(str(request["out"]))
        text = str(request.get("text") or "").strip()
        caption = str(request.get("style_caption") or "").strip()
        if not text:
            send({"type": "error", "id": request_id, "error": "empty TTS text"})
            continue
        synth = {
            "type": "synthesize",
            "id": request_id,
            "text": text,
            "voice": VOICE_NAME,
            "language": "ja",
        }
        if caption:
            synth["instructions"] = caption
        req_started = time.perf_counter()
        proc.stdin.write(json.dumps(synth, ensure_ascii=False) + "\n")
        proc.stdin.flush()

        pcm_parts: list[bytes] = []
        terminal = None
        while True:
            msg = _read_json_line(proc.stdout)
            if msg is None:
                send({"type": "fatal", "error": "speech.cpp worker exited during synthesis"})
                return 1
            mtype = msg.get("type")
            if msg.get("id") != request_id:
                log(f"speech.cpp event for another id: {json.dumps(msg, ensure_ascii=False)[:500]}")
                continue
            if mtype == "chunk":
                try:
                    pcm_parts.append(base64.b64decode(msg.get("pcm") or "", validate=True))
                except Exception as exc:
                    terminal = {"type": "error", "id": request_id, "error": f"invalid PCM chunk: {exc}"}
                    break
            elif mtype == "progress":
                continue
            elif mtype in ("end", "error", "cancelled"):
                terminal = msg
                break

        if terminal is not None and terminal.get("type") == "error":
            em = terminal.get("error") or terminal
            send({"type": "error", "id": request_id, "error": str(em)})
            continue
        if terminal is None or terminal.get("type") != "end":
            send({"type": "error", "id": request_id, "error": f"speech.cpp synthesis did not finish: {terminal}"})
            continue
        try:
            stats = _finish_audio(b"".join(pcm_parts), sample_rate, out)
            send(
                {
                    "type": "result",
                    "id": request_id,
                    "ok": True,
                    "path": str(out),
                    "sample_rate": sample_rate,
                    "used_seed": terminal.get("seed"),
                    "elapsed": round(time.perf_counter() - req_started, 3),
                    **stats,
                }
            )
        except Exception as exc:
            send({"type": "error", "id": request_id, "error": f"{type(exc).__name__}: {exc}"})

    # stdin closed: let the native worker drain its input and exit.
    try:
        proc.stdin.close()
        proc.wait(timeout=5.0)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
