# -*- coding: utf-8 -*-
"""
看图识谱 · 图像测量：在一行简谱里，用图像处理找出
  数字的位置、每个数字下面几条横线、上下几个点、附点、增时线（–）、小节线、反复记号。
数字"是几"不在这里认（交给大模型），这里只管大模型看不准的细小记号。

思路：把和背景色明显不同的像素连成块，按块的形状分类——
  数字：高度≈字高、瘦长、同一行高度一致（粘在一起的几个数字按宽度切开）
  小节线：细长竖条，比数字高；横线（下划线）：很扁的横条，在数字下方；
  增时线：很扁的横条，在数字中部高度；点：小而圆的实心块（数字上方=高音，下方=低音，中部=附点，紧挨小节线=反复记号）
"""
import numpy as np
from scipy import ndimage as ndi

OCTAVE_DOT_MIN = 0.15   # 高低音点的边长至少是数字高度的几分之几（见 measure_row 里的 big_dot）


def ink_mask(rgb, thr=80):
    """和背景色明显不同的像素（背景色 = 出现最多的颜色，所以黄底、红字也能处理）。
    thr：色差门槛。找数字、点用 80；找又细又淡的下划线用 40"""
    a = rgb.astype(int)
    q = (a // 16).reshape(-1, 3)
    vals, cnt = np.unique(q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2], return_counts=True)
    v = vals[cnt.argmax()]
    bg = np.array([v // 256, (v // 16) % 16, v % 16]) * 16 + 8
    return np.abs(a - bg).max(2) > thr


def split_glued(c, lab, mh, tw):
    """粘在一起的几个数字（如"5654"）切开：先按宽度算出是几个数字，再在每个预计的切口附近、
    墨迹最少的那一列下刀（两个数字相接的地方墨迹最少）。返回 [(x0, x1), ...]"""
    box = lab[c["y0"]:c["y1"], c["x0"]:c["x1"]] == c["id"]
    prof = box.sum(0)
    k = max(2, int(round(c["w"] / tw)))
    seg = c["w"] / k
    edges = [0]
    for j in range(1, k):
        a, b = int(j * seg - 0.3 * seg), int(j * seg + 0.3 * seg) + 1
        a, b = max(a, edges[-1] + 1), min(b, len(prof) - 1)
        edges.append(a + int(np.argmin(prof[a:b])) if b > a else int(j * seg))
    edges.append(len(prof))
    return [(c["x0"] + edges[j], c["x0"] + edges[j + 1]) for j in range(k)]


def arc_hmax(w, ch):
    """弧线最高多高：一般不到 0.6 个字高；长弧线拱得高一些（《感谢诗》盖住 4 个音的圆滑线宽 107、高 12 像素，
    跨小节的延音线右端还碰着延长记号），按宽度的 15% 放宽，最多 0.9 个字高（11-02）"""
    return min(0.9 * ch, max(0.6 * ch, 0.15 * w))


def paren_side(c, lab, ch):
    """细高的块是不是圆括号：看每一行墨迹的横向中心——"(" 中间往左凸（上下两头偏右），")" 中间往右凸；
    小节线、数字 1 是直的（11-02《感谢诗》：前奏、间奏、尾奏的括号以前只能靠模型看整页，常漏）。返回 "(" / ")" / None"""
    box = lab[c["y0"]:c["y1"], c["x0"]:c["x1"]] == c["id"]
    xs = [float(np.nonzero(r)[0].mean()) for r in box if r.any()]
    n = len(xs)
    if n < 6:
        return None
    k = max(1, n // 5)
    top, bot = float(np.mean(xs[:k])), float(np.mean(xs[-k:]))
    mid = float(np.mean(xs[n // 2 - k // 2:n // 2 + k // 2 + 1]))
    thr = max(1.0, 0.07 * ch)
    if mid + thr <= min(top, bot):
        return "("
    if mid - thr >= max(top, bot):
        return ")"
    return None


def paren_bars(bars):
    """测量到的括号 → 每个小节是不是整个在括号里（前奏、间奏、尾奏，不唱）。
    括号可以跨行：这一行只有 "(" 就括到行尾，只有 ")" 就从行首括起。只括住一两个音的小括号不算"""
    flat = [b for b in bars for _ in b["notes"]]
    total, pos, ev = len(flat), 0, []
    for b in bars:
        for k, side in b.get("parens", []):
            ev.append((pos + k, side))
        pos += len(b["notes"])
    spans, open_at = [], None
    for p, side in ev:
        if side == "(":
            if open_at is None:
                open_at = p
        elif open_at is not None:
            spans.append((open_at, p))
            open_at = None
        elif not spans:                           # 这一行先出现 ")"：括号是上一行开始的
            spans.append((0, p))
    if open_at is not None:
        spans.append((open_at, total))
    spans = [(a, e) for a, e in spans if e - a >= 3]
    out, pos = [], 0
    for b in bars:
        n = len(b["notes"])
        out.append(n > 0 and any(a <= pos and pos + n <= e for a, e in spans))
        pos += n
    return out


def components(m):
    lab, n = ndi.label(m)
    out = []
    for i, s in enumerate(ndi.find_objects(lab)):
        y0, y1, x0, x1 = s[0].start, s[0].stop, s[1].start, s[1].stop
        out.append(dict(id=i + 1, y0=y0, y1=y1, x0=x0, x1=x1, h=y1 - y0, w=x1 - x0,
                        cy=(y0 + y1) / 2, cx=(x0 + x1) / 2, fill=float((lab[s] == i + 1).mean())))
    return out, lab


def count_runs(flags, max_len=None):
    """连续为 True 的段数；给了 max_len 时，比它厚的段不算（横线是薄的）"""
    runs, y = 0, 0
    while y < len(flags):
        if flags[y]:
            a = y
            while y < len(flags) and flags[y]:
                y += 1
            if max_len is None or y - a <= max_len:
                runs += 1
        y += 1
    return runs


def strip_dot(m, cx, y_from, next_top, ch):
    """
    数字正下方（下划线之后）有没有一个圆点：逐行量中间那段墨迹的宽度，点是"先变宽再变窄"的一小团。
    点必须在下一行字开始之前出现（这样歌词笔画不会被当成点），之后可以和歌词粘在一起。
    """
    H, W = m.shape
    win = int(0.4 * ch)  # 点不一定在数字正中间（如"7"的点偏左），窗口要宽一些
    if cx - win < 0 or cx + win >= W:
        return False
    widths = []
    for y in range(y_from, min(H, y_from + int(0.8 * ch))):
        row = m[y, cx - win:cx + win + 1]
        xs = np.nonzero(row)[0]
        near = xs[np.abs(xs - win) <= 0.2 * ch] if len(xs) else xs
        if not len(near):
            widths.append(0)
            continue
        a = b = int(near[0])  # 包含中心附近墨迹的那一段连续墨迹
        while a - 1 >= 0 and row[a - 1]:
            a -= 1
        while b + 1 < len(row) and row[b + 1]:
            b += 1
        widths.append(b - a + 1 if a > 0 and b < len(row) - 1 else 99)  # 碰到窗口边 = 和别的笔画横着连在一起，不是点
    start = next((i for i, w in enumerate(widths) if w), None)
    # 必须紧跟在下划线（或数字）之后，并且在下一行字开始之前就已经出现
    if start is None or start > 0.3 * ch or y_from + start > next_top - 0.1 * ch:
        return False
    peak, end = 0, start
    for i in range(start, len(widths)):
        w = widths[i]
        if w == 0 or w > 0.45 * ch or (peak and w < 0.45 * peak and i - start >= 3):
            break  # 点结束：空白、碰到横着的笔画、或者收窄成"脖子"
        peak, end = max(peak, w), i + 1
    h = end - start
    return 0.15 * ch <= h <= 0.4 * ch and 0.15 * ch <= peak <= 0.4 * ch and 0.6 <= peak / h <= 1.6


def measure_row(m, top, bottom, prev_bottom, next_top, ch, stats=None, faint=None):
    """
    m: 整张图的墨迹（True/False）；top/bottom: 这一行字的上下边界；prev_bottom/next_top: 上一行的下边界、下一行的上边界；ch: 字高。
    faint: 用低门槛得到的墨迹（找又细又淡的下划线用），不给就用 m。
    返回小节列表，每个小节 dict(notes=[dict(x, low, high, under, aug, dash)], start=是否反复开始, end=是否反复结束)
    """
    H = m.shape[0]
    y0 = int(max(0, prev_bottom, top - 1.0 * ch))
    y1 = int(min(H, bottom + 1.3 * ch))  # 下划线、低音点可能紧贴下一行的歌词，所以这里不按下一行截断
    cs, lab = components(m[y0:y1])
    for c in cs:
        for k in ("y0", "y1", "cy"):
            c[k] += y0

    # ---- 数字
    cand = [c for c in cs if 0.6 * ch <= c["h"] <= 1.35 * ch and top - 0.2 * ch <= c["cy"] <= bottom + 0.2 * ch]
    if not cand:
        return []
    mh = float(np.median([c["h"] for c in cand]))
    # 高低音点至少要有数字高度的 15%（按面积开方算边长）（12-24）：《76 马槽圣婴》一个 6 左上方有个 3×3 像素的扫描脏点（约 10%），
    # 被当成高音点，盖过了模型读对的普通 6；真的高低音点 17% 以上。36 份谱子约 5000 个音试过：去掉的 20 个点全是假的
    # （脏点、圆滑线断开的线头、照片噪点），没有误删真的；门槛提到 19% 就开始误删。反复记号的点更小，不用这个门槛
    big_dot = lambda c: (c["w"] * c["h"]) ** 0.5 >= OCTAVE_DOT_MIN * mh
    digits = [c for c in cand if abs(c["h"] - mh) <= 0.12 * mh]
    wide_frac = float(np.mean([c["w"] > 1.0 * ch for c in digits])) if digits else 0.0   # 比字高还宽的"数字"块：几个数字被下划线连成一块（细淡扫描）
    narrow = [c["w"] for c in digits if c["w"] <= 0.85 * c["h"]]
    if not narrow:
        return []
    tw = max(float(np.median([w for w in narrow if w >= 0.4 * mh] or narrow)), 0.5 * mh)  # 一个数字的宽度（不算 1）
    split = []
    for c in digits:
        # 粘连：比"一个数字的宽度"宽很多，并且比数字的高度还宽（单个数字不会比自己的高度宽；
        # 只看宽度会出错：一行里都是窄的"1"时，会把正常宽度的"4"当成两个数字）
        glued = c["w"] > 1.5 * tw and c["w"] > 0.95 * mh
        if not glued and c["w"] > 0.85 * c["h"]:
            continue  # 接近正方形的是汉字，不是数字
        lc = dict(c, y0=c["y0"] - y0, y1=c["y1"] - y0)  # 换成 lab 里的坐标
        for xa, xb in (split_glued(lc, lab, mh, tw) if glued else [(c["x0"], c["x1"])]):
            d = dict(c, glued=glued)
            d["x0"], d["x1"] = xa, xb
            d["cx"] = (xa + xb) / 2
            split.append(d)
    digits = sorted(split, key=lambda c: c["cx"])
    # 升号、降号（#5、b7）和数字差不多高，会被当成一个数字（11-02《感谢诗》第 19 小节量出 7 个音、模型认出 6 个，
    # 合并不上，圆滑线、歌词位置都用不了）：紧贴着下一个数字（空隙不到 0.25 个字高，实测 1–2 像素）、又比它高一截
    # （像上标，中心高出 0.12 个字高以上，实测 4 像素）的单独一块不算数字。低分辨率截图上十六分音符"6712"之间也只隔 7 像素，
    # 所以两个条件都要；两边都得是单独的块（下划线连成一块的数字切开后，左边界跟着下划线伸出去，量出的空隙不准）
    digits = [d for k, d in enumerate(digits)
              if not (k + 1 < len(digits) and not d["glued"] and not digits[k + 1]["glued"]
                      and digits[k + 1]["x0"] - d["x1"] < 0.25 * ch and digits[k + 1]["cy"] - d["cy"] > 0.12 * ch)]
    ids = {c["id"] for c in digits}

    # ---- 其他记号
    bars, dots, dashes, arcs, parens = [], [], [], [], []
    for c in cs:
        if c["id"] in ids:
            continue
        near = min(digits, key=lambda d: abs(d["cx"] - c["cx"]))  # 横向最近的数字（副歌等处数字高低可能不一样）
        dt, db = near["y0"], near["y1"]
        dh = db - dt
        # 圆括号：比数字高一点（小节线高得多）、细、墨迹稀（是弯的），上下盖住数字
        if (1.1 * mh <= c["h"] <= 1.9 * mh and c["w"] <= 0.45 * ch and c["fill"] <= 0.6
                and c["y0"] <= dt + 0.3 * dh and c["y1"] >= db - 0.3 * dh):
            side = paren_side(dict(c, y0=c["y0"] - y0, y1=c["y1"] - y0), lab, ch)
            if side:
                parens.append((c["cx"], side))
                continue
        # 弧线（延音线 / 圆滑线）：数字上方、至少一个字宽、扁、墨迹稀疏（细线），不是直线（有一点高度）
        if (c["w"] >= 1.0 * ch and 0.1 * ch <= c["h"] <= arc_hmax(c["w"], ch) and c["fill"] <= 0.35
                and c["y1"] <= dt + 0.15 * dh and c["y0"] >= dt - 1.3 * ch):
            arcs.append(c)
            continue
        if c["w"] <= 0.3 * ch and c["h"] >= 1.1 * mh and c["y0"] <= dt + 0.3 * dh and c["y1"] >= db - 0.3 * dh:
            bars.append(c)
        elif c["h"] <= 0.22 * ch and c["w"] >= 0.3 * ch and dt + 0.2 * dh <= c["cy"] <= db - 0.2 * dh:
            dashes.append(c)
        elif 0.06 * ch <= c["h"] <= 0.35 * ch and c["w"] <= 0.35 * ch and 0.75 <= c["w"] / max(c["h"], 1) <= 1.35 \
                and c["fill"] >= 0.6:  # 实心的小方块；歌词笔画里的点细长、不实
            dots.append(c)
    # 弧线另找一遍：它们在数字上方，常和上一行文字（和弦名）同高，上面按 prev_bottom 截掉的窗口看不到
    ya0, ya1 = int(max(0, top - 1.4 * ch)), int(min(H, top + 0.3 * ch))
    dt_med = float(np.median([d["y0"] for d in digits]))
    for c in components(m[ya0:ya1])[0]:
        c["y0"], c["y1"], c["cy"] = c["y0"] + ya0, c["y1"] + ya0, c["cy"] + ya0
        if (c["w"] >= 1.0 * ch and 0.1 * ch <= c["h"] <= arc_hmax(c["w"], ch) and c["fill"] <= 0.35
                and c["y1"] <= dt_med + 0.15 * mh and c["y0"] >= dt_med - 1.3 * ch
                and not any(abs(c["cx"] - a["cx"]) < 2 and abs(c["w"] - a["w"]) < 2 for a in arcs)):
            arcs.append(c)
    # 弧线两头断开的一小截（低分辨率截图上 2×2 像素）不是高音点（11-02《感谢诗》"1⌒2" 的弧线末端落在 2 上方，量成了 2'）
    dots = [c for c in dots if not any(min(abs(c["cx"] - a["x0"]), abs(c["cx"] - a["x1"])) <= 0.3 * ch
                                       and a["y0"] - 0.1 * ch <= c["cy"] <= a["y1"] + 0.2 * ch for a in arcs)]
    groups = []  # 小节线（双线、粗细线合成一组）
    for b in sorted(bars, key=lambda c: c["cx"]):
        if groups and b["x0"] - groups[-1][1] < 0.6 * ch:
            groups[-1][1] = b["x1"]
        else:
            groups.append([b["x0"], b["x1"]])
    if stats is not None:
        # 不在整张图最左、最右边缘的竖线才算小节线（边框线不算；歌词行只有边框线）
        cols = np.nonzero(m.any(0))[0]
        x_lo, x_hi = (cols[0], cols[-1]) if len(cols) else (0, m.shape[1])
        margin = 0.03 * (x_hi - x_lo)
        inner = [g for g in groups if g[0] > x_lo + margin and g[1] < x_hi - margin]
        stats.update(digits=len(digits), barlines=len(groups), inner_barlines=len(inner), wide_frac=round(wide_frac, 2))

    def near_group(c):
        for g in groups:
            if g[0] - 0.6 * ch < c["cx"] < g[1] + 0.6 * ch:
                return g
        return None

    # 下划线用低门槛的墨迹找（有的谱子下划线又细又淡）；只认"扁"的小块，歌词、数字这些大块不算
    if faint is not None:
        cs_f, lab_f = components(faint[y0:y1])
    else:
        cs_f, lab_f = cs, lab
    # 下划线所在的块：扁（两三条横线有时在一端碰在一起，合起来也不到半个字高），并且至少小半个字宽（圆点没有这么宽）
    def line_like(c):
        return c["h"] <= 0.45 * ch and c["w"] >= 0.45 * ch
    thin_ids = np.array([c["id"] for c in cs_f if line_like(c)])
    thin_ids_m = np.array([c["id"] for c in cs if line_like(c)])
    tol = 0.12 * ch
    items = []
    for d in digits:
        dt, db = d["y0"], d["y1"]
        # 下划线：数字正下方取一窄条，看有几段"整条都是细横线"
        hw = max(2, int(0.18 * ch))
        xa, xb = int(d["cx"] - hw), int(d["cx"] + hw)
        sub = lab[int(db) - y0:int(min(H, db + 0.8 * ch)) - y0, xa:xb]
        line_rows = np.isin(sub, thin_ids_m).mean(1) >= 0.85 if sub.size else np.zeros(0, bool)
        under = count_runs(line_rows, 0.3 * ch)
        # 又细又淡的下划线：用低门槛再找一次，但只看紧贴数字下方的地方（格子边框之类离得远，不算）
        sub_f = lab_f[int(db) - y0:int(min(H, db + 0.45 * ch)) - y0, xa:xb]
        rows_f = np.isin(sub_f, thin_ids).mean(1) >= 0.85 if sub_f.size else np.zeros(0, bool)
        if count_runs(rows_f, 0.3 * ch) > under:
            under = count_runs(rows_f, 0.3 * ch)
            line_rows = np.zeros(max(len(line_rows), len(rows_f)), bool)
            line_rows[:len(rows_f)] = rows_f
        below = [c for c in dots if db < c["cy"] < min(db + 1.1 * ch, next_top + 0.3 * ch)
                 and abs(c["cx"] - d["cx"]) <= 0.3 * ch and big_dot(c)]
        if not below:  # 点可能和下一行的歌词粘在一起，不是独立的小块：逐行看宽度再找一次
            last = int(np.nonzero(line_rows)[0].max()) + 1 if line_rows.any() else 0
            if strip_dot(m, int(d["cx"]), int(db) + last, next_top, ch):
                below = [None]
        above = [c for c in dots if dt - 0.6 * ch < c["cy"] < dt and d["x0"] - tol <= c["cx"] <= d["x1"] + tol and big_dot(c)]
        items.append((d["cx"], "note", dict(x=d["cx"], low=len(below), high=len(above), under=under, aug=0, dash=0)))
    for c in dots:
        near = min(digits, key=lambda d: abs(d["cx"] - c["cx"]))
        if near["y0"] + 0.2 * (near["y1"] - near["y0"]) < c["cy"] < near["y1"]:
            g = near_group(c)
            if g is None:
                items.append((c["cx"], "aug", None))
            else:
                items.append((c["cx"], "start" if c["cx"] > g[1] else "end", None))
    items += [(c["cx"], "dash", None) for c in dashes]
    items += [(x, "paren", side) for x, side in parens]
    items += [((g[0] + g[1]) / 2, "bar", None) for g in groups]
    items.sort(key=lambda t: t[0])
    # 合唱谱每组谱最左边有一条起始竖线（有时和方括号连成一块），线左边是声部标记
    # （"S."、"S.A." 等，字母像数字、点像附点），不算音符
    W = m.shape[1]
    left_lines = [(g[0] + g[1]) / 2 for g in groups if (g[0] + g[1]) / 2 < 0.15 * W]
    left_lines += [c["cx"] for c in cs if c["h"] >= 2.0 * ch and c["cx"] < 0.15 * W]
    if left_lines:
        x_start = max(left_lines)
        before = [it for it in items if it[0] < x_start]
        if sum(1 for it in before if it[1] == "note") <= 3:
            items = [it for it in items if it[0] >= x_start]

    out, cur = [], dict(notes=[], start=False, end=False, parens=[])
    for x, kind, val in items:
        if kind == "paren":                       # 括号在这个小节第几个音之前（")" 写在最后一个音后面就是音数）
            cur["parens"].append((len(cur["notes"]), val))
        elif kind == "bar":
            if cur["notes"]:
                out.append(cur)
                cur = dict(notes=[], start=False, end=False, parens=[])
            elif out and cur["end"]:
                out[-1]["end"] = True
                cur["end"] = False
        elif kind == "note":
            cur["notes"].append(val)
        elif kind == "aug" and cur["notes"]:
            cur["notes"][-1]["aug"] += 1
        elif kind == "dash" and cur["notes"]:
            cur["notes"][-1]["dash"] += 1
        elif kind == "start":
            cur["start"] = True
        elif kind == "end":
            if cur["notes"]:
                cur["end"] = True
            elif out:
                out[-1]["end"] = True
    if cur["notes"]:
        out.append(cur)
    # 弧线盖住了哪几个音：按 x 范围找第一个和最后一个音（同一小节内才算；跨小节的弧线先不管）
    for b in out:
        b["arcs"] = []
        xs = [n["x"] for n in b["notes"]]
        for c in arcs:
            under = [i for i, x in enumerate(xs) if c["x0"] - 0.35 * ch <= x <= c["x1"] + 0.35 * ch]
            if len(under) >= 2:
                b["arcs"].append((under[0], under[-1]))
    # 跨小节线的弧线：正好盖住这一小节最后一个音和下一小节第一个音（延音线，11-02）
    inside = lambda x, c: c["x0"] - 0.35 * ch <= x <= c["x1"] + 0.35 * ch
    for k in range(len(out) - 1):
        na, nb = out[k]["notes"], out[k + 1]["notes"]
        out[k]["tie_next"] = any(inside(na[-1]["x"], c) and inside(nb[0]["x"], c)
                                 and not (len(na) > 1 and inside(na[-2]["x"], c))
                                 and not (len(nb) > 1 and inside(nb[1]["x"], c)) for c in arcs)
    return out


def measure_row_thin(m, faint, top, bottom, prev_bottom, next_top, ch):
    """细、淡的扫描谱专用的测量（10-23）。这种谱上两条下划线把相邻的数字连成一块、小节线和数字"1"一样高，
    按连通块分类的 measure_row 会把几个数字当一个、把小节线当数字。这里换一个思路：
      1) 只在数字那一条横带（top–bottom）里找连通块，下划线被切在带子外面，数字就分开了；
         又窄又高的块（宽不到 0.15 字高）是小节线，不是"1"（印刷的"1"有个小钩，宽至少 0.2 字高）；
      2) 每个数字的下划线：在它正下方取一窄条，逐行看墨迹覆盖，连续几段就是几条线（不要求线是一整块）；
      3) 点、增时线、反复记号的点用形状判断，和原来一样。
    返回和 measure_row 一样的结构。"""
    H, W = m.shape
    t, b = int(top), int(bottom)
    cs, lab = components(m[t:b])
    for c in cs:
        for k in ("y0", "y1", "cy"):
            c[k] += t
    band_h = b - t
    tall = [c for c in cs if c["h"] >= 0.55 * ch]
    # 数字：不太窄、不太宽；又窄又实的直条（粗的终止线、双线）不是数字——"1"有钩，框里的墨迹不到六成
    digits = [c for c in tall if c["w"] > max(3, 0.15 * ch) and c["w"] <= 0.9 * ch and not (c["w"] <= 0.3 * ch and c["fill"] >= 0.8)]
    if len(digits) < 2:
        return []
    mh = float(np.median([c["h"] for c in digits]))
    dt_med, db_med = float(np.median([c["y0"] for c in digits])), float(np.median([c["y1"] for c in digits]))
    # 小节线：按列投影找——在数字的高度范围里几乎每一行都有墨的窄列（1–4 像素宽），而且不在任何数字的框里
    # （"1"的竖笔也满足前一条，但它在数字框里）。不要求线是一整块，断成几截也算
    band = faint[int(dt_med):int(db_med), :]
    cov = band.mean(0) if band.size else np.zeros(W)
    in_digit = np.zeros(W, bool)
    for c in digits:
        in_digit[max(0, c["x0"] - 2):min(W, c["x1"] + 2)] = True
    # 两档：覆盖六成以上的算；三成以上、离数字框又有小半个字远的也算（断成几截的淡线；数字之间的带子里除了小节线没有别的竖的东西）
    far = np.ones(W, bool)
    for c in digits:
        far[max(0, int(c["x0"] - 0.35 * ch)):min(W, int(c["x1"] + 0.35 * ch))] = False
    cols = np.where(((cov >= 0.6) & ~in_digit) | ((cov >= 0.3) & far))[0]
    bars_c = []
    for x in cols:
        if bars_c and x - bars_c[-1]["x1"] <= 1:
            bars_c[-1]["x1"] = x + 1
        else:
            bars_c.append(dict(x0=int(x), x1=int(x) + 1))
    bars_c = [dict(c, cx=(c["x0"] + c["x1"]) / 2, w=c["x1"] - c["x0"]) for c in bars_c if c["x1"] - c["x0"] <= max(4, 0.15 * ch)]
    # 增时线：数字中部高度、扁而宽；点：小方块（附点在数字中部偏下、反复记号的点挨着小节线）。高度都按数字的上下沿算，不按文字行的
    mid0, mid1 = dt_med + 0.3 * mh, dt_med + 0.85 * mh
    dashes = [c for c in cs if c["h"] <= 0.22 * ch and c["w"] >= 0.3 * ch and mid0 <= c["cy"] <= mid1]
    small = [c for c in cs if 0.06 * ch <= c["h"] <= 0.35 * ch and c["w"] <= 0.35 * ch and 0.6 <= c["w"] / max(c["h"], 1) <= 1.6
             and c["fill"] >= 0.5 and mid0 - 0.1 * ch <= c["cy"] <= mid1 + 0.1 * ch]
    groups = []
    for c in sorted(bars_c, key=lambda c: c["cx"]):
        if groups and c["x0"] - groups[-1][1] < 0.6 * ch:
            groups[-1][1] = c["x1"]
        else:
            groups.append([c["x0"], c["x1"]])
    def near_group(c):
        for g in groups:
            if g[0] - 0.6 * ch < c["cx"] < g[1] + 0.6 * ch:
                return g
        return None
    # 高音点：数字上沿往上 0.7 字高那一条里的小块（文字行的 top 可能已经把点包进来了，所以按数字上沿算）
    ya0, ya1 = max(0, int(dt_med - 0.7 * ch)), int(dt_med - 0.05 * ch)
    above_zone = components(m[ya0:ya1])[0] if ya1 > ya0 else []
    for c in above_zone:
        for k in ("y0", "y1", "cy"):
            c[k] += ya0
    hi_dots = [c for c in above_zone if 0.06 * ch <= c["h"] <= 0.35 * ch and c["w"] <= 0.35 * ch and 0.6 <= c["w"] / max(c["h"], 1) <= 1.6]
    items = []
    for d in digits:
        hw = max(2, int(0.18 * ch))
        xa, xb = max(0, int(d["cx"] - hw)), min(W, int(d["cx"] + hw))
        # 下划线只可能紧贴数字下面；再往下就是歌词了（排得紧的谱，歌词离数字不到一个字高），不能数进去
        # 从数字下沿往下空 2 个像素开始（数字自己的底边会被当成一条线），到 0.65 字高为止（第二条下划线在 0.5 字高上下）
        yb0, yb1 = int(d["y1"]) + 2, int(min(H, d["y1"] + 0.65 * ch, next_top - 0.15 * ch if next_top > d["y1"] + 0.2 * ch else H))
        strip = faint[yb0:yb1, xa:xb] if yb1 > yb0 else np.zeros((0, xb - xa), bool)
        cov_s = strip.mean(1) if strip.size else np.zeros(0)
        line_rows = cov_s >= 0.7
        for q in range(1, len(line_rows) - 1):           # 一条线中间断了一个像素（扫描的锯齿）：补上，别数成两条
            if not line_rows[q] and line_rows[q - 1] and line_rows[q + 1]:
                line_rows[q] = True
        under = count_runs(line_rows, 0.3 * ch)
        last = int(np.nonzero(line_rows)[0].max()) + 1 if line_rows.any() else 0
        low = 1 if strip_dot(m, int(d["cx"]), yb0 + last, next_top, ch) else 0
        high = sum(1 for c in hi_dots if abs(c["cx"] - d["cx"]) <= 0.3 * ch)
        items.append((d["cx"], "note", dict(x=d["cx"], low=low, high=min(high, 2), under=under, aug=0, dash=0)))
    # 反复记号是上下两个点叠在小节线旁边：挨着小节线的小块要有两个、上下错开才算；只有一个的多半是扫描的脏点或字的碎片，不算
    for c in small:
        g = near_group(c)
        if g is None:
            items.append((c["cx"], "aug", None))
        elif min(abs(c["cx"] - g[0]), abs(c["cx"] - g[1])) < 0.12 * ch:
            continue                                      # 压在小节线那一列上的小块：是断成几截的线本身，不是点
        elif sum(1 for o in small if near_group(o) is g and abs(o["cx"] - c["cx"]) <= 0.2 * ch and abs(o["cy"] - c["cy"]) >= 0.15 * ch) >= 1:
            items.append((c["cx"], "start" if c["cx"] > g[1] else "end", None))
    items += [(c["cx"], "dash", None) for c in dashes]
    items += [((g[0] + g[1]) / 2, "bar", None) for g in groups]
    items.sort(key=lambda it: it[0])
    out, cur = [], dict(notes=[], start=False, end=False)
    for x, kind, val in items:
        if kind == "bar":
            if cur["notes"]:
                out.append(cur)
                cur = dict(notes=[], start=False, end=False)
            elif out and cur["end"]:
                out[-1]["end"] = True
                cur["end"] = False
        elif kind == "note":
            cur["notes"].append(val)
        elif kind == "aug" and cur["notes"]:
            cur["notes"][-1]["aug"] += 1
        elif kind == "dash" and cur["notes"]:
            cur["notes"][-1]["dash"] += 1
        elif kind == "start":
            cur["start"] = True
        elif kind == "end":
            if cur["notes"]:
                cur["end"] = True
            elif out:
                out[-1]["end"] = True
    if cur["notes"]:
        out.append(cur)
    for bb in out:
        bb["arcs"] = []
    return out


USE_MODEL_OCTAVE = False  # 测量没找到点时是否采用模型的说法（试过：模型常把点安到旁边的音上，弊大于利）


def tokens_for(bar, idents, octs=None):
    """测量到的一个小节 + 模型认出的数字（如 ['5', '#4', '0']）→ 记号列表（交给 bar_to_notes 算拍数）。
    octs：模型认为的高低八度（-1/0/1），测量没找到点时用来补（点和横线粘在一起时测不出来）"""
    toks = ["|:"] if bar["start"] else []
    for j, (n, ident) in enumerate(zip(bar["notes"], idents)):
        low, high = n["low"], n["high"]
        if octs and not low and not high and USE_MODEL_OCTAVE:
            low, high = max(0, -octs[j]), max(0, octs[j])
        if low and high:          # 一个音不会上下都有点：上面那个是弧线的一端（延音线、圆滑线贴着数字），11-02
            high = 0
        oct_ = "" if ident.endswith("0") else "_" * low + "'" * high
        toks.append(ident + oct_ + (f"/{n['under']}" if n["under"] else "") + "." * min(n["aug"], 2))
        toks += ["-"] * n["dash"]
    if bar["end"]:
        toks.append(":|")
    return toks
