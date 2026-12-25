# -*- coding: utf-8 -*-
"""
声纹实测：文件名开头（第一个下划线后面的那个词）是谁，比如 07_personA_示例12.mp3 → admin，unk 表示不知道是谁。
算出每两段的相似度，看同一个人的分数和不同的人的分数分不分得开，再看每段不知道是谁的录音最像谁。

  /data/voice/venv/bin/python evaluate.py /data/voice/test
"""
import itertools
import os
import sys

import numpy as np

import voice_embed


def who(name):
    parts = os.path.splitext(name)[0].split("_")
    return parts[1] if len(parts) > 1 else "unk"


def main(folder):
    files = sorted(f for f in os.listdir(folder) if os.path.splitext(f)[1].lower() in (".mp3", ".m4a", ".wav", ".amr"))
    vecs, segs = {}, {}
    for f in files:
        v, s = voice_embed.embed(os.path.join(folder, f), return_segments=True)
        vecs[f], segs[f] = v, s
        print(f"{f:34s} {len(s):3d} 段，段间一致度 {np.mean(s @ v):.2f}", flush=True)
    known = [f for f in files if who(f) != "unk"]
    same, diff = [], []
    for a, b in itertools.combinations(known, 2):
        (same if who(a) == who(b) else diff).append((voice_embed.cosine(vecs[a], vecs[b]), a, b))
    print("\n== 同一个人的两段（越高越好）")
    for c, a, b in sorted(same):
        print(f"  {c:5.2f}  {a}  ~  {b}")
    print("\n== 不同的人的两段（越低越好）")
    for c, a, b in sorted(diff, reverse=True)[:12]:
        print(f"  {c:5.2f}  {a}  ~  {b}")
    if same and diff:
        lo, hi = min(c for c, _, _ in same), max(c for c, _, _ in diff)
        print(f"\n同一个人最低 {lo:.2f}，不同的人最高 {hi:.2f} → {'分得开，门槛可以定在中间 ' + format((lo + hi) / 2, '.2f') if lo > hi else '有重叠，分不干净'}")
    print("\n== 每一段最像的三段")
    for f in files:
        near = sorted(((voice_embed.cosine(vecs[f], vecs[g]), g) for g in files if g != f), reverse=True)[:3]
        print(f"  {f:34s} → " + "；".join(f"{g}({c:.2f})" for c, g in near))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/data/voice/test")
