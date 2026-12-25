# -*- coding: utf-8 -*-
"""
换声纹模型值不值（2026-10-21）：同一批录音，用现在的 ResNet34（WeSpeaker，CN-Celeb 约 3000 人）和
3D-Speaker 的 CAM++、ERes2NetV2（约 20 万中国说话人）各算一遍声纹，比两件事：
  ① 认人：同一个人 / 不同的人分得开不开（两种错误一样多的点 EER；和网站一样"所有对取平均"的多次比较）
  ② 男女：按人留出的交叉检验、没见过的数据集（OpenSinger）、网站上管理员标了男女的录音
切段、去静音、频谱特征和网站完全一样（voice_embed 的 load / voiced / fbank，6 秒一段、隔 3 秒），只换模型。
只出数字，不改网站。

用法（node3，声纹环境）：
  /data/voice/venv/bin/python model_compare.py embed      # 算特征 → /data/voice/train/cmp/
  /data/voice/venv/bin/python model_compare.py site       # 网站上有声纹的录音也算一遍（男女检验用）
  /data/voice/venv/bin/python model_compare.py eval
"""
import glob
import json
import os
import random
import re
import sys
import time
from collections import defaultdict
from multiprocessing import Pool

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import voice_embed  # noqa: E402

MD = "/data/voice/models"
MODELS = {                                                 # 名字 → ONNX 文件
    "resnet34": f"{MD}/cnceleb_resnet34_LM.onnx",
    "campplus": f"{MD}/3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx",
    "eres2netv2": f"{MD}/3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx",
}
TRAIN = "/data/voice/train"
OUT = f"{TRAIN}/cmp"
SETS = ("aishell3", "m4singer", "opensinger")
PER_SONG = 10            # 唱歌的数据：每位歌手每首歌最多取 10 句（够平均成一次"上传"，算得也快）
DATA = os.environ.get("SINGING_DATA", "/data/singing/data")

_sess = {}


def session(name):
    if name not in _sess:
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 2
        s = ort.InferenceSession(MODELS[name], so, providers=["CPUExecutionProvider"])
        _sess[name] = (s, s.get_inputs()[0].name)
    return _sess[name]


def embed_all(path):
    """一段录音 → {模型: 归一化的向量}。特征只算一次，三个模型共用（均值归一化后幅度的缩放不影响结果）"""
    feats = voice_embed.fbank(voice_embed.voiced(voice_embed.load(path)))
    S, H = voice_embed.SEG_FRAMES, voice_embed.HOP_FRAMES
    starts = list(range(0, max(1, len(feats) - S + 1), H)) or [0]
    out = {}
    for name in MODELS:
        s, inp = session(name)
        segs = []
        for st in starts:
            e = s.run(None, {inp: feats[st:st + S][None, :, :]})[0][0]
            segs.append(e / (np.linalg.norm(e) + 1e-9))
        v = np.mean(segs, axis=0)
        out[name] = (v / (np.linalg.norm(v) + 1e-9)).astype(np.float32)
    return out


def work(path):
    try:
        return path, embed_all(path)
    except Exception as e:                                 # noqa: BLE001  坏文件跳过
        return path, str(e)[:80]


def pick(d, name):
    """从原来的特征文件里挑这次要算的录音（行号）：说话的全要（每人 20 句），唱歌的每位歌手每首歌最多 PER_SONG 句"""
    if name == "aishell3":
        return list(range(len(d["y"])))
    groups = defaultdict(list)
    for i, (s, f) in enumerate(zip(d["spk"], d["files"])):
        groups[(str(s), os.path.dirname(str(f)))].append(i)
    rnd = random.Random(0)
    out = []
    for k in sorted(groups):
        g = groups[k]
        out += sorted(rnd.sample(g, min(PER_SONG, len(g))))
    return out


