# -*- coding: utf-8 -*-
"""
声纹认人到底准不准：用带"谁唱的"标签的公开数据，正式量两种错误。
  认错（误合）：两个不同的人被当成同一个人——相似度高过门槛
  认漏（误拆）：同一个人被当成两个人——相似度低于门槛
网站把一整首歌的录音切成 6 秒小段、各算声纹再平均；数据集里是一句一句的短录音，
所以把"同一位歌手、同一首歌"的所有短录音的声纹平均起来，当作一次"上传"（M4Singer、OpenSinger）；
AISHELL-3 是说话、没有"歌"，每人每 5 句算一次"上传"。

用法（node3，声纹环境）：
  /data/voice/venv/bin/python voice_eval.py /data/voice/train/feat_m4singer.npz [/data/voice/train/feat_opensinger.npz ...] \
      --cohort /data/voice/train/feat_aishell3.npz
只出数字，不改网站。
"""
import argparse
import os
import random
from collections import defaultdict

import numpy as np

THRESHOLDS = (0.40, 0.50, 0.60)   # 网站现在的门槛：VOICE_DIFF、VOICE_SAME、VOICE_CROSS


def norm(v):
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-9)


def uploads(path, per_pseudo=5):
    """一个特征文件 → 一次次"上传"：[(人, 性别 0/1, 歌, 256 维)]"""
    d = np.load(path, allow_pickle=False)
    groups = defaultdict(list)
    name = os.path.basename(path)
    for x, y, spk, f in zip(d["X"], d["y"], d["spk"], d["files"]):
        if "aishell3" in name:
            groups[(str(spk), int(y), None)].append(x)
        else:                                            # 歌手 + 歌（文件所在的文件夹 = 一首歌）
            groups[(str(spk), int(y), os.path.basename(os.path.dirname(str(f))))].append(x)
    out = []
    for (spk, y, song), xs in groups.items():
        if song is None:                                 # 说话：每 per_pseudo 句算一次
            for k in range(0, len(xs) - per_pseudo + 1, per_pseudo):
                out.append((spk, y, f"s{k}", norm(np.mean(xs[k:k + per_pseudo], axis=0))))
        else:
            out.append((spk, y, song, norm(np.mean(xs, axis=0))))
    return out


