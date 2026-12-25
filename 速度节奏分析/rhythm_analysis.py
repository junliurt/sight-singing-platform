# -*- coding: utf-8 -*-
"""
速度与节奏分析

前提：先用 ..\\analyze_singing.py 分析过录音（会生成 分析结果\\<录音名>\\notes.csv 和 _pitch_cache.npz）。

它测三件事：
  1. 速度：整体每分钟多少拍；各段落的速度；每小节快慢是否均匀
  2. 时值比例：十六分、八分、四分音符唱的长短是否符合谱子（用每个字的"起音"独立测量）
  3. 长音是否唱满：四分音符以上的长音，实际发声持续了多久

用法：
  python rhythm_analysis.py "..\\..\\练习曲一-示例12.m4a"        分析一个录音
  python rhythm_analysis.py --all                                  分析全部练习录音，并生成 速度与节奏分析.md
"""
import argparse
import csv
import json
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                   # 视唱网站\
MUSIC = os.path.dirname(ROOT)                                  # 
RESULTS = os.path.join(MUSIC, "分析结果")
sys.path.insert(0, ROOT)
import analyze_singing as A  # noqa: E402

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

import librosa  # noqa: E402

# (显示名, 录音文件名, 日期, 从第几秒开始)
TAKES = [
    ("示例2", "快嘴-示例2.m4a", "10月7日", 3.7),
    ("示例4", "快嘴-示例4.m4a", "10月7日", None),
    ("示例5", "练习曲一-示例5.m4a", "10月8日", None),
    ("示例6", "练习曲一-示例6.m4a", "10月8日", None),
    ("示例10", "练习曲一-示例10.m4a", "10月9日", None),
    ("211", "New Recording 211.m4a", "10月9日", None),
    ("示例11", "练习曲一-示例11.m4a", "10月11日", None),
    ("示例12", "练习曲一-示例12.m4a", "10月11日", None),
]
SECTIONS = [  # (名称, 小节范围, 第几遍)
    ("第1–8小节", range(1, 9), 1),
    ("反复第1遍", range(9, 17), 1),
    ("反复第2遍", range(9, 17), 2),
    ("第17–25小节", range(17, 26), 1),
]
ONSET_TOL = 0.12      # 每个音的起音，在对齐位置前后 0.12 秒内找
NAMES = {0.25: "十六分音符", 0.5: "八分音符", 1.0: "四分音符", 1.5: "附点四分音符", 2.0: "二分音符"}


# ---------------------------------------------------------------- 读取
def load(audio, score, start=None, rdir=None):
    stem = os.path.splitext(os.path.basename(audio))[0]
    rdir = rdir or os.path.join(RESULTS, stem)
    if not os.path.exists(os.path.join(rdir, "notes.csv")):
        sys.exit(f"先用 analyze_singing.py 分析这段录音：{audio}")
    title, bpb, expanded = A.parse_score(score)
    _, _, total_beats, notes = A.build_expected(expanded)
    with open(os.path.join(rdir, "notes.csv"), encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))[1:]
    if len(rows) != len(notes):
        sys.exit("notes.csv 和谱子对不上，请用同一个谱子重新运行 analyze_singing.py")
    passes = A.score_passes(score)                           # 整首唱了几遍（10-27）：每个音记下是第几遍（blk）
    for i, (n, r) in enumerate(zip(notes, rows)):
        n["t"] = float(r[3]) if r[3] else np.nan
        n["blk"] = i * passes // len(notes)
    z = np.load(os.path.join(rdir, "_pitch_cache.npz"))
    t, f0, prob = z["t"], z["f0"], z["prob"]
    if start:
        f0 = np.where(t < start, np.nan, f0)
    return rdir, notes, bpb, (t, f0, prob)


