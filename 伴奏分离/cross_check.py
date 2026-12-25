# -*- coding: utf-8 -*-
"""
用两个原理不同的模型复查 BS-RoFormer 分出的人声和伴奏（2026-11-01，第 22 讲）。
同一个模型再分一遍只能说明"它自己认为分干净了"；换别的模型来查才算第二意见。
  python cross_check.py 歌.mp3 临时目录
用到 /data/sep/models/extra/ 里第 19 讲下载的 Mel-Band RoFormer 和 Demucs（htdemucs_ft），每个临时占显存 1–2 GB。
"""
import gc
import glob
import logging
import os
import sys
import time

import numpy as np
import soundfile as sf
import torch
from audio_separator.separator import Separator

AS, EX = "/data/sep/models/as", "/data/sep/models/extra"
BS, MEL, DEMUCS = "model_bs_roformer_ep_317_sdr_12.9755.ckpt", "vocals_mel_band_roformer.ckpt", "htdemucs_ft.yaml"


def run(model, mdir, path, out):
    """用一个模型分离一个文件，返回 {"vocals": 数组, "instrumental"/"other"/"bass"/"drums": 数组}（形状 声道 × 采样）"""
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    s = Separator(log_level=logging.ERROR, model_file_dir=mdir, output_dir=out, output_format="WAV")
    s.load_model(model_filename=model)
    outs = [o if os.path.isabs(o) else os.path.join(out, o) for o in s.separate(path)]
    print(f"  {model} ← {os.path.basename(path)}：{time.time() - t0:.1f} 秒", flush=True)
    del s
    gc.collect()
    torch.cuda.empty_cache()
    # 文件名形如 "歌_(Vocals)_模型.wav"，各模型大小写不同（Vocals / vocals）
    return {os.path.basename(o).split("_(")[1].split(")")[0].lower(): sf.read(o, dtype="float32")[0].T for o in outs}


def db(x):
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-12))


def si_sdr(est, ref):
    """尺度不变的 SDR（dB）：先把 est 按最小二乘缩放到和 ref 一样大（各模型输出的音量不同），再看剩下的差占多少"""
    n = min(est.shape[-1], ref.shape[-1])
    e, r = est[..., :n].ravel(), ref[..., :n].ravel()
    a = (e @ r) / (e @ e)
    return float(10 * np.log10((r @ r) / np.sum((r - a * e) ** 2)))


def main():
    song, tmp = sys.argv[1], sys.argv[2]
    A = run(BS, AS, song, f"{tmp}/A")
    sf.write(f"{tmp}/A_voc.wav", A["vocals"].T, 44100)
    sf.write(f"{tmp}/A_acc.wav", A["instrumental"].T, 44100)
    B = run(MEL, EX, song, f"{tmp}/B")
    C = run(DEMUCS, EX, song, f"{tmp}/C")
    print("一、三个模型从原曲分出的人声像不像（SI-SDR，越高越像；20 dB ≈ 差别只占 1%）：")
    print(f"  BS-RoFormer 和 Mel-Band {si_sdr(A['vocals'], B['vocals']):.1f}，BS-RoFormer 和 Demucs {si_sdr(A['vocals'], C['vocals']):.1f}，"
          f"Mel-Band 和 Demucs {si_sdr(B['vocals'], C['vocals']):.1f}")
    print("二、别的模型来查 BS-RoFormer 的结果：")
    Ba = run(MEL, EX, f"{tmp}/A_acc.wav", f"{tmp}/Ba")
    Ca = run(DEMUCS, EX, f"{tmp}/A_acc.wav", f"{tmp}/Ca")
    Bv = run(MEL, EX, f"{tmp}/A_voc.wav", f"{tmp}/Bv")
    Cv = run(DEMUCS, EX, f"{tmp}/A_voc.wav", f"{tmp}/Cv")
    print(f"  伴奏 {db(A['instrumental']):.1f} dBFS 里：Mel-Band 找出人声 {db(Ba['vocals']):.1f}，Demucs 找出人声 {db(Ca['vocals']):.1f}")
    print(f"  人声 {db(A['vocals']):.1f} dBFS 里：Mel-Band 找出非人声 {db(Bv['other']):.1f}，"
          f"Demucs 找出 其他 {db(Cv['other']):.1f}、低音 {db(Cv['bass']):.1f}、鼓 {db(Cv['drums']):.1f}")
    # Demucs 找出的"其他"集中在哪几秒（每 0.5 秒一格，挑最响的）
    voc, oth = A["vocals"].mean(axis=0), Cv["other"].mean(axis=0)
    hop = 22050
    k = len(oth) // hop
    e = np.mean(oth[:k * hop].reshape(k, hop) ** 2, axis=1)
    ev = np.mean(voc[:k * hop].reshape(k, hop) ** 2, axis=1)
    top = np.argsort(e)[::-1]
    print(f"  Demucs 的'其他'：最响的 40 格（20 秒）占它全部能量的 {e[top[:40]].sum() / e.sum() * 100:.0f}%；最响的几格：")
    for i in sorted(top[:8]):
        print(f"    {i // 120}:{i / 2 % 60:04.1f}  其他 {10 * np.log10(e[i] + 1e-12):.1f} dBFS，同一时刻人声 {10 * np.log10(ev[i] + 1e-12):.1f}")


if __name__ == "__main__":
    main()