def eer(tar, non):
    """两种错误一样多的那个门槛，和那时的错误率"""
    ts = np.sort(np.concatenate([tar, non]))
    best = (1.0, 0.0)
    for t in ts[:: max(1, len(ts) // 4000)]:
        frr, far = np.mean(tar < t), np.mean(non >= t)
        if abs(frr - far) < abs(best[0] - best[1]) or best == (1.0, 0.0):
            best = (frr, far, t)
    frr, far, t = best
    return (frr + far) / 2, t


def report(name, tar, non, non_same_gender):
    e, t = eer(tar, non)
    print(f"\n【{name}】同一个人 {len(tar)} 对、不同的人 {len(non)} 对（其中同性别 {len(non_same_gender)} 对）")
    print(f"  相似度：同一个人 中位 {np.median(tar):.2f}（最低 5% {np.percentile(tar, 5):.2f}）；"
          f"不同的人 中位 {np.median(non):.2f}（最高 5% {np.percentile(non, 95):.2f}，最高 {non.max():.2f}）；"
          f"同性别的不同的人 最高 5% {np.percentile(non_same_gender, 95):.2f}、最高 {non_same_gender.max():.2f}")
    print(f"  两种错误一样多的点（EER）：{e:.1%}，门槛 {t:.2f}")
    for th in THRESHOLDS:
        print(f"  门槛 {th:.2f}：认漏（同一个人被拆开）{np.mean(tar < th):.1%}；认错（两个人被合成一个）{np.mean(non >= th):.2%}，"
              f"同性别里认错 {np.mean(non_same_gender >= th):.2%}")


def pairs(U, score):
    tar, non, nsg = [], [], []
    for i in range(len(U)):
        for k in range(i + 1, len(U)):
            a, b = U[i], U[k]
            s = score(i, k)
            if a[0] == b[0]:
                if a[2] != b[2]:                         # 同一个人、不同的歌（网站上最常见的"再交一首"）
                    tar.append(s)
            else:
                non.append(s)
                if a[1] == b[1]:
                    nsg.append(s)
    return np.array(tar), np.array(non), np.array(nsg)


def multi(U, k, m, way, trials=4000, seed=0):
    """一个人交过 k 次、另一个人交过 m 次，网站比两组：way = top3（现在的：最像的三对取平均）或 mean（所有对取平均）"""
    rnd = random.Random(seed)
    by = defaultdict(list)
    for u in U:
        by[u[0]].append(u)
    ok = [p for p, us in by.items() if len(us) >= k + m]
    tar, non, nsg = [], [], []
    if len(ok) < 2:                                    # 没有人交过这么多次（比如 AISHELL-3 每人只有 4 次）
        return np.array(tar), np.array(non), np.array(nsg)
    gender = {p: by[p][0][1] for p in by}
    for _ in range(trials):
        p = rnd.choice(ok)
        us = rnd.sample(by[p], k + m)
        A, B = us[:k], us[k:]
        q = rnd.choice([x for x in ok if x != p])
        C = rnd.sample(by[q], m)
        for X, Y, lst in ((A, B, tar), (A, C, non)):
            s = sorted((float(x[3] @ y[3]) for x in X for y in Y), reverse=True)
            lst.append(np.mean(s[:3]) if way == "top3" else np.mean(s))
        if gender[p] == gender[q]:
            nsg.append(non[-1])
    return np.array(tar), np.array(non), np.array(nsg)


def asnorm(U, cohort, top=100):
    """分数归一化（AS-norm）：每次上传先和一群别人（cohort）比，记下和最像的 top 个的平均、标准差；
    两次上传的分数减去各自的平均、除以各自的标准差，再取平均。这样"0.6"对谁都是同样的意思"""
    E = np.stack([u[3] for u in U])
    C = np.stack([c[3] for c in cohort])
    S = E @ C.T
    S.sort(axis=1)
    top_s = S[:, -top:]
    mu, sd = top_s.mean(1), top_s.std(1) + 1e-6
    raw = E @ E.T
    return lambda i, k: 0.5 * ((raw[i, k] - mu[i]) / sd[i] + (raw[i, k] - mu[k]) / sd[k])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("feats", nargs="+")
    ap.add_argument("--cohort", help="分数归一化用的一群别人（不和被测的人重叠）")
    a = ap.parse_args()
    cohort = uploads(a.cohort) if a.cohort else None
    for path in a.feats:
        U = uploads(path)
        name = os.path.basename(path).replace("feat_", "").replace(".npz", "")
        n_p = len({u[0] for u in U})
        print(f"\n================ {name}：{n_p} 个人，{len(U)} 次\"上传\" ================")
        E = np.stack([u[3] for u in U])
        raw = E @ E.T
        report(f"{name} · 一次对一次（原始余弦）", *pairs(U, lambda i, k: float(raw[i, k])))
        if cohort is not None:
            sc = asnorm(U, cohort)
            tar, non, nsg = pairs(U, sc)
            e, t = eer(tar, non)
            print(f"  ↳ 加分数归一化（AS-norm，和 {len(cohort)} 次别人的上传比）：EER {e:.1%}（原始的见上）")
        for k, m in ((1, 1), (2, 2), (4, 4)):
            for way in ("top3", "mean"):
                tar, non, nsg = multi(U, k, m, way)
                if len(tar):
                    e, t = eer(tar, non)
                    print(f"  两边各交过 {k} 次 · {'最像的三对取平均（网站现在的）' if way == 'top3' else '所有对取平均'}：EER {e:.1%}，门槛 {t:.2f}；"
                          f"门槛 0.50 时 认漏 {np.mean(tar < .5):.1%}、认错 {np.mean(non >= .5):.2%}（同性别 {np.mean(nsg >= .5):.2%}）")