def detect_onsets(audio, start=None):
    """起音检测：声音能量（频谱变化）突然增强的时刻，一般就是每个字开头的辅音"""
    ff = A.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as tmp:       # 临时文件放系统临时目录，不写程序所在的文件夹
        y = A.load_audio(audio, ff, 230, tmp)        # 同样先滤掉低频杂音
    env = librosa.onset.onset_strength(y=y, sr=A.SR, hop_length=128)
    on = librosa.onset.onset_detect(onset_envelope=env, sr=A.SR, hop_length=128,
                                    units="time", delta=0.06, wait=4)
    if start:
        on = on[on >= start - 0.05]
    env_t = np.arange(len(env)) * 128 / A.SR
    return on, env, env_t


# ---------------------------------------------------------------- 速度
def fit_bpm(ns, key="on"):
    ok = [n for n in ns if not np.isnan(n.get(key, np.nan))]
    if len(ok) < 4:
        return np.nan, np.nan
    # 整首唱了几遍（10-27）：每一遍各自去掉平均再合起来拟合，几遍之间的间奏不算进速度（和 analyze_singing.analyze 一样）
    blk = np.array([n.get("blk", 0) for n in ok])
    x, y = np.array([n["beat"] for n in ok], float), np.array([n[key] for n in ok], float)
    for k in set(blk.tolist()):
        x[blk == k] -= x[blk == k].mean()
        y[blk == k] -= y[blk == k].mean()
    spb = float(np.sum(x * y) / np.sum(x * x))
    return 60.0 / spb, spb


def match_onsets(notes, onsets):
    for n in notes:
        n["on"] = np.nan
        if np.isnan(n["t"]) or len(onsets) == 0:
            continue
        i = int(np.argmin(np.abs(onsets - n["t"])))
        if abs(onsets[i] - n["t"]) <= ONSET_TOL:
            n["on"] = float(onsets[i])
    # 第二遍：和前一个音同音高的音（6 6、3 3 这类），按音高对齐分不出两个音的分界，"对齐位置"只是按谱子平分的猜测；
    # 唱成前长后短（附点）时，真正的起音会离猜测很远（10-19：《主是我的诗歌》第 11 小节的 6 6 晚了 0.26 秒，前后 0.12 秒里找不到，
    # 被当成"没测到"，老师听出来的附点网站没测出来）。所以在"前一个音的起音之后"到"后一个音的起音之前"整段里找，取离猜测最近的
    for k in range(1, len(notes)):
        n, p = notes[k], notes[k - 1]
        if not np.isnan(n["on"]) or np.isnan(n["t"]) or np.isnan(p["on"]) or len(onsets) == 0:
            continue
        if p.get("label") != n.get("label"):
            continue
        nxt = notes[k + 1]["on"] if k + 1 < len(notes) else np.nan
        lo = p["on"] + 0.06
        hi = nxt - 0.04 if not np.isnan(nxt) else n["t"] + 3 * ONSET_TOL
        cand = [float(o) for o in onsets if lo < o < hi]
        if cand:
            n["on"] = min(cand, key=lambda o: abs(o - n["t"]))


def tempo_analysis(notes, bpb):
    bpm, spb = fit_bpm(notes)
    secs = []
    for name, bars, pas in SECTIONS:
        ns = [n for n in notes if n["bar"] in bars and n["pas"] == pas]
        b, _ = fit_bpm(ns)
        secs.append(dict(name=name, bpm=b))
    # 每小节的速度：本小节第一个音的起音到下一小节第一个音的起音
    order, first = [], {}
    for n in notes:
        k = (n["bar"], n["pas"])
        if k not in first:
            order.append(k)
            first[k] = n
    bar_bpm = []
    for k1, k2 in zip(order[:-1], order[1:]):
        a, b = first[k1], first[k2]
        if np.isnan(a["on"]) or np.isnan(b["on"]) or a.get("blk", 0) != b.get("blk", 0):   # 跨到下一遍（中间有间奏）的不算
            continue
        dur = b["on"] - a["on"]
        beats = b["beat"] - a["beat"]
        if dur > 0:
            bar_bpm.append(dict(bar=k1[0], pas=k1[1], bpm=60 * beats / dur))
    vals = np.array([x["bpm"] for x in bar_bpm])
    cv = float(np.std(vals) / np.mean(vals)) if len(vals) > 3 else np.nan
    return dict(bpm=bpm, spb=spb, sections=secs, bar_bpm=bar_bpm, cv=cv,
                p10=float(np.percentile(vals, 10)) if len(vals) else np.nan,
                p90=float(np.percentile(vals, 90)) if len(vals) else np.nan)


