# -*- coding: utf-8 -*-
"""
男女分类器的训练数据：把带男女标签的录音都算成声纹（256 个数），存成一个 .npz。
标签不用人标，从数据集自己带的信息读：
  AISHELL-3：spk-info.txt 里每个说话人的 gender（male / female）
  M4Singer ：文件夹名开头的声部（Soprano、Alto = 女；Tenor、Bass = 男），比如 "Alto-1#newboy"
  OpenSinger：最上一层文件夹 ManRaw = 男、WomanRaw = 女；下面一层 "<歌手编号>_<歌名>"（男女的歌手编号各自从 0 数，所以前面加上男 / 女区分）

用法（node3，声纹环境）：
  /data/voice/venv/bin/python gender_data.py aishell3 /data/voice/train/aishell3 /data/voice/train/feat_aishell3.npz
  /data/voice/venv/bin/python gender_data.py m4singer /data/voice/train/m4singer /data/voice/train/feat_m4singer.npz --per 300
特征和网站算声纹完全一样（voice_embed.embed），所以训练出来的分类器可以直接用在网站的 voice.json 上。
"""
import argparse
import glob
import os
import random
import sys
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import voice_embed  # noqa: E402

VOICE_PART = {"soprano": "female", "alto": "female", "tenor": "male", "bass": "male"}


def list_aishell3(root, per):
    info = {}
    for line in open(os.path.join(root, "spk-info.txt"), encoding="utf-8"):
        p = line.split()
        if len(p) >= 3 and not line.startswith("#") and p[2] in ("male", "female"):
            info[p[0]] = (p[2], p[1])                  # 性别、年龄段
    out = []
    for spk, (g, age) in sorted(info.items()):
        files = sorted(glob.glob(os.path.join(root, spk, "*.wav")))[:per]
        out += [(f, g, "aishell3:" + spk, age) for f in files]
    return out


def list_m4singer(root, per, seed=0):
    by = {}
    for d in sorted(glob.glob(os.path.join(root, "**", "*#*"), recursive=True)):
        if not os.path.isdir(d):
            continue
        name = os.path.basename(d)                     # "Alto-1#newboy"：声部-第几位#歌名
        singer = name.split("#")[0]
        g = VOICE_PART.get(singer.split("-")[0].lower())
        if g:
            by.setdefault((singer, g), []).extend(sorted(glob.glob(os.path.join(d, "*.wav"))))
    out, rnd = [], random.Random(seed)
    for (singer, g), files in sorted(by.items()):
        rnd.shuffle(files)                             # 每位歌手随机取（各首歌都有），不是只取前几首
        out += [(f, g, "m4singer:" + singer, singer.split("-")[0]) for f in files[:per]]
    return out


def list_opensinger(root, per, seed=0):
    by = {}
    for top, g in (("ManRaw", "male"), ("WomanRaw", "female")):
        for d in sorted(glob.glob(os.path.join(root, "**", top, "*"), recursive=True)):
            if not os.path.isdir(d):
                continue
            singer = ("M" if g == "male" else "F") + os.path.basename(d).split("_")[0]
            by.setdefault((singer, g), []).extend(sorted(glob.glob(os.path.join(d, "*.wav"))))
    out, rnd = [], random.Random(seed)
    for (singer, g), files in sorted(by.items()):
        rnd.shuffle(files)
        out += [(f, g, "opensinger:" + singer, g) for f in files[:per]]
    return out


def work(item):
    f, g, spk, extra = item
    try:
        return voice_embed.embed(f), g, spk, extra, f
    except Exception as e:                             # noqa: BLE001  坏文件跳过
        return None, g, spk, extra, f + "  错：" + str(e)[:80]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=("aishell3", "m4singer", "opensinger"))
    ap.add_argument("root")
    ap.add_argument("out")
    ap.add_argument("--per", type=int, default=20, help="每个人最多取几段")
    ap.add_argument("--procs", type=int, default=6)
    a = ap.parse_args()
    items = {"aishell3": list_aishell3, "m4singer": list_m4singer, "opensinger": list_opensinger}[a.kind](a.root, a.per)
    spks = {i[2] for i in items}
    print(f"{a.kind}：{len(spks)} 个人，{len(items)} 段；女 {sum(i[1] == 'female' for i in items)} 段，男 {sum(i[1] == 'male' for i in items)} 段", flush=True)
    X, y, spk, extra, files = [], [], [], [], []
    with Pool(a.procs) as pool:
        for k, (v, g, s, e, f) in enumerate(pool.imap(work, items, chunksize=8), 1):
            if v is None:
                print("跳过", f, flush=True)
                continue
            X.append(v); y.append(1 if g == "female" else 0); spk.append(s); extra.append(e); files.append(f)
            if k % 500 == 0:
                print(f"  {k}/{len(items)}", flush=True)
    np.savez_compressed(a.out, X=np.array(X, dtype=np.float32), y=np.array(y), spk=np.array(spk), extra=np.array(extra),
                        files=np.array(files))
    print(f"存好 {a.out}：{len(X)} 段", flush=True)
