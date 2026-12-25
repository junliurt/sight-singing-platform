"""一段录音里每个字在第几秒（11-09，示范的原声：按歌词认出唱了几遍、每遍从哪开始）。
用法：lyric_times.py 音频 从第几秒 到第几秒  → 打印 JSON [[字, 秒], ...]
SenseVoice 一次认太长容易错：按 15 秒一小段认，相邻两段重叠 2 秒，重叠处去重"""
import json
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.environ.get("ASR_MODEL_DIR", os.path.join(HERE, "models", "sensevoice"))
WIN, OVERLAP = 15.0, 2.0


def main():
    import sherpa_onnx
    path, t0, t1 = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
    rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(model=os.path.join(MODEL, "model.int8.onnx"), tokens=os.path.join(MODEL, "tokens.txt"),
                                                         num_threads=4, use_itn=False, language="zh")
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    y = np.frombuffer(raw, dtype=np.float32)
    t1 = min(t1, len(y) / 16000)
    out, last, a = [], -1.0, t0
    while a < t1:
        b = min(t1, a + WIN)
        s = rec.create_stream()
        s.accept_waveform(16000, y[int(a * 16000):int(b * 16000)])
        rec.decode_stream(s)
        for tok, tt in zip(s.result.tokens, s.result.timestamps):
            t = a + tt
            if t > last + 0.05 and not tok.startswith("<") and tok.strip():
                out.append([tok, round(t, 2)])
                last = t
        a = b - OVERLAP if b < t1 else t1
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
