# -*- coding: utf-8 -*-
"""
把一首歌拆成"人声"和"伴奏"两个 mp3（2026-11-01，第 22 讲）：和网站的 singing-sep 用同一个模型（BS-RoFormer），
但不经过网站，单独跑一次，给要伴奏带、要清唱人声的人用。运行环境 node3 的 /data/sep/venv-as。
  python split_song.py 歌.mp3 输出目录            → 输出目录/歌_人声.mp3、歌_伴奏.mp3，并打印几项测量
  python split_song.py 歌.mp3 输出目录 --check    再把两个结果各分离一遍，看人声里剩多少伴奏、伴奏里剩多少人声
模型临时占显存约 1.6 GB，一首 4 分钟的歌约 30 秒。
"""
import argparse
import glob
import logging
import os
import shutil
import subprocess
import time

import librosa
import numpy as np
import soundfile as sf

MODEL_DIR = os.environ.get("SEP_MODEL_DIR", "/data/sep/models/as")
MODEL = os.environ.get("SEP_MODEL", "model_bs_roformer_ep_317_sdr_12.9755.ckpt")


def rms_db(y):
    """整段的响度（dBFS，0 = 满幅）"""
    return float(20 * np.log10(np.sqrt(np.mean(np.square(y))) + 1e-12))


def half_sec_db(y, sr):
    """每 0.5 秒的响度（dBFS），左右声道先合成一个"""
    m = y.mean(axis=1) if y.ndim > 1 else y
    hop = sr // 2
    k = len(m) // hop
    return 20 * np.log10(np.sqrt(np.mean(m[:k * hop].reshape(k, hop) ** 2, axis=1)) + 1e-12)


def singing_parts(fv):
    """人声那一路比最响处轻不到 30 dB 的地方算"在唱"；空隙短于 2 秒的连起来，短于 1 秒的段不算。返回 [(起, 止) 秒]"""
    on = fv > fv.max() - 30
    segs, s = [], None
    for i, x in enumerate(list(on) + [False]):
        if x and s is None:
            s = i
        elif not x and s is not None:
            if segs and s - segs[-1][1] < 4:
                segs[-1][1] = i
            else:
                segs.append([s, i])
            s = None
    return [(a / 2, b / 2) for a, b in segs if b - a >= 2]


def separate(sep, path, out):
    """分离一个文件，返回 (人声 wav, 伴奏 wav) 的路径"""
    os.makedirs(out, exist_ok=True)
    sep.output_dir = out
    if sep.model_instance:
        sep.model_instance.output_dir = out
    outs = [o if os.path.isabs(o) else os.path.join(out, o) for o in sep.separate(path)]
    return (next(o for o in outs if "(Vocals)" in o), next(o for o in outs if "(Instrumental)" in o))


def bitrate(path):
    """原曲的码率（kbps），读不出来就按 192；最高 320"""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=bit_rate", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    try:
        return min(320, round(int(r.stdout.strip()) / 1000))
    except ValueError:
        return 192


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("out")
    ap.add_argument("--check", action="store_true", help="把两个结果再各分离一遍，量剩下多少")
    a = ap.parse_args()
    from audio_separator.separator import Separator

    name = os.path.splitext(os.path.basename(a.audio))[0]
    tmp = os.path.join(a.out, "_tmp")
    t0 = time.time()
    sep = Separator(log_level=logging.ERROR, model_file_dir=MODEL_DIR, output_dir=tmp, output_format="WAV")
    sep.load_model(model_filename=MODEL)
    voc, acc = separate(sep, a.audio, tmp)
    print(f"分离用了 {time.time() - t0:.1f} 秒（含载入模型）")

    kb = bitrate(a.audio)
    for src, label in ((voc, "人声"), (acc, "伴奏")):
        dst = os.path.join(a.out, f"{name}_{label}.mp3")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-b:a", f"{kb}k", dst], check=True)
        print(f"写出 {dst}（{kb} kbps）")

    yv, sr = sf.read(voc, dtype="float32")
    ya, _ = sf.read(acc, dtype="float32")
    fv, fa = half_sec_db(yv, sr), half_sec_db(ya, sr)
    parts = singing_parts(fv)
    on = np.zeros(len(fv), bool)
    for s, e in parts:
        on[int(s * 2):int(e * 2)] = True
    print(f"响度：人声 {rms_db(yv):.1f} dBFS，伴奏 {rms_db(ya):.1f} dBFS，峰值 人声 {np.abs(yv).max():.3f} 伴奏 {np.abs(ya).max():.3f}"
          "（audio-separator 把峰值压到 0.9 以下，原曲满幅时两个结果都会比原曲里轻一点）")
    print("在唱的地方（秒）：", ", ".join(f"{s:.1f}–{e:.1f}" for s, e in parts))
    if on.any() and (~on).any():
        # 伴奏里要是混进了人声，唱的时候伴奏那一路会比不唱的时候响
        print(f"伴奏那一路的响度（中位数）：唱的时候 {np.median(fa[on]):.1f} dBFS，不唱的时候 {np.median(fa[~on]):.1f} dBFS；"
              f"人声那一路不唱的时候 {np.median(fv[~on]):.1f} dBFS")

    if a.check:
        # 同一个模型再分一遍只能说明"它自己认为分干净了"，真正的检查还是人耳听
        v2, _ = separate(sep, acc, os.path.join(tmp, "acc"))
        _, a2 = separate(sep, voc, os.path.join(tmp, "voc"))
        print(f"伴奏里再分出的人声 {rms_db(sf.read(v2, dtype='float32')[0]):.1f} dBFS（伴奏本身 {rms_db(ya):.1f}）；"
              f"人声里再分出的伴奏 {rms_db(sf.read(a2, dtype='float32')[0]):.1f} dBFS（人声本身 {rms_db(yv):.1f}）")
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