def cmd_embed(procs=6):
    os.makedirs(OUT, exist_ok=True)
    for name in SETS:
        if all(os.path.exists(f"{OUT}/feat_{name}_{m}.npz") for m in MODELS):
            print(name, "已经算过", flush=True)
            continue
        d = np.load(f"{TRAIN}/feat_{name}.npz", allow_pickle=False)
        idx = pick(d, name)
        files = [str(d["files"][i]) for i in idx]
        print(f"{name}：{len(idx)} 段（原来 {len(d['y'])} 段），{len({str(d['spk'][i]) for i in idx})} 个人", flush=True)
        res, t0 = {}, time.time()
        with Pool(procs) as pool:
            for k, (f, r) in enumerate(pool.imap(work, files, chunksize=8), 1):
                res[f] = r
                if k % 1000 == 0:
                    print(f"  {k}/{len(files)}，{time.time() - t0:.0f} 秒", flush=True)
        keep = [i for i, f in zip(idx, files) if isinstance(res[f], dict)]
        print(f"  算好 {len(keep)} 段（坏的 {len(idx) - len(keep)}），用了 {time.time() - t0:.0f} 秒", flush=True)
        for m in MODELS:
            np.savez_compressed(f"{OUT}/feat_{name}_{m}.npz", X=np.stack([res[str(d['files'][i])][m] for i in keep]),
                                y=d["y"][keep], spk=d["spk"][keep], extra=d["extra"][keep], files=d["files"][keep])


def cmd_site(procs=6):
    """网站上每段有声纹的录音（用的是网站算声纹时用的那个文件），三个模型各算一遍；标签 = 管理员标的男女"""
    rows = []
    for f in glob.glob(os.path.join(DATA, "history", "*.json")):
        h = json.load(open(f, encoding="utf-8"))
        for j in h.get("jobs", []):
            d = os.path.join(DATA, "jobs", j)
            try:
                src = json.load(open(os.path.join(d, "voice.json"), encoding="utf-8")).get("src")
            except (OSError, ValueError):
                continue
            if src and os.path.exists(os.path.join(d, src)):
                try:
                    jb = json.load(open(os.path.join(d, "job.json"), encoding="utf-8"))
                except (OSError, ValueError):
                    jb = {}
                rows.append((os.path.basename(f)[:-5], h.get("gender", ""), j, os.path.join(d, src),
                             h.get("name", ""), jb.get("title") or ""))
    print(f"网站：{len(rows)} 段有声纹的录音，其中标了男女的 {sum(1 for r in rows if r[1])} 段", flush=True)
    with Pool(procs) as pool:
        res = dict(pool.imap(work, [r[3] for r in rows], chunksize=2))
    ok = [r for r in rows if isinstance(res[r[3]], dict)]
    for m in MODELS:
        np.savez_compressed(f"{OUT}/site_{m}.npz", X=np.stack([res[r[3]][m] for r in ok]), sid=np.array([r[0] for r in ok]),
                            gender=np.array([r[1] for r in ok]), jid=np.array([r[2] for r in ok]),
                            name=np.array([r[4] for r in ok]), title=np.array([r[5] for r in ok]))
    print(f"存好 {len(ok)} 段", flush=True)


