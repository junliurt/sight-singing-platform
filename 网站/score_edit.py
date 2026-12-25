# -*- coding: utf-8 -*-
"""
可交互简谱、谱子编辑器的服务器端：
  score_json(谱子文件)      → 网页用的数据 {meta, bars}
  data_to_score(数据)       → 谱子文件文本（网页改好的谱子写回去）
  data_to_visual(数据)      → 识谱用的"看到的样子"写法（给谱库投票、判断唱了哪几小节用）
  note_marks(结果文件夹)    → 每个音唱得准不准（从 notes.csv 来）
数据格式：bars = [{"notes": [{"d": "5", "oct": -1, "acc": "", "beats": 0.5}, ...], "rs": 反复开始, "re": 反复结束}, ...]
"""
import csv
import json
import os
import re

import jianpu

KEYS = ["C", "C#", "Db", "D", "Eb", "E", "F", "F#", "Gb", "G", "Ab", "A", "Bb", "B"]
DURATIONS = [4, 3, 2, 1.5, 1, 0.75, 0.5, 0.375, 0.25, 0.125]   # 编辑器里能选的时值（拍）


def read_meta(path):
    meta = {"title": "", "key": "C", "beats_per_bar": 4.0, "tempo": 0}
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = re.split(r"(?:^|\s)#(?=\s|$)", raw)[0].strip()
            m = re.match(r"^(title|key|beats_per_bar|tempo)\s*:\s*(.*)$", line)
            if m:
                k, v = m.groups()
                if k == "beats_per_bar":
                    try:
                        v = float(v)
                    except ValueError:
                        v = 4.0
                elif k == "tempo":
                    try:
                        v = int(float(v))
                    except ValueError:
                        v = 0
                meta[k] = v
    return meta


def score_json(path):
    bars = [{"notes": [{"d": d, "oct": octv, "acc": acc, "beats": beats} for acc, d, octv, beats in b["notes"]],
             "rs": b["rs"], "re": b["re"], "mute": bool(b.get("mute")), "end2": int(b.get("end2") or 0),
             "slurs": [list(x) for x in b.get("slurs", [])], "ties": list(b.get("ties", [])),
             "slur_out": b.get("slur_out"), "slur_in": b.get("slur_in"),          # 跨小节的圆滑线（10-27，见 jianpu.parse）
             "lyrics": [list(l) for l in b.get("lyrics", [])]} for b in jianpu.parse(path)]
    return {"meta": read_meta(path), "bars": bars}


def clean(data):
    """检查网页传回来的数据，返回 (整理后的数据, 错误)。只接受合理的值，防止乱填"""
    try:
        meta = data.get("meta") or {}
        title = re.sub(r"[\r\n#:]", " ", str(meta.get("title") or "")).strip()[:40] or "未命名"
        key = meta.get("key") if meta.get("key") in KEYS else "C"
        bpb = float(meta.get("beats_per_bar") or 4)
        if bpb not in (1, 2, 3, 4, 5, 6, 8, 9, 12):   # 6、9、12：6/8、9/8、12/8
            bpb = 4.0
        tempo = max(0, min(300, int(float(meta.get("tempo") or 0))))
        bars = []
        for b in (data.get("bars") or [])[:400]:
            notes = []
            for n in (b.get("notes") or [])[:64]:
                d = str(n.get("d"))
                acc = n.get("acc") if n.get("acc") in ("", "#", "b") else ""
                octv = int(n.get("oct") or 0)
                beats = float(n.get("beats"))
                if d not in "01234567" or len(d) != 1 or not -2 <= octv <= 2 or not 0 < beats <= 16:
                    return None, f"第 {len(bars) + 1} 小节有不认识的音"
                if d == "0":
                    acc, octv = "", 0
                notes.append({"d": d, "oct": octv, "acc": acc, "beats": round(beats, 4)})
            if notes:
                end2 = int(b.get("end2") or 0)
                end2 = end2 if 0 < end2 < len(notes) else 0
                slurs = []
                for x in (b.get("slurs") or [])[:32]:
                    try:
                        a, e = int(x[0]), int(x[1])
                    except (TypeError, ValueError, IndexError):
                        continue
                    if 0 <= a < e < len(notes):
                        slurs.append([a, e])
                # 延音线：最后一个音也可以（连到下一小节的第一个音，10-27）；跨小节的圆滑线 slur_out / slur_in 是音的序号
                ties = sorted({int(i) for i in (b.get("ties") or [])[:64] if str(i).lstrip("-").isdigit() and 0 <= int(i) < len(notes)})
                cross = {}
                for k in ("slur_out", "slur_in"):
                    v = b.get(k)
                    cross[k] = int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= int(v) < len(notes) else None
                lyrics = []
                for l in (b.get("lyrics") or [])[:4]:
                    cells = [re.sub(r"[\s#]", "", str(c))[:6] for c in (l or [])][:len(notes)]
                    lyrics.append(cells + [""] * (len(notes) - len(cells)))
                while lyrics and not any(lyrics[-1]):
                    lyrics.pop()
                bars.append({"notes": notes, "rs": bool(b.get("rs")), "re": bool(b.get("re")) or end2 > 0,
                             "mute": bool(b.get("mute")), "end2": end2, "slurs": slurs, "ties": ties, "lyrics": lyrics, **cross})
        if not bars:
            return None, "谱子是空的"
        for i, b in enumerate(bars):                             # 跨小节的连线要两头都在：没有下一小节、下一小节没接上的，去掉
            nxt = bars[i + 1] if i + 1 < len(bars) else None
            if b["slur_out"] is not None and (nxt is None or nxt["slur_in"] is None):
                b["slur_out"] = None
            if b["slur_in"] is not None and (i == 0 or bars[i - 1]["slur_out"] is None):
                b["slur_in"] = None
            if nxt is None:
                b["ties"] = [t for t in b["ties"] if t + 1 < len(b["notes"])]
        return {"meta": {"title": title, "key": key, "beats_per_bar": bpb, "tempo": tempo}, "bars": bars}, None
    except (TypeError, ValueError, AttributeError):
        return None, "数据格式不对"


