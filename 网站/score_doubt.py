# -*- coding: utf-8 -*-
"""
谱子可能写错的音（10-27 你定的）：三个以上不同的人在同一首歌的同一个音上，都"唱错"成同一个音——
多半不是大家都唱错了，而是谱子（识谱）把这个音写错了，标出来请人对照原谱看一下。

还要超过唱到这个音的人数的一半（不然是难唱、不是写错）。每个人只算一次（同一个人练了几次，用最近的一次）。"唱错成同一个音" = 扣掉附近整体偏移后（和"唱准的音"同一个数）
偏了 0.7 个半音以上，按半音取整一样（都高了 1 个半音、都低了 2 个半音……）。
两次结果的谱子可能不是同一个版本：只有那个位置谱上写的是同一个音才放在一起比。
"""
import csv
import os

MIN_PEOPLE = 3       # 至少几个不同的人唱成同一个音
WRONG = 0.7          # 偏多少算唱错（和"唱准的音"一样）
NAMES = ["1", "#1", "2", "#2", "3", "4", "#4", "5", "#5", "6", "b7", "7"]
DEG = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11}


def semitone(label):
    """notes.csv 里"谱子上的音"（低5、高1、#4、b7）→ 相对"1"的半音数；看不懂返回 None"""
    s = (label or "").strip()
    octv = s.count("高") - s.count("低") + 2 * (s.count("倍高") - s.count("倍低"))
    s = s.replace("倍", "").replace("高", "").replace("低", "")
    acc = 1 if s.startswith(("#", "升")) else -1 if s.startswith(("b", "降")) else 0
    d = s[-1:] if s else ""
    return DEG[d] + acc + 12 * octv if d in DEG else None


def name_of(semi):
    """半音数 → 简谱写法（低7、高1、#4）"""
    octv, k = divmod(semi, 12)
    return ("低" * -octv if octv < 0 else "高" * octv) + NAMES[k]


def read_notes(job_dir):
    """一次结果每个有音高的音：{(小节, 小节里第几个有音高的音（从 1 数）): (谱上的音, 偏差取整)}；每个位置用最先唱的那一遍"""
    out, count = {}, {}
    try:
        with open(os.path.join(job_dir, "notes.csv"), encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                try:
                    bar, ps = int(r["小节"]), int(r.get("第几遍") or 1)
                except (KeyError, ValueError):
                    continue
                count[(bar, ps)] = count.get((bar, ps), 0) + 1
                pos = (bar, count[(bar, ps)])
                try:
                    err = float(r.get("扣掉小节整体偏移后(半音)") or "")
                except ValueError:
                    err = None
                if pos not in out and err is not None:
                    out[pos] = ((r.get("谱子上的音") or "").strip(), round(err) if abs(err) > WRONG else 0)
    except OSError:
        pass
    return out


def find(results):
    """results：[(人, 结果文件夹), ...]（每个人一次）→ [dict(bar, k, label, like, n, of), ...]，按小节排：
    第 bar 小节第 k 个有音高的音，谱上是 label，n 个人（共 of 个人唱到这个音）都唱成了 like"""
    per = {}
    for person, d in results:
        for pos, (label, w) in read_notes(d).items():
            per.setdefault((pos, label), {})[person] = w
    out = []
    for ((bar, k), label), who in per.items():
        votes = {}
        for w in who.values():
            if w:
                votes[w] = votes.get(w, 0) + 1
        if not votes:
            continue
        w, n = max(votes.items(), key=lambda x: x[1])
        s = semitone(label)
        # 还要超过唱到这个音的人数的一半（10-27 上线时看到：快嘴练习好几处"10 个人里 3 个"唱错，大多数人唱的是谱上的音，那是难唱，不是谱子错）
        if n >= MIN_PEOPLE and n * 2 > len(who) and s is not None:
            out.append(dict(bar=bar, k=k, label=label, like=name_of(s + w), n=n, of=len(who)))
    return sorted(out, key=lambda x: (x["bar"], x["k"]))