def cmd_eval():
    import voice_eval
    import gender_train as gt
    print("=" * 20, "① 认人：两种错误一样多的点（EER，越小越好）", "=" * 20)
    print("  一次对一次 = 两次上传直接比；k 对 k = 两边各交过 k 次，所有对取平均（网站现在的比法）")
    for name in SETS:
        print(f"\n【{name}】")
        for m in MODELS:
            U = voice_eval.uploads(f"{OUT}/feat_{name}_{m}.npz")
            E = np.stack([u[3] for u in U])
            raw = E @ E.T
            tar, non, nsg = voice_eval.pairs(U, lambda i, k: float(raw[i, k]))
            e, t = voice_eval.eer(tar, non)
            e_sg, _ = voice_eval.eer(tar, nsg)
            line = f"  {m:11s} 一次对一次 EER {e:5.1%}（门槛 {t:.2f}；只比同性别的不同人 {e_sg:5.1%}）"
            for k in (2, 4):
                tk, nk, _ = voice_eval.multi(U, k, k, "mean")
                if len(tk):
                    ek, tt = voice_eval.eer(tk, nk)
                    line += f"；{k} 对 {k} {ek:5.1%}（门槛 {tt:.2f}）"
            # 门槛定在"同一个人被拆开 5%"时，两个人被合成一个有多少
            th = np.percentile(tar, 5)
            line += f"；拆开 5% 时合错 {np.mean(non >= th):.2%}"
            print(line, flush=True)

    print("\n" + "=" * 20, "② 男女分类（逻辑回归，和网站上的一样训练）", "=" * 20)
    for m in MODELS:
        a, s, o = (f"{OUT}/feat_{n}_{m}.npz" for n in SETS)
        X, y, spk, src = gt.load([a, s], ["A"])
        seg, per, wrong, preds = gt.cv(X, y, spk, k=5, src=src)
        sing = src == "m4singer_" + m
        seg_s = float(np.mean((preds[sing] > 0.5) == (y[sing] == 1)))
        Xa, ya, sa, _ = gt.load([a], ["A"])
        Xs, ys, ss, _ = gt.load([s])
        sp2si = gt.score(gt.fit(Xa, ya, sa), Xs, ys, ss)
        clf = gt.fit(X, y, spk, src=src)
        Xo, yo, so, _ = gt.load([o])
        osg = gt.score(clf, Xo, yo, so)
        print(f"  {m:11s} 交叉检验（说话 + M4Singer）按段 {seg:.1%}、按人 {per:.1%}（唱歌那份按段 {seg_s:.1%}）；"
              f"只用说话训练 → 唱歌 {sp2si[0]:.1%}（拿不准 {sp2si[2]:.0%}）；"
              f"没见过的 OpenSinger 按段 {osg[0]:.1%}、按人 {osg[1]:.1%}（{osg[3]} 人，拿不准 {osg[2]:.0%}）", flush=True)
        sp = f"{OUT}/site_{m}.npz"
        if os.path.exists(sp):
            d = np.load(sp)
            lab = d["gender"] != ""
            p = clf.predict_proba(d["X"][lab])[:, 1]
            yy = d["gender"][lab] == "female"
            sids = d["sid"][lab]
            per_ok = [((p[sids == g].mean() > 0.5) == yy[sids == g][0]) for g in np.unique(sids)]
            print(f"  {'':11s} 网站上标了男女的：按段 {int(np.sum((p > 0.5) == yy))}/{len(p)} 对、按浏览器 {sum(per_ok)}/{len(per_ok)} 对；"
                  f"每段女的把握（男 → 女）：男 {np.round(np.sort(p[~yy]), 2).tolist()}  女最低 5 段 {np.round(np.sort(p[yy])[:5], 2).tolist()}", flush=True)

    print("\n" + "=" * 20, "③ 网站上的录音：同一个人唱不同的歌，还认不认得出", "=" * 20)
    print("  人 = 管理员起的名字（没名字的按浏览器）；同一个人同一首歌 / 不同的歌、不同的人分开看。门槛是各模型自己的 EER 门槛，所以只比\"分得开不开\"")
    for m in MODELS:
        sp = f"{OUT}/site_{m}.npz"
        if not os.path.exists(sp):
            continue
        d = np.load(sp)
        who = np.array([n if n else "sid:" + s for n, s in zip(d["name"], d["sid"])])
        tt = np.array([re.sub(r"[（(].*?[）)]|\s+", "", t) for t in d["title"]])
        S = d["X"] @ d["X"].T
        same_song, diff_song, diff_person = [], [], []
        for i in range(len(S)):
            for k in range(i + 1, len(S)):
                if who[i] == who[k]:
                    (same_song if tt[i] == tt[k] else diff_song).append(S[i, k])
                else:
                    diff_person.append(S[i, k])
        f = lambda a: f"中位 {np.median(a):.2f}（{np.min(a):.2f}–{np.max(a):.2f}，{len(a)} 对）" if len(a) else "—"
        dp = np.array(diff_person)
        ds = np.array(diff_song)
        sep = np.mean(ds[:, None] > dp[None, :]) if len(ds) and len(dp) else float("nan")
        print(f"  {m:11s} 同一个人同一首歌 {f(same_song)}；同一个人不同的歌 {f(diff_song)}；不同的人 {f(diff_person)}")
        print(f"  {'':11s} 随便拿一对\"同一个人不同的歌\"和一对\"不同的人\"，前者更像的比例 {sep:.1%}", flush=True)


if __name__ == "__main__":
    {"embed": cmd_embed, "site": cmd_site, "eval": cmd_eval}[sys.argv[1]]()