def label(n):
    return n["acc"] + n["d"] + ("_" * -n["oct"] if n["oct"] < 0 else "'" * n["oct"])


def data_to_score(data):
    m = data["meta"]
    head = [f"title: {m['title']}", f"key: {m['key']}", f"beats_per_bar: {m['beats_per_bar']:g}", f"tempo: {m['tempo']}", ""]
    lines = []
    for b in data["bars"]:
        toks = [f"{label(n)}:{n['beats']:g}" for n in b["notes"]]
        for a, e in b.get("slurs") or []:                        # 圆滑线：起点音后加 (，终点音后加 )
            if 0 <= a < len(toks) and 0 <= e < len(toks):
                toks[a] += "("
                toks[e] += ")"
        for i in b.get("ties") or []:                            # 延音线：音后加 ~（最后一个音的 ~ 连到下一小节）
            if 0 <= i < len(toks):
                toks[i] += "~"
        if b.get("slur_in") is not None and 0 <= b["slur_in"] < len(toks):
            toks[b["slur_in"]] += ")"                            # 上一小节跨过来的圆滑线停在这里
        if b.get("slur_out") is not None and 0 <= b["slur_out"] < len(toks):
            toks[b["slur_out"]] += "("                           # 圆滑线从这里起、跨到下一小节
        if b.get("end2"):                                        # 二房：:| 放在小节中间
            toks.insert(len(toks) - b["end2"], ":|")
        s = " ".join(toks)
        line = ("|: " if b["rs"] else "") + s + (" :|" if b["re"] and not b.get("end2") else "")
        lines.append(f"( {line} )" if b.get("mute") else line)
        for li, lyr in enumerate(b.get("lyrics") or []):
            if any(lyr):
                lines.append(f"# 词{li + 1}: " + " ".join(c or "_" for c in lyr))
    return "\n".join(head + lines) + "\n"


def _vis_parts(beats):
    """一个时值 → 能写出来的几段（不能直接写的，用延音线连起来）"""
    out, left = [], beats
    while left > 1e-6:
        for d in DURATIONS:
            if d <= left + 1e-6:
                out.append(d)
                left -= d
                break
        else:
            out.append(left)
            break
    return out


def _vis_one(n, beats):
    dotted = round(beats, 3) in (0.375, 0.75, 1.5)
    base = beats * 2 / 3 if dotted else beats
    slash = {0.5: "/1", 0.25: "/2", 0.125: "/3"}.get(round(base, 4), "")
    tok = label(n) + slash + ("." if dotted else "")
    dashes = int(round(base)) - 1 if base >= 2 - 1e-6 else 0
    return [tok] + ["-"] * dashes


