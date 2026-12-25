# -*- coding: utf-8 -*-
"""
在网站自己的录音上检验男女分类器：管理员页标了男女的人当标准答案；和现在的"唱的 1 离哪个八度近"规则比。
没标的人也列出来（电脑猜的男女、把握多大），方便管理员核对、去标。

用法（node3，网站的环境）：
  SINGING_DATA=/data/singing/data /opt/singing/venv/bin/python gender_site_eval.py /data/voice/models/gender_lr.json
"""
import glob
import json
import math
import os
import sys

DATA = os.environ.get("SINGING_DATA", "/data/singing/data")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "网站"))
sys.path.insert(0, "/opt/singing/app/网站")
import score_edit  # noqa: E402

PC = {"C": 0, "C#": 1, "Db": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}


def p_female(model, v):
    z = sum(w * x for w, x in zip(model["w"], v)) + model["b"]
    return 1 / (1 + math.exp(-z))


def pitch_rule(job_dir, job):
    """现在 svs_worker.decide 的规则：唱的"1"离调号的第 3 组近 → 男，离第 4 组近 → 女"""
    hz = score_edit.sung_one(job_dir)
    if not hz:
        return None
    key = job.get("key") or "C"
    m = 69 + 12 * math.log2(hz / 440.0)
    k3 = 60 + PC.get(key, 0) - 12
    return "male" if abs(m - k3) < abs(m - (k3 + 12)) else "female"


if __name__ == "__main__":
    model = json.load(open(sys.argv[1], encoding="utf-8"))
    people = {}
    for f in glob.glob(os.path.join(DATA, "history", "*.json")):
        h = json.load(open(f, encoding="utf-8"))
        sid = os.path.basename(f)[:-5]
        for j in h.get("jobs", []):
            d = os.path.join(DATA, "jobs", j)
            vp = os.path.join(d, "voice.json")
            if not os.path.exists(vp):
                continue
            try:
                job = json.load(open(os.path.join(d, "job.json"), encoding="utf-8"))
                v = json.load(open(vp, encoding="utf-8"))["v"]
            except (OSError, ValueError, KeyError):
                continue
            people.setdefault(sid, dict(label=h.get("gender", ""), name=h.get("name", ""), rows=[]))
            people[sid]["rows"].append((j, p_female(model, v), pitch_rule(d, job)))
    n_ok = r_ok = n = 0
    print("标了男女的人：")
    for sid, p in people.items():
        if not p["label"]:
            continue
        for j, pf, rule in p["rows"]:
            guess = "female" if pf > 0.5 else "male"
            n += 1; n_ok += guess == p["label"]; r_ok += rule == p["label"]
            print(f"  {p['name'] or sid[:8]}（标的：{p['label']}） {j[:8]}  分类器 女的把握 {pf:.2f} → {guess}{'' if guess == p['label'] else ' ✗'}；"
                  f"唱的1规则 → {rule}{'' if rule == p['label'] else ' ✗'}")
    if n:
        print(f"一共 {n} 段：分类器对 {n_ok}，唱的1规则对 {r_ok}")
    print("\n没标的人（电脑猜的，供管理员核对）：")
    for sid, p in sorted(people.items(), key=lambda t: -len(t[1]["rows"])):
        if p["label"]:
            continue
        ps = [r[1] for r in p["rows"]]
        avg = sum(ps) / len(ps)
        print(f"  {p['name'] or sid[:8]}：{len(ps)} 段，女的把握平均 {avg:.2f}（{min(ps):.2f}–{max(ps):.2f}）→ "
              f"{'女' if avg > 0.5 else '男'}{'（拿不准）' if 0.3 < avg < 0.7 else ''}；唱的1规则：{[r[2] for r in p['rows']]}")