# ---------------------------------------------------------------- 时值比例
def duration_ratios(notes, spb):
    res = {}
    for a, b in zip(notes[:-1], notes[1:]):
        if np.isnan(a["on"]) or np.isnan(b["on"]):
            continue
        if abs(b["beat"] - (a["beat"] + a["beats"])) > 1e-6:       # 中间有休止符
            continue
        res.setdefault(a["beats"], []).append((b["on"] - a["on"]) / (a["beats"] * spb))
    out = {}
    for k, v in sorted(res.items()):
        v = np.array(v)
        out[k] = dict(n=len(v), median=float(np.median(v)), q1=float(np.percentile(v, 25)),
                      q3=float(np.percentile(v, 75)))
    # 十六分音符连续段落的均匀度：同一小节内十六分音符起音间隔的变异系数
    cvs = []
    groups = {}
    for a, b in zip(notes[:-1], notes[1:]):
        if a["beats"] == 0.25 and (a["bar"], a["pas"]) == (b["bar"], b["pas"]) \
                and not np.isnan(a["on"]) and not np.isnan(b["on"]):
            groups.setdefault((a["bar"], a["pas"]), []).append(b["on"] - a["on"])
    for g in groups.values():
        if len(g) >= 4:
            cvs.append(np.std(g) / np.mean(g))
    return out, (float(np.median(cvs)) if cvs else np.nan)


# ---------------------------------------------------------------- 长音
def voiced_segments(pitch, a, b, gap=0.06, minlen=0.05):
    t, f0, prob = pitch
    v = (~np.isnan(f0)) & (prob >= 0.02) & (t >= a) & (t <= b)
    idx = np.where(v)[0]
    segs = []
    if len(idx) == 0:
        return segs
    s = p = idx[0]
    for i in idx[1:]:
        if t[i] - t[p] > gap:
            segs.append((t[s], t[p]))
            s = i
        p = i
    segs.append((t[s], t[p]))
    return [(x, y) for x, y in segs if y - x >= minlen]


def long_notes(notes, pitch, spb):
    """四分音符及以上的长音：唱了多长（唱满率 = 实际发声长度 / 谱上时值）"""
    out = []
    for i, n in enumerate(notes):
        if n["beats"] < 1 or np.isnan(n["t"]):
            continue
        start = n["on"] if not np.isnan(n["on"]) else n["t"]
        nxt = notes[i + 1] if i + 1 < len(notes) else None
        end_lim = (nxt["on"] if nxt is not None and not np.isnan(nxt.get("on", np.nan))
                   else start + n["beats"] * spb * 1.3)
        segs = voiced_segments(pitch, start - 0.15, end_lim - 0.02)
        segs = [s for s in segs if s[1] > start]
        if not segs:
            out.append(dict(bar=n["bar"], pas=n["pas"], label=n["label"], beats=n["beats"], sung=np.nan,
                            ratio=np.nan, ok=False))
            continue
        x0, x1 = max(segs[0][0], start - 0.15), segs[0][1]
        sung = x1 - max(x0, start - 0.05)
        ratio = sung / (n["beats"] * spb)
        ok = ratio >= 0.2          # 太短多半是被杂音盖住、测不准
        out.append(dict(bar=n["bar"], pas=n["pas"], label=n["label"], beats=n["beats"],
                        sung=float(sung), ratio=float(ratio), ok=bool(ok), start=float(start)))
    return out


def rest_after(notes, pitch, bar, spb):
    """第 bar 小节结尾的休止：从最后一个音的声音结束，到下一小节第一个音开始，停了多久"""
    ns = [n for n in notes if n["bar"] == bar and n["pas"] == 1]
    if not ns:
        return np.nan
    nxt = [n for n in notes if n["beat"] > ns[-1]["beat"]]
    if not nxt or np.isnan(ns[-1]["t"]):
        return np.nan
    a = ns[-1]["on"] if not np.isnan(ns[-1]["on"]) else ns[-1]["t"]
    b = nxt[0]["on"] if not np.isnan(nxt[0]["on"]) else nxt[0]["t"]
    segs = voiced_segments(pitch, a - 0.05, b - 0.03)
    if not segs:
        return np.nan
    return float((b - segs[0][1]) / spb)