def data_to_visual(data):
    """→ 每行一个小节的"看到的样子"写法（和识谱结果同一种写法）"""
    rows = []
    for b in data["bars"]:
        toks = []
        starts = {a for a, _ in (b.get("slurs") or [])} | ({b["slur_out"]} if b.get("slur_out") is not None else set())
        ends = {e for _, e in (b.get("slurs") or [])} | ({b["slur_in"]} if b.get("slur_in") is not None else set())
        for ni, n in enumerate(b["notes"]):
            parts = _vis_parts(n["beats"])
            for i, p in enumerate(parts):
                t = _vis_one(n, p)
                if i < len(parts) - 1:
                    t[0] += "~"                       # 延音线：连到下一段
                if i == 0 and ni in starts:
                    t[0] += "("                       # 圆滑线起点
                if i == len(parts) - 1 and ni in ends:
                    t[0] += ")"                       # 圆滑线终点
                if i == len(parts) - 1 and ni in (b.get("ties") or []):
                    t[0] += "~"                       # 延音线：连到下一个音
                toks += t
        if b.get("end2"):                                        # 二房：:| 放在最后 end2 个音前面
            cut = sum(len(_vis_one(n, p)) for n in b["notes"][:len(b["notes"]) - b["end2"]] for p in _vis_parts(n["beats"]))
            toks.insert(cut, ":|")
        row = ("|: " if b["rs"] else "") + " ".join(toks) + (" :|" if b["re"] and not b.get("end2") else "")
        rows.append(f"( {row} )" if b.get("mute") else row)
        for li, lyr in enumerate(b.get("lyrics") or []):
            if any(lyr):
                rows.append(f"// 词{li + 1}: " + " ".join(c or "_" for c in lyr))
    return "\n".join(rows)


