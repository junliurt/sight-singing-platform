# -*- coding: utf-8 -*-
"""
谱子文件（.score.txt）→ 简谱样子的 HTML：高音点、低音点画在数字上下，八分音符一条下划线、十六分两条，
附点、延长线（–）照写；每个小节标编号（和总体评价里说的"第几小节"对应）。
网页用 render()。（以前 PDF 用的 render_text() 10-30 删了：PDF 改成服务器打印网页，谱子就是网页上 jianpu.js 画的。）
"""
from i18n import T
import html
import re

TOKEN = re.compile(r"^([#b]?)([0-7])([_']*):([\d.]+)([()~]*)$")


def parse(path):
    """→ [dict(no=小节号, notes=[(升降, 唱名, 八度, 拍数)], rs=反复开始, re=反复结束), ...]，不展开反复。
    跨小节的连线（10-27）：ties 里可以有最后一个音（连到下一小节的第一个音）；slur_out = 圆滑线从这一小节第几个音起、跨到下一小节，
    slur_in = 上一小节跨过来的圆滑线停在这一小节第几个音（没有就是 None）"""
    bars, carry = [], False                                  # carry：上一小节有没停的圆滑线跨过来
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            m = re.match(r"^#\s*词\s*(\d)\s*[:：]\s*(.*)$", raw.strip())
            if m and bars:                                   # "# 词1: 让 我 回 …"：上一小节的歌词（每个音一个字，- 拖腔，_ 没有字）
                cells = [c if c != "_" else "" for c in m.group(2).split()]
                lyr = bars[-1].setdefault("lyrics", [])
                while len(lyr) < int(m.group(1)):
                    lyr.append([])
                lyr[int(m.group(1)) - 1] = cells[:len(bars[-1]["notes"])] + [""] * max(0, len(bars[-1]["notes"]) - len(cells))
                continue
            line = re.split(r"(?:^|\s)#(?=\s|$)", raw)[0].strip()
            if not line or re.match(r"^[a-z_]+\s*:", line):
                continue
            toks = line.split()
            mute = len(toks) >= 2 and toks[0] == "(" and toks[-1] == ")"   # ( … )：不唱的小节（前奏、间奏、尾奏）
            if mute:
                toks = toks[1:-1]
            rs, re_ = bool(toks) and toks[0] == "|:", bool(toks) and toks[-1] == ":|"
            notes, end2, slurs, open_at, ties, slur_in = [], 0, [], None, [], None
            for t in toks:
                m = TOKEN.match(t)
                if m:
                    acc, d, marks, beats, sl = m.groups()
                    idx = len(notes)
                    if ")" in sl:                                # 先收尾再起头：一个音可以既是一段圆滑线的终点、又是下一段的起点
                        if open_at is not None and idx > open_at:
                            slurs.append((open_at, idx))
                            open_at = None
                        elif open_at is None and carry and slur_in is None:
                            slur_in = idx                        # 上一小节跨过来的圆滑线停在这里
                            carry = False
                    if "(" in sl:
                        open_at = idx
                    if "~" in sl:
                        ties.append(idx)                     # 这个音和下一个音是延音线连着的（最后一个音：连到下一小节）
                    notes.append((acc, d, marks.count("'") - marks.count("_"), float(beats)))
                elif t == ":|" and notes:                       # 小节中间的 :| ：后面的音只在最后一遍唱（二房）
                    re_, end2 = True, -len(notes)
            if notes:
                end2 = len(notes) + end2 if end2 < 0 else 0
                carry = open_at is not None                      # 没停的圆滑线：跨到下一小节
                bars.append(dict(no=len(bars) + 1, notes=notes, rs=rs, re=re_, mute=mute, end2=end2, slurs=slurs,
                                 ties=[i for i in ties if i < len(notes)], slur_out=open_at, slur_in=slur_in))
    for i, b in enumerate(bars):                             # 只有起头、下一小节没收尾的圆滑线不要（和以前一样当没写）；最后一小节没有"下一小节"
        nxt = bars[i + 1] if i + 1 < len(bars) else None
        if b["slur_out"] is not None and (nxt is None or nxt["slur_in"] is None):
            b["slur_out"] = None
        if nxt is None:
            b["ties"] = [t for t in b["ties"] if t + 1 < len(b["notes"])]
    return bars


def groups(notes):
    """按拍分组：一拍里的几个短音放一组（下划线连起来）；一拍或更长的音单独一组"""
    out, cur, t = [], [], 0.0
    for n in notes:
        beats = n[3]
        if beats >= 1:
            if cur:
                out.append(cur)
                cur = []
            out.append([n])
        else:
            cur.append(n)
        t += beats
        if cur and abs(t - round(t)) < 1e-6:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def note_html(acc, d, octv, beats):
    dotted = round(beats, 3) in (0.375, 0.75, 1.5)                  # 附点音符
    base = beats * 2 / 3 if dotted else beats
    lines = 2 if base < 0.5 - 1e-6 else (1 if base < 1 - 1e-6 else 0)
    hi = "".join("<i></i>" for _ in range(max(0, octv)))
    lo = "".join("<i></i>" for _ in range(max(0, -octv)))
    a = {"#": "♯", "b": "♭"}.get(acc, "")
    cls = f"nt u{lines}" if lines else "nt"
    s = (f'<span class="{cls}">{"<b class=hi>" + hi + "</b>" if hi else ""}{html.escape(a)}{d}'
         f'{"<b class=lo>" + lo + "</b>" if lo else ""}</span>')
    if dotted:
        s += '<span class="dt">·</span>'
    if base >= 2 - 1e-6:
        s += '<span class="ln">–</span>' * (int(round(base)) - 1)
    return s


def render(path):
    bars = parse(path)
    if not bars:
        return ""
    out = []
    for b in bars:
        body = " ".join("".join(note_html(*n) for n in g) for g in groups(b["notes"]))
        left = '<span class="rp">‖:</span>' if b["rs"] else ""
        right = '<span class="rp">:‖</span>' if b["re"] and not b.get("end2") else ""
        if b.get("end2"):                                        # 二房：:‖ 画在小节中间
            k = len(b["notes"]) - b["end2"]
            body = (" ".join("".join(note_html(*n) for n in g) for g in groups(b["notes"][:k]))
                    + f' <span class="rp">:‖</span> <small class="mt">{T("最后一遍")}</small> '
                    + " ".join("".join(note_html(*n) for n in g) for g in groups(b["notes"][k:])))
        cls = ' class="bar mute"' if b.get("mute") else ' class="bar"'
        tag = f'<small class="mt">{T("不唱")}</small>' if b.get("mute") else ""
        out.append(f'<span{cls}><sup>{b["no"]}</sup>{tag}{left}{body}{right}</span>')
    return f'<div class="jp">{"".join(out)}</div>'

