# -*- coding: utf-8 -*-
"""
按谱子合成一段"演唱"（标准答案已知的录音），用来测分析算法本身准不准（10-22）。

真人录音没法当标准答案：谁也不知道某个音到底唱高了多少。合成的就知道——想让第几个音唱高几个半音，
就照着那个频率生成，再看分析程序测出来的是不是这么多。

声音：基频加几个泛音（像人声那样有"谐波"），每个音开头 15 毫秒渐强、结尾 25 毫秒渐弱
（同一个音连着唱两次时，分析程序要靠这点起伏分开它们），再加一点点噪声。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import analyze_singing as A  # noqa: E402

SR = 22050
HARMONICS = (1.0, 0.55, 0.35, 0.2, 0.12)         # 基频和泛音的响度


def tone(freq, seconds, sr=SR):
    t = np.arange(int(seconds * sr)) / sr
    y = sum(a * np.sin(2 * np.pi * freq * (k + 1) * t) for k, a in enumerate(HARMONICS))
    env = np.ones_like(t)
    att, rel = int(0.015 * sr), int(0.025 * sr)
    if len(t) > att + rel:
        env[:att] = np.linspace(0, 1, att)
        env[-rel:] = np.linspace(1, 0.15, rel)
    return y * env


def synth(score_path, out_wav, one_hz=392.00, bpm=None, note_dev=None, bar_shift=None, seed=0):
    """按谱子合成，写成 WAV。返回每个有音高的音的"标准答案"：[(小节, 第几遍, 小节里第几个有音高的音, 应该测出的偏差)]。
    one_hz：唱的"1"有多高（默认 G4 = 392.00 Hz，练习曲一是 1=G）；bpm：速度，默认用谱上的；
    note_dev：{(小节, 第几遍, 第几个有音高的音): 唱高几个半音}，负数是唱低；
    bar_shift：{(小节, 第几遍): 这一小节整体唱高几个半音}"""
    import soundfile as sf
    note_dev, bar_shift = note_dev or {}, bar_shift or {}
    meta = A.score_meta(score_path)
    bpm = bpm or float(meta.get("tempo") or 90)
    spb = 60.0 / bpm
    _, _, expanded = A.parse_score(score_path)
    parts, truth = [np.zeros(int(0.5 * SR))], []      # 开头留半秒空白
    for no, pas, notes in expanded:
        k = 0
        for lab, rel, beats in notes:
            dur = beats * spb
            if rel is None:                              # 休止符
                parts.append(np.zeros(int(dur * SR)))
                continue
            dev = note_dev.get((no, pas, k), 0.0) + bar_shift.get((no, pas), 0.0)
            parts.append(tone(one_hz * 2 ** ((rel + dev) / 12), dur))
            truth.append((no, pas, k, dev))
            k += 1
    parts.append(np.zeros(int(0.5 * SR)))
    y = np.concatenate(parts)
    y = 0.3 * y / np.max(np.abs(y)) + np.random.default_rng(seed).normal(0, 0.002, len(y))
    sf.write(out_wav, y.astype(np.float32), SR)
    return truth


SCORE = os.path.join(os.path.dirname(HERE), "练习曲一.score.txt")


def analyse(audio, out_dir, score=SCORE):
    """用网站的分析程序（analyze_singing.py）分析一段录音，返回 (每个音的结果, 报告文字)。
    每个音的结果：{(小节, 第几遍, 小节里第几个有音高的音): notes.csv 里那一行}"""
    import csv
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), "analyze_singing.py"), audio, "--score", score, "--out", out_dir],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=900)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    rows, count = {}, {}
    with open(os.path.join(out_dir, "notes.csv"), encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            key = (int(row["小节"]), int(row["第几遍"]))
            k = count.get(key, 0)
            count[key] = k + 1
            rows[key + (k,)] = row
    return rows, open(os.path.join(out_dir, "report.md"), encoding="utf-8").read()


def num(s):
    """notes.csv 里的数："+0.3" → 0.3，"—" 或空 → None"""
    return float(s.replace("+", "")) if s not in ("", "—", None) else None