def note_marks(job_dir):
    """notes.csv → {"小节号-第几个音": [{pass, exp, hz, dev, idev}]}（休止符不算，按小节里第几个有音高的音对应）"""
    p = os.path.join(job_dir, "notes.csv")
    out = {}
    if not os.path.exists(p):
        return out
    count = {}
    with open(p, encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            try:
                bar, ps = int(row["小节"]), int(row["第几遍"])
            except (KeyError, ValueError):
                continue
            k = (bar, ps)
            i = count.get(k, 0)
            count[k] = i + 1

            def num(v):
                try:
                    return float(v)
                except (TypeError, ValueError):
                    return None
            out.setdefault(f"{bar}-{i}", []).append(dict(
                pass_=ps, exp=num(row.get("应唱(Hz)")), hz=num(row.get("实唱(Hz)")),
                dev=num(row.get("偏差(半音)")), idev=num(row.get("扣掉小节整体偏移后(半音)")),
                uni=(row.get("备注") or "") == "伴奏同音", slip=row.get("调突然变了") or "", sdev=num(row.get("比旁边几小节(半音)")),
                t=num(row.get("开始时间(秒)"))))
    return out


def timeline(marks):
    """每个音在录音里从第几秒开始：[[小节号, 第几遍, 小节里第几个有音高的音, 秒], ...]，按时间排好（播放录音时用）"""
    out = []
    for k, lst in marks.items():
        bar, i = (int(x) for x in k.split("-"))
        out += [[bar, m["pass_"], i, m["t"]] for m in lst if m.get("t") is not None]
    return sorted(out, key=lambda e: e[3])


def _mute_by_notes(bars, sung):
    """没有伴奏的拍子时（10-27：钢琴很轻、被判成清唱的原唱录音，前奏几小节竖线不走）：用唱到的音推。
    每个唱到的音在谱上第几拍、录音里第几秒；不唱的小节夹在两个唱到的音中间的按拍数插值（间奏），
    在最前面的用开头 16 个音拟合的速度往前推（前奏），在最后面的用最后 16 个音往后推（尾奏）"""
    cum, acc = [], 0.0
    for b in bars:
        cum.append(acc)
        acc += sum(float(n["beats"]) for n in b["notes"])
    pts = []
    for bar, ps, i, t in sung or []:
        if ps != 1 or not 1 <= bar <= len(bars) or bars[bar - 1].get("mute") or t is None:
            continue
        off, k = 0.0, -1
        for n in bars[bar - 1]["notes"]:
            if n["d"] != "0":
                k += 1
                if k == i:
                    break
            off += float(n["beats"])
        else:
            continue
        pts.append((cum[bar - 1] + off, float(t)))
    pts.sort()
    if len(pts) < 4:
        return []

    def fit(q):                                              # t = a + s × 拍；s 是每拍几秒
        mx, my = sum(x for x, _ in q) / len(q), sum(y for _, y in q) / len(q)
        sxx = sum((x - mx) ** 2 for x, _ in q)
        sl = sum((x - mx) * (y - my) for x, y in q) / sxx if sxx else 0.0
        return my - sl * mx, sl
    head, tail = fit(pts[:16]), fit(pts[-16:])
    out = []
    for i, b in enumerate(bars):
        if not b.get("mute"):
            continue
        x = cum[i]
        before, after = [q for q in pts if q[0] <= x], [q for q in pts if q[0] >= x]
        if before and after:
            (x0, t0), (x1, t1) = before[-1], after[0]
            t = t0 + (t1 - t0) * (x - x0) / (x1 - x0) if x1 > x0 else t0
        else:
            a, sl = head if after else tail
            if not 0.15 <= sl <= 3:                          # 速度离谱（拍子对不上）：不推
                continue
            t = a + sl * x
        if t >= 0:
            out.append([i + 1, 1, -1, round(t, 3)])
    return out


def mute_timeline(job_dir, data, sung=None):
    """不唱的小节（前奏、间奏、尾奏）在录音里从第几秒开始：有伴奏时按 beats.json 里伴奏的拍子算；
    没有（判成清唱的）按唱到的音推（_mute_by_notes，sung = timeline(marks)）。
    返回 [[小节号, 1, -1, 秒], ...]（第三项 -1 表示整个小节，不是某个音）"""
    p = os.path.join(job_dir, "beats.json")
    bars = data.get("bars") or []
    if not any(b.get("mute") for b in bars):
        return []
    if not os.path.exists(p):
        return _mute_by_notes(bars, sung)
    try:
        info = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return []
    beats, start, step = info.get("beats") or [], info.get("start_beat", 0), info.get("step") or 0.7
    sung = [i for i, b in enumerate(bars) if not b.get("mute")]
    if len(beats) < 2 or not sung:
        return []
    first, last = sung[0], sung[-1]
    cum, acc = [], 0.0
    for b in bars:
        cum.append(acc)
        acc += sum(float(n["beats"]) for n in b["notes"])
    last_end = cum[last] + sum(float(n["beats"]) for n in bars[last]["notes"])
    total = float(info.get("total_beats") or (last_end - cum[first]))

    def when(pos):                                       # 伴奏的第几拍 → 秒（拍子范围外按平均拍长外推）
        if pos < 0:
            return beats[0] + pos * step
        if pos >= len(beats) - 1:
            return beats[-1] + (pos - (len(beats) - 1)) * step
        i = int(pos)
        return beats[i] + (pos - i) * (beats[i + 1] - beats[i])
    # 唱的中间夹着的不唱小节（间奏）：分析按伴奏的拍子时照样占拍子（analyze_singing.parse_score 的 keep_mute，10-27），
    # 没有反复、只唱一遍的谱子，谱上第几拍就是伴奏上第几拍；有反复的谱上拍数和唱的对不上，照旧按尾奏推
    plain = not any(b.get("rs") or b.get("re") or b.get("end2") for b in bars) and len(info.get("pass_starts") or [0]) <= 1
    out = []
    for i, b in enumerate(bars):
        if not b.get("mute"):
            continue
        inner = plain and first < i < last
        pos = start + (cum[i] - cum[first]) if i < first or inner else start + total + (cum[i] - last_end)
        t = when(pos)
        if t >= 0:
            out.append([i + 1, 1, -1, round(t, 3)])
    return out


def sung_one(job_dir):
    """报告里"所唱的 1（全曲平均）"是多少 Hz（示范默认按这个高度弹，跟着唱刚好在自己的音域）"""
    p = os.path.join(job_dir, "report.md")
    if not os.path.exists(p):
        return None
    m = re.search(r'"1"（全曲平均）：\*\*([\d.]+) Hz', open(p, encoding="utf-8").read())
    return float(m.group(1)) if m else None



def err_text(err):
    """clean() 的出错说明 → 当前语言（"第 3 小节有不认识的音"这类带数字的按句式翻，见 i18n_en.PATTERNS）"""
    import i18n
    return i18n.tr(err)
