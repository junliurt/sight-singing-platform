# -*- coding: utf-8 -*-
"""
在文件名标了"谱 / 词"的 259 段上评估 kind_detect：原来的规则 / 加"跳过开头" / 再加"比对歌词"。
没有真谱子，"谱上的歌词"用同一首歌另一段唱词录音认出来的字代替（自己那段不算）。
  python eval_259.py test/tok259.jsonl test/samples/map.tsv
"""
import collections
import json
import os
import re
import sys

import kind_detect as kd

tok = {}
for line in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(line)
    if "tokens" in r:
        tok[r["name"]] = r
rows = [l.rstrip("\n").split("\t") for l in open(sys.argv[2], encoding="utf-8")]


def song(src):
    b = os.path.basename(src)
    m = re.match(r"(\d{2,3})", b) or re.match(r"(.+?)(谱|词|普)", b)
    return m.group(1).strip("（(：: 首") if m else None


lyr_of = collections.defaultdict(dict)                    # 歌 → {录音编号: 认出来的字}
for name, kind, src in rows:
    if kind == "lyrics" and name in tok and song(src):
        lyr_of[song(src)][name] = "".join(tok[name]["tokens"])

res = collections.Counter()
wrong = []
for name, kind, src in rows:
    if name not in tok:
        continue
    t = tok[name]
    ref = "".join(v for k, v in lyr_of.get(song(src), {}).items() if k != name)
    a = kd.classify(t["tokens"], t["times"], None, skip=0)[0]
    b = kd.classify(t["tokens"], t["times"], None)[0]
    c, why = kd.classify(t["tokens"], t["times"], ref or None)
    res["n"] += 1
    res["有歌词可比"] += bool(ref)
    for k, v in (("原来的规则", a), ("跳过开头", b), ("跳过开头+比对歌词", c)):
        res[k] += v == kind
    if c != kind:
        wrong.append((name, kind, why, t["text"][:40], os.path.basename(src)))
n = res["n"]
print(f"共 {n} 段，其中 {res['有歌词可比']} 段有同一首歌的别的唱词录音可比")
for k in ("原来的规则", "跳过开头", "跳过开头+比对歌词"):
    print(f"  {k}：对 {res[k]} / {n}（{res[k] / n * 100:.1f}%）")
print("最后一种判错的：")
for w in wrong:
    print("  ", *w)
