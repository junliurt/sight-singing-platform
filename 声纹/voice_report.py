# -*- coding: utf-8 -*-
"""
声纹效果报告（2026-10-21），按网站的两个用途出数字：
  ① 是不是同一个人：只比"同一个人唱不同的歌"和"不同的人"（网站上最常见、也最难的情况）。
     - 网站现在的门槛（同一台设备 0.75、跨设备 0.80，两边各交两次、所有对取平均）下：同一个人被拆开多少（认漏）、两个人被合成一个多少（认错）
     - 三个模型公平比：把"认错"定在和现在的模型一样多，看谁"认漏"少；再加两种错误一样多的点（EER）
  ② 男女：和网站一样训练（说话 AISHELL-3 + 唱歌 M4Singer），在没见过的人上检验：JVS-MuSiC（100 人，日语唱歌）、
     OpenSinger、网站上管理员标了男女的录音。
数据：model_compare.py 算的 feat_<数据集>_<模型>.npz（服务器上 /data/voice/train/cmp/），
      embed_local.py 在本机算的 vocal92、jvs_music 也放进同一个文件夹。
用法：/data/voice/venv/bin/python voice_report.py /data/voice/train/cmp
"""
import os
import random
import sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gender_train as gt  # noqa: E402
import voice_eval  # noqa: E402

MODELS = ("resnet34", "campplus", "eres2netv2")
NAMES = {"resnet34": "ResNet34（现在的）", "campplus": "CAM++", "eres2netv2": "ERes2NetV2"}
SAME, CROSS = 0.75, 0.80          # 网站现在的门槛（app.py 的 VOICE_SAME、VOICE_CROSS）
SING_SETS = ("vocal92", "jvs_music", "m4singer", "opensinger")


def song_pairs(U, k, trials=6000, seed=0):
    """两边各交 k 次：同一个人（k 首歌 对 另外 k 首歌，歌都不同）/ 不同的人，所有对取平均。k=1 就是一次对一次"""
    rnd = random.Random(seed)
    by = defaultdict(list)
    for u in U:
        by[u[0]].append(u)
    ok = [p for p, us in by.items() if len({u[2] for u in us}) >= 2 * k]
    tar, non = [], []
    if len(ok) < 2:
        return np.array(tar), np.array(non)
    for _ in range(trials):
        p = rnd.choice(ok)
        songs = rnd.sample(sorted({u[2] for u in by[p]}), 2 * k)
        A = [next(u for u in by[p] if u[2] == s) for s in songs[:k]]
        B = [next(u for u in by[p] if u[2] == s) for s in songs[k:]]
        q = rnd.choice([x for x in by if x != p and len(by[x]) >= k])
        C = rnd.sample(by[q], k)
        tar.append(np.mean([float(x[3] @ y[3]) for x in A for y in B]))
        non.append(np.mean([float(x[3] @ y[3]) for x in A for y in C]))
    return np.array(tar), np.array(non)


def load_uploads(folder, name, m):
    p = os.path.join(folder, f"feat_{name}_{m}.npz")
    return voice_eval.uploads(p) if os.path.exists(p) else None


def part1(folder):
    print("=" * 16, "① 是不是同一个人（同一个人唱不同的歌 vs 不同的人）", "=" * 16)
    for name in SING_SETS:
        Us = {m: load_uploads(folder, name, m) for m in MODELS}
        if not Us["resnet34"]:
            continue
        U = Us["resnet34"]
        n_p = len({u[0] for u in U})
        n_s = np.mean([len({u[2] for u in U if u[0] == p}) for p in {u[0] for u in U}])
        print(f"\n【{name}】{n_p} 人，平均每人 {n_s:.0f} 首歌")
        for k in (1, 2):
            base = None
            for m in MODELS:
                if not Us[m]:
                    continue
                tar, non = song_pairs(Us[m], k)
                if not len(tar):
                    continue
                e, t = voice_eval.eer(tar, non)
                line = f"  {'一次对一次' if k == 1 else '各交两次'} {NAMES[m]:16s} EER {e:5.1%}"
                if m == "resnet34":
                    base = {th: np.mean(non >= th) for th in (SAME, CROSS)}
                    line += "；网站门槛下 " + "，".join(f"{th:.2f}：认漏 {np.mean(tar < th):5.1%}、认错 {np.mean(non >= th):5.2%}" for th in (SAME, CROSS))
                elif base:
                    # 公平比：认错和现在的模型一样多时的认漏
                    parts = []
                    for th0, far in base.items():
                        th = np.quantile(non, 1 - far) if far > 0 else non.max() + 1e-6
                        parts.append(f"认错同样 {far:5.2%} 时认漏 {np.mean(tar < th):5.1%}")
                    line += "；" + "，".join(parts)
                print(line, flush=True)


def part2(folder):
    print("\n" + "=" * 16, "② 男女（说话 + M4Singer 训练，在没见过的人上检验）", "=" * 16)
    for m in MODELS:
        tr = [os.path.join(folder, f"feat_{n}_{m}.npz") for n in ("aishell3", "m4singer")]
        if not all(os.path.exists(p) for p in tr):
            continue
        X, y, spk, src = gt.load(tr, ["A"])
        clf = gt.fit(X, y, spk, src=src)
        line = f"  {NAMES[m]:16s}"
        for n in ("jvs_music", "opensinger"):
            p = os.path.join(folder, f"feat_{n}_{m}.npz")
            if os.path.exists(p):
                Xo, yo, so, _ = gt.load([p])
                keep = yo >= 0
                seg, per, unsure, npp = gt.score(clf, Xo[keep], yo[keep], so[keep])
                pr = clf.predict_proba(Xo[keep])[:, 1]
                wrong_m = int(sum((pr[so[keep] == g].mean() > 0.5) and yo[keep][so[keep] == g][0] == 0 for g in np.unique(so[keep])))
                wrong_f = int(sum((pr[so[keep] == g].mean() <= 0.5) and yo[keep][so[keep] == g][0] == 1 for g in np.unique(so[keep])))
                line += f"｜{n}：按段 {seg:.1%}、按人 {per:.1%}（{npp} 人，男判成女 {wrong_m}、女判成男 {wrong_f}）"
        sp = os.path.join(folder, f"site_{m}.npz")
        if os.path.exists(sp):
            d = np.load(sp)
            lab = d["gender"] != ""
            pr = clf.predict_proba(d["X"][lab])[:, 1]
            yy = d["gender"][lab] == "female"
            sids = d["sid"][lab]
            per_ok = sum(((pr[sids == g].mean() > 0.5) == yy[sids == g][0]) for g in np.unique(sids))
            line += f"｜网站：按段 {int(np.sum((pr > 0.5) == yy))}/{len(pr)}、按人 {per_ok}/{len(np.unique(sids))}"
        print(line, flush=True)


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else "/data/voice/train/cmp"
    part1(folder)
    part2(folder)
