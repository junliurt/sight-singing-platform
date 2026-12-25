# 把测试录音全部转成文字：samples/*.ogg → transcripts.tsv（编号、标准答案、识别出的文字、用时）
import os, subprocess, sys, time
import numpy as np
import sherpa_onnx
M = "/data/asr/models/sensevoice"
rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(model=f"{M}/model.int8.onnx", tokens=f"{M}/tokens.txt",
                                                    num_threads=4, use_itn=False, language="zh")
def load(p):
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", p, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)
d = "/data/asr/test/samples"
out = open("/data/asr/test/transcripts.tsv", "w", encoding="utf-8")
for line in open(f"{d}/map.tsv", encoding="utf-8"):
    name, kind, src = line.rstrip("\n").split("\t")
    t = time.time()
    s = rec.create_stream(); s.accept_waveform(16000, load(f"{d}/{name}")); rec.decode_stream(s)
    out.write(f"{name}\t{kind}\t{s.result.text}\t{time.time() - t:.1f}\n"); out.flush()
print("done")
