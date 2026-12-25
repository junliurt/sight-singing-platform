# -*- coding: utf-8 -*-
"""
在声纹（ERes2NetV2 的 192 个数；10-23 以前是 ResNet34 的 256 个）上训练男女分类器（逻辑回归），检验，存成一个小 JSON（每个数一个权重 + 1 个常数）。
检验一律"按人留出"：同一个人不会既在训练里又在检验里，不然分数是虚的。

用法（node3，声纹环境，有 scikit-learn）：
  /data/voice/venv/bin/python gender_train.py /data/voice/train/cmp/feat_aishell3_eres2netv2.npz /data/voice/train/cmp/feat_m4singer_eres2netv2.npz \
      --feature "3D-Speaker ERes2NetV2" --out /data/voice/models/gender_lr_eres2netv2.json
网站用的时候不需要 scikit-learn：p(女) = 1 / (1 + exp(-(w·v + b)))，v 是 voice.json 里的声纹（必须和训练用同一个模型算的）。
"""
import argparse
import json
import os
import time

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold


def load(paths, drop_ages=()):
    """drop_ages：去掉的年龄段（AISHELL-3 的 A = 14 岁以下：小孩的声音男女不好分，我们的用户基本是成人）"""
    X, y, spk, src = [], [], [], []
    for p in paths:
        d = np.load(p, allow_pickle=False)
        keep = ~np.isin(d["extra"], list(drop_ages)) if drop_ages else np.ones(len(d["y"]), bool)
        X.append(d["X"][keep]); y.append(d["y"][keep]); spk.append(d["spk"][keep])
        src.append(np.array([os.path.basename(p).replace("feat_", "").replace(".npz", "")] * int(keep.sum())))
    return np.concatenate(X), np.concatenate(y), np.concatenate(spk), np.concatenate(src)


BALANCE_SOURCES = True     # 两份数据各占一半（M4Singer 只有 20 个人，按人平分的话唱歌只占 8%）


def fit(X, y, groups, C=1.0, src=None):
    """每个人的总权重一样（不让录音多的人说了算）；每份数据里男女各占一半；几份数据各占一样多"""
    w = np.ones(len(y))
    for g in np.unique(groups):
        m = groups == g
        w[m] = 1.0 / m.sum()
    srcs = np.unique(src) if (src is not None and BALANCE_SOURCES) else [None]
    for s in srcs:
        ms = (src == s) if s is not None else np.ones(len(y), bool)
        for c in (0, 1):
            m = ms & (y == c)
            if m.any():
                w[m] *= (len(y) / (2 * len(srcs))) / w[m].sum()
    return LogisticRegression(C=C, max_iter=2000).fit(X, y, sample_weight=w)


def score(clf, X, y, groups):
    """(按段的准确率, 按人的准确率：一个人所有段的平均把握 > 0.5 算女, 拿不准（0.3–0.7）的段占多少)"""
    p = clf.predict_proba(X)[:, 1]
    seg = float(np.mean((p > 0.5) == (y == 1)))
    per = []
    for g in np.unique(groups):
        m = groups == g
        per.append((p[m].mean() > 0.5) == (y[m][0] == 1))
    unsure = float(np.mean((p > 0.3) & (p < 0.7)))
    return seg, float(np.mean(per)), unsure, len(np.unique(groups))


