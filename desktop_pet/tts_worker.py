"""Persistent Irodori MeanFlow TTS worker for the desktop pet.

Run with the Irodori virtual environment.  The protocol is one JSON object per
line on stdin/stdout; model/library logging is redirected to stderr by the
launcher.  The model is loaded once and reused for every request.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

# Keep the JSON-lines protocol stream private: irodori / torch log to stdout.
PROTOCOL_OUT = sys.stdout
sys.stdout = sys.stderr
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from irodori_say import CHECKPOINTS, TYPICAL3  # noqa: E402

CODEC = ROOT / "Irodori-TTS" / "checkpoints" / "Semantic-DACVAE-Japanese-32dim" / "weights.pth"
REFS = [str(ROOT / "alignment" / "corpus" / "Kurisu" / n) for n in TYPICAL3]
TTS_PEAK_LIMIT = 0.95


def send(payload: dict) -> None:
    PROTOCOL_OUT.write(json.dumps(payload, ensure_ascii=False) + "\n")
    PROTOCOL_OUT.flush()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["mf", "base"], default="mf")
    args = parser.parse_args()
    try:
        if hasattr(PROTOCOL_OUT, "reconfigure"):
            PROTOCOL_OUT.reconfigure(encoding="utf-8", newline="\n")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

    send({"type": "loading", "model": args.model})
    try:
        from irodori_tts.inference_runtime import (
            InferenceRuntime,
            RuntimeKey,
            SamplingRequest,
            save_wav,
        )
        import torch

        start = time.perf_counter()
        runtime = InferenceRuntime.from_key(
            RuntimeKey(
                checkpoint=str(CHECKPOINTS[args.model]),
                model_device="cuda",
                model_precision="bf16",
                codec_repo=str(CODEC),
                codec_device="cuda",
                codec_precision="fp32",
            )
        )
        send({
            "type": "ready",
            "model": args.model,
            "load_seconds": round(time.perf_counter() - start, 3),
            "sample_rate": getattr(runtime, "sample_rate", None),
        })
    except Exception as exc:
        send({"type": "fatal", "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()})
        return

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            rtype = request.get("type")
            if rtype == "quit":
                send({"type": "bye"})
                break
            if rtype != "say":
                send({"type": "error", "id": request.get("id"), "error": f"unknown request type: {rtype}"})
                continue
            text = str(request["text"])
            style_caption = request.get("style_caption") or None
            out = Path(request["out"]).expanduser().resolve()
            out.parent.mkdir(parents=True, exist_ok=True)
            req = SamplingRequest(
                text=text,
                style_caption=style_caption,
                ref_wavs=REFS,
                seed=request.get("seed"),
                num_candidates=1,
                num_steps=request.get("steps"),
            )
            start = time.perf_counter()
            result = runtime.synthesize(req)
            audio = result.audios[0].detach().to(device="cpu", dtype=torch.float32).clone()
            raw_peak = float(audio.abs().max().item()) if audio.numel() else 0.0
            # torchaudio writes 16-bit PCM by default.  MeanFlow can occasionally
            # produce peaks above full scale, which would be hard-clipped at the
            # WAV write.  Leave headroom before saving, then fade the very edges
            # so playback cannot click.
            gain = 1.0
            if raw_peak > TTS_PEAK_LIMIT:
                gain = TTS_PEAK_LIMIT / raw_peak
                audio = audio * gain
            sample_rate = int(result.sample_rate)
            fade_in = min(int(audio.shape[-1]), int(sample_rate * 0.003))
            fade_out = min(int(audio.shape[-1]), int(sample_rate * 0.025))
            if fade_in > 1:
                ramp_in = torch.linspace(0.0, 1.0, fade_in, dtype=audio.dtype)
                audio[..., :fade_in] = audio[..., :fade_in] * ramp_in
            if fade_out > 1:
                ramp_out = torch.linspace(1.0, 0.0, fade_out, dtype=audio.dtype)
                audio[..., -fade_out:] = audio[..., -fade_out:] * ramp_out
            save_wav(out, audio, sample_rate)
            duration = float(audio.shape[-1]) / float(sample_rate)
            send({
                "type": "result",
                "id": request.get("id"),
                "ok": True,
                "path": str(out),
                "duration": round(duration, 4),
                "sample_rate": int(result.sample_rate),
                "used_seed": int(result.used_seed),
                "elapsed": round(time.perf_counter() - start, 3),
                "raw_peak": round(raw_peak, 4),
                "gain": round(gain, 4),
                "peak_after": round(float(audio.abs().max().item()) if audio.numel() else 0.0, 4),
            })
        except Exception as exc:
            send({
                "type": "error",
                "id": request.get("id") if isinstance(locals().get("request"), dict) else None,
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
            })
    # Do not print anything else to protocol stdout.


if __name__ == "__main__":
    main()