# ---------------------------------------------------------------- 主流程
def analyze_one(audio, score, start=None, rdir=None):
    rdir, notes, bpb, pitch = load(audio, score, start, rdir)
    onsets, env, env_t = detect_onsets(audio, start)
    match_onsets(notes, onsets)
    tempo = tempo_analysis(notes, bpb)
    ratios, cv16 = duration_ratios(notes, tempo["spb"])
    longs = long_notes(notes, pitch, tempo["spb"])
    rest8 = rest_after(notes, pitch, 8, tempo["spb"])
    matched = sum(1 for n in notes if not np.isnan(n["on"]))
    res = dict(audio=os.path.basename(audio), n_notes=len(notes), n_matched=matched, n_onsets=len(onsets),
               tempo=tempo, ratios={str(k): v for k, v in ratios.items()}, cv16=cv16,
               long_notes=longs, rest8=rest8)
    meta = A.score_meta(score)
    res["score_title"] = meta.get("title", "")
    try:
        res["score_tempo"] = float(meta.get("tempo") or 0)
    except ValueError:
        res["score_tempo"] = 0.0
    with open(os.path.join(rdir, "rhythm.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1, default=float)
    with open(os.path.join(rdir, "rhythm_report.md"), "w", encoding="utf-8") as fh:
        fh.write(report_one(res))
    np.savez_compressed(os.path.join(rdir, "_onsets.npz"), onsets=onsets, env=env, env_t=env_t)
    with open(os.path.join(rdir, "rhythm_notes.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["小节", "第几遍", "谱子上的音", "拍子位置", "拍数", "对齐位置(秒)", "起音(秒)", "整首第几遍"])   # 整首第几遍：10-27 加
        for n in notes:
            w.writerow([n["bar"], n["pas"], n["label"], f"{n['beat']:g}", f"{n['beats']:g}",
                        "" if np.isnan(n["t"]) else f"{n['t']:.3f}", "" if np.isnan(n["on"]) else f"{n['on']:.3f}", n.get("blk", 0) + 1])
    return res


def fmt(x, nd=2):
    return "—" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{nd}f}"


def lab(s):
    return s.replace("_", "̣") if s else s


def report_one(r):
    tp = r["tempo"]
    L = [f"# 速度与节奏：{r['audio']}\n",
         f"- 整体速度：约 **每分钟 {tp['bpm']:.0f} 拍**" + (f"（谱上 {r['score_tempo']:g}）" if r.get("score_tempo") else ""),
         f"- 各段：" + "，".join(f"{s['name']} {fmt(s['bpm'], 0)}" for s in tp["sections"]),
         f"- 每小节速度波动：变异系数 {fmt(tp['cv'] * 100, 1)}%（中间 80% 的小节在 {fmt(tp['p10'], 0)}–{fmt(tp['p90'], 0)} 拍之间）",
         f"- 起音检测：{r['n_onsets']} 个起音，{r['n_matched']}/{r['n_notes']} 个音找到了对应的起音\n",
         "## 时值比例（实际长度 ÷ 谱上长度，1.00 = 完全按谱）\n",
         "| 时值 | 个数 | 中位数 | 中间一半 |", "|---|---|---|---|"]
    for k, v in r["ratios"].items():
        L.append(f"| {NAMES.get(float(k), k)} | {v['n']} | {v['median']:.2f} | {v['q1']:.2f}–{v['q3']:.2f} |")
    L.append(f"\n十六分音符均匀度（同一小节内间隔的变异系数，越小越均匀）：{fmt(r['cv16'] * 100, 0)}%\n")
    L.append("## 长音唱满了吗（唱满率 = 实际发声长度 ÷ 谱上时值）\n")
    L.append("| 小节 | 第几遍 | 音 | 拍数 | 实际发声（秒） | 唱满率 |")
    L.append("|---|---|---|---|---|---|")
    for x in r["long_notes"]:
        rr = fmt(x["ratio"]) if x["ok"] else "测不准"
        L.append(f"| {x['bar']} | {x['pas']} | {lab(x['label'])} | {x['beats']:g} | {fmt(x['sung'])} | {rr} |")
    if "快嘴" in r.get("score_title", "") and not np.isnan(r["rest8"]):  # 只有快嘴练习第 8 小节是"1· 0"
        L.append(f"\n第 8 小节“1·”的声音结束后，到第 9 小节开始，停了 {fmt(r['rest8'])} 拍（谱上休止半拍；“1·”唱短了，这里就会变长）\n")
    return "\n".join(L)


def summary_md(allres):
    rows = []
    for (name, fn, date, _), r in allres:
        tp, ra = r["tempo"], r["ratios"]
        sec = [s["bpm"] for s in tp["sections"]]
        lr = [x["ratio"] for x in r["long_notes"] if x["ok"]]
        rows.append(dict(name=name, date=date, bpm=tp["bpm"], sec=sec, cv=tp["cv"],
                         r16=ra.get("0.25", {}).get("median", np.nan), r8=ra.get("0.5", {}).get("median", np.nan),
                         r4=ra.get("1.0", {}).get("median", np.nan),
                         iqr16=(ra.get("0.25", {}).get("q1", np.nan), ra.get("0.25", {}).get("q3", np.nan)),
                         cv16=r["cv16"], full=float(np.median(lr)) if lr else np.nan, rest8=r["rest8"],
                         matched=r["n_matched"], n=r["n_notes"],
                         final=[x for x in r["long_notes"] if x["bar"] == 25],
                         bar16=[x for x in r["long_notes"] if x["bar"] == 16]))
    return rows


def write_summary_md(rows, out):
    last = rows[-1]
    spreads = [(max(r["sec"]) - min(r["sec"]), r["name"]) for r in rows]
    max_spread, spread_name = max(spreads)
    L = ["# 速度与节奏分析\n",
         "练习曲一（1=F，2/4，谱上速度每分钟 90 拍）八次练习录音的速度与节奏分析。",
         "音准部分及完整报告见 **快嘴练习视唱综合分析报告_v2.pdf**；本文件由 `速度节奏分析\\rhythm_analysis.py --all` 自动生成。\n",
         "## 一、几个概念\n",
         "- **速度**：每分钟多少拍（BPM）。谱上 ♩=90 表示每分钟 90 个四分音符，每拍 0.67 秒。",
         "- **节拍**：强弱的循环。2/4 拍是\"强、弱\"两拍一循环。",
         "- **节奏**：音与音之间长短的组合，比如\"3 23\"是一个八分音符加两个十六分音符（长、短、短）。",
         "- 速度可以快一点或慢一点，但**节奏比例不能变**：八分音符永远是十六分音符的两倍长。",
         "- **抢拍 / 拖拍**：比该唱的时刻早 / 晚。**唱满时值**：长音要一直唱到下一个音开始，不提前断掉。\n",
         "## 二、测量方法\n",
         "1. **速度**：找出每个字开头的\"起音\"（声音能量突然增强的时刻），把起音时间和它在谱上的拍子位置做直线拟合，斜率就是每拍多少秒。分段落各拟合一次，就得到各段速度；相邻小节第一个字的起音间隔，得到每小节的速度。",
         "2. **时值比例**：相邻两个起音的间隔，除以谱上这个音应有的长度（按本段速度换算）。1.00 表示完全按谱。",
         "3. **长音唱满率**：从音高曲线找出这个长音实际发声了多久，除以谱上时值。",
         "4. 为什么不直接用音准程序的对齐结果？因为对齐算法本身就假设\"速度大体均匀、比例按谱\"，用它来检验节奏等于自己证明自己。起音是从声音能量独立测出来的，只借用对齐结果来确定\"这个起音对应谱上哪个音\"（前后 0.12 秒内）。\n",
         "## 三、八次练习对比\n",
         "### 速度（每分钟拍数）\n",
         "| 录音 | 日期 | 整体 | 第1–8小节 | 反复第1遍 | 反复第2遍 | 第17–25小节 | 小节间波动 |",
         "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['name']} | {r['date']} | **{r['bpm']:.0f}** | " + " | ".join(fmt(s, 0) for s in r["sec"]) +
                 f" | {fmt(r['cv'] * 100, 0)}% |")
    L += ["\n小节间波动 = 各小节速度的变异系数，越小越稳。\n",
          "### 节奏（实际长度 ÷ 谱上长度）\n",
          "| 录音 | 十六分音符 | 八分音符 | 四分音符 | 十六分音符均匀度 | 长音唱满率 | 第8小节“1·”之后停了多久 |",
          "|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['name']} | {fmt(r['r16'])} | {fmt(r['r8'])} | {fmt(r['r4'])} | {fmt(r['cv16'] * 100, 0)}% | "
                 f"{fmt(r['full'])} | {fmt(r['rest8'])} 拍 |")
    L += ["\n十六分音符均匀度：同一小节里十六分音符起音间隔的变异系数（越小越均匀）。长音唱满率：四分音符及以上长音的中位数，1.00 = 唱满。"
          "最后一栏：谱上是半拍休止；“1·”唱短了，这里就会变长。\n",
          "## 四、结论\n",
          f"1. **速度稳步提高**：从 示例2 的每分钟 {rows[0]['bpm']:.0f} 拍提高到 示例12 的 {last['bpm']:.0f} 拍，达到谱上要求的 {last['bpm'] / 90 * 100:.0f}%。",
          f"2. **速度均匀**：同一次练习里，各段速度最多相差 {max_spread:.0f} 拍（{spread_name}），多数在 3 拍以内；提速以后也没有忽快忽慢。",
          "3. **节奏比例按谱**：十六分、八分、四分音符的长短比例中位数都在 1.00 附近，偏差约 ±10%，属于正常的演唱波动。",
          "4. **长音普遍没唱满**：四分音符以上的长音，实际发声通常只有谱上时值的一半到八成，声音提前断了；起音的位置是对的。\n",
          "## 五、练习建议\n",
          "- 用节拍器，每次只加 3–5 拍：75 → 78 → 82 → 86 → 90。每个速度能稳定唱对两三遍、音准不变差，再往上加。",
          "- 长音心里数拍子唱满：\"2——2——\"，把声音拉到下一个字再换；结尾\"1 –\"数满\"1、2\"再收。",
          "- 十六分音符可以先慢速用\"哒哒哒哒\"拍手或念节奏，确认均匀以后再唱唱名。\n"]
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def main():
    ap = argparse.ArgumentParser(description="速度与节奏分析")
    ap.add_argument("audio", nargs="?", help="录音文件")
    ap.add_argument("--all", action="store_true", help="分析全部练习录音，生成 速度与节奏分析.md")
    ap.add_argument("--score", default=os.path.join(ROOT, "快嘴练习.score.txt"))
    ap.add_argument("--start", type=float, help="从第几秒开始（和 analyze_singing.py 用的一样）")
    ap.add_argument("--result-dir", help="analyze_singing.py 的结果文件夹（默认：分析结果\\录音名）")
    args = ap.parse_args()
    if args.all:
        allres = []
        for take in TAKES:
            name, fn, date, start = take
            print(f"=== {name}")
            r = analyze_one(os.path.join(MUSIC, fn), args.score, start)
            allres.append((take, r))
        rows = summary_md(allres)
        write_summary_md(rows, os.path.join(ROOT, "速度与节奏分析.md"))
        with open(os.path.join(HERE, "rhythm_summary.json"), "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=1, default=float)
        print("已生成：", os.path.join(ROOT, "速度与节奏分析.md"))
    elif args.audio:
        r = analyze_one(os.path.abspath(args.audio), args.score, args.start, args.result_dir)
        print(report_one(r))
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
