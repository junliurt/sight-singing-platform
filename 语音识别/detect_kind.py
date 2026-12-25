# -*- coding: utf-8 -*-
"""
网站调用：听一段录音，判断唱的是谱还是词。用识别环境运行（node3：/data/asr/venv/bin/python /data/asr/detect_kind.py）。

  detect_kind.py 录音 [--lyrics 谱上的歌词连成一串]
  → 最后一行打印 JSON：{"kind": "solfege" | "lyrics", "why": "…", "text": "认出来的字"}

带伴奏的录音由网站先分离人声，传进来的是人声（vocals.wav）。只听前 90 秒。规则见 kind_detect.py。
"""
import argparse
import json
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kind_detect  # noqa: E402

MODEL = os.environ.get("ASR_MODEL_DIR", os.path.join(HERE, "models", "sensevoice"))


def load(path, secs=90):
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-t", str(secs), "-i", path, "-ac", "1", "-ar", "16000",
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("--lyrics", default="")
    ap.add_argument("--threads", type=int, default=2)
    a = ap.parse_args()
    import sherpa_onnx
    rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(model=os.path.join(MODEL, "model.int8.onnx"),
                                                        tokens=os.path.join(MODEL, "tokens.txt"),
                                                        num_threads=a.threads, use_itn=False, language="zh")
    s = rec.create_stream()
    s.accept_waveform(16000, load(a.audio))
    rec.decode_stream(s)
    kind, why = kind_detect.classify(list(s.result.tokens), list(s.result.timestamps), a.lyrics or None)
    print(json.dumps({"kind": kind, "why": why, "text": s.result.text[:200]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