def cv(X, y, groups, k=5, C=1.0, src=None):
    """按人分成 k 份，轮流留一份检验。返回 (按段, 按人, 判错的人, 每段的把握)"""
    k = min(k, len(np.unique(groups)))
    preds = np.zeros(len(y))
    for tr, te in GroupKFold(n_splits=k).split(X, y, groups):
        preds[te] = fit(X[tr], y[tr], groups[tr], C, None if src is None else src[tr]).predict_proba(X[te])[:, 1]
    seg = float(np.mean((preds > 0.5) == (y == 1)))
    per = [float((preds[groups == g].mean() > 0.5) == (y[groups == g][0] == 1)) for g in np.unique(groups)]
    wrong = [str(g) for g in np.unique(groups) if (preds[groups == g].mean() > 0.5) != (y[groups == g][0] == 1)]
    return seg, float(np.mean(per)), wrong, preds


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("feats", nargs="+")
    ap.add_argument("--out", default="/data/voice/models/gender_lr.json")
    ap.add_argument("--C", type=float, default=1.0)
    ap.add_argument("--feature", default="3D-Speaker ERes2NetV2", help="声纹模型的名字，写进 JSON 里备查")
    ap.add_argument("--drop-ages", default="A", help="去掉的年龄段，逗号分开；空 = 不去")
    ap.add_argument("--no-balance-sources", action="store_true", help="不让几份数据各占一半（按人平分）")
    a = ap.parse_args()
    BALANCE_SOURCES = not a.no_balance_sources
    X, y, spk, src = load(a.feats, [x for x in a.drop_ages.split(",") if x])
    report = {}
    print(f"一共 {len(y)} 段、{len(np.unique(spk))} 个人；女 {int(y.sum())} 段、男 {int((1 - y).sum())} 段")
    for s in np.unique(src):
        m = src == s
        seg, per, wrong, _ = cv(X[m], y[m], spk[m], k=5 if len(np.unique(spk[m])) > 20 else len(np.unique(spk[m])), C=a.C)
        report[f"只用{s}，按人交叉检验"] = dict(按段=round(seg, 4), 按人=round(per, 4), 判错的人=wrong[:20])
        print(f"只用 {s}（按人留出）：按段 {seg:.1%}，按人 {per:.1%}，判错的人 {wrong[:10]}")
    names = list(np.unique(src))
    if len(names) == 2:
        for tr_name, te_name in (names, names[::-1]):
            clf = fit(X[src == tr_name], y[src == tr_name], spk[src == tr_name], a.C)
            seg, per, unsure, n = score(clf, X[src == te_name], y[src == te_name], spk[src == te_name])
            report[f"用{tr_name}训练、在{te_name}上检验"] = dict(按段=round(seg, 4), 按人=round(per, 4), 拿不准的段=round(unsure, 4))
            print(f"用 {tr_name} 训练 → {te_name} 上检验：按段 {seg:.1%}，按人 {per:.1%}（{n} 人），拿不准的段 {unsure:.1%}")
    seg, per, wrong, preds = cv(X, y, spk, k=5, C=a.C, src=src)
    report["两个一起，按人交叉检验"] = dict(按段=round(seg, 4), 按人=round(per, 4), 判错的人=wrong[:20])
    print(f"两个一起（按人留出）：按段 {seg:.1%}，按人 {per:.1%}，判错的人 {wrong[:10]}")
    for s in names:                                    # 合起来训练以后，各份数据上分别怎样（唱歌那份最要紧）
        m = src == s
        sseg = float(np.mean((preds[m] > 0.5) == (y[m] == 1)))
        unsure = float(np.mean((preds[m] > 0.3) & (preds[m] < 0.7)))
        report[f"两个一起训练，{s}上"] = dict(按段=round(sseg, 4), 拿不准的段=round(unsure, 4))
        print(f"    其中 {s}：按段 {sseg:.1%}，拿不准（把握 0.3–0.7）的段 {unsure:.1%}")
    clf = fit(X, y, spk, a.C, src)                     # 最后用全部数据训练一个，网站用
    model = dict(w=[round(float(v), 6) for v in clf.coef_[0]], b=round(float(clf.intercept_[0]), 6),
                 feature=f"{a.feature} 声纹（voice_embed.embed，归一化的 {X.shape[1]} 维）", positive="female",
                 trained_on={s: dict(段=int((src == s).sum()), 人=int(len(np.unique(spk[src == s])))) for s in names},
                 C=a.C, balance_sources=BALANCE_SOURCES, drop_ages=a.drop_ages, created=time.strftime("%Y-%m-%d %H:%M"), report=report)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(model, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("存好", a.out)
