"""音高曲线的数据（浏览器现场画图，static/curve.js；PDF 是服务器打开网页存的，同一份画法，10-30 起）。

curve.json 的内容：
    key        你唱的"1"有多高（MIDI 音高，可以带小数）；没对照谱子时是 null
    ylo, yhi   纵轴范围（MIDI：谱上最低音下 2 个半音 ～ 最高音上 3 个半音）
    a0, a1     横轴范围（秒）
    t, m       你唱的音高：时间（秒）和 MIDI 音高，中间断开处 m 是 null
    notes      [开始秒, 结束秒, 该唱 MIDI, 小节, 第几遍, 谱上的音, 扣掉小节整体偏移后的偏差, 实际偏差]（半音，没测到是 null），
               10-26 起多一项：实唱的频率（Hz，没测到是 null；以前写的 curve.json 没有，网页按"该唱 + 实际偏差"换算）；
               10-27 起再多一项：调突然变了（SLIP：0 没有，1 和前面几小节比，2 和前后几小节比，3 前面唱偏了、这里掉回来；以前的没有这一项，当 0）。
               这样的音扣掉偏移后的偏差是和那几小节比的，图上另画虚线框：该唱 + 实际偏差 − 扣掉后的偏差。
               10-28 起再多一项：和旁边几小节比偏了多少（调突然变了的音才有，别的 null）；"扣掉偏移后"不再按旁边的调重判，
               虚线框按"该唱 + 实际偏差 − 这一项"画（slip_dev）
    bars       [小节, 第几遍, 开始秒]

两个来源：
- 新分析的录音：analyze_singing.py 分析时直接调 pack() 写出来（音的结束时间是准的；有伴奏时已经去掉分离人声里的钢琴残渣；
  只分析一段时，段外的音高已经去掉）。
- 以前分析的录音：build() 从结果目录里已有的文件算（_pitch_cache.npz、notes.csv、rhythm_notes.csv），
  音的结束时间按"拍数 × 每拍几秒"估。有伴奏、只分析一段的，backfill_curves.py 一次性补算时另外处理。
"""
import csv
import json
import os

import numpy as np

THR = 0.02            # 人声置信度门槛（和 analyze_singing.py 的 --thr 默认值一样）
GRID_T = 0.03
VERSION = 3           # 改了算法就加一：旧的 curve.json 会重算
DEG = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11}
SLIP = {"比前面": 1, "比前后": 2, "回原调": 3}   # notes.csv 的"调突然变了"（analyze_singing.key_slips，10-27）；3 不标黄、不画框，只写 Hz
OCT = {"倍低": -2, "低": -1, "": 0, "高": 1, "倍高": 2}


def hz_to_midi(f):
    return 69 + 12 * np.log2(np.asarray(f, float) / 440.0)


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _rows(path):
    with open(path, encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def _r(v, k):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else round(float(v), k)


def _sung_hz(n):
    """实唱的频率：给了（notes.csv 的"实唱(Hz)"）就用，没给按 该唱 MIDI + 实际偏差 算（分析时偏差没取整，算出来是准的）"""
    if len(n) > 8 and n[8] is not None:
        return _r(n[8], 1)
    dev = _r(n[7], 6)
    return None if dev is None else round(440.0 * 2 ** ((float(n[2]) + dev - 69) / 12), 1)


def pack(t, f0, prob, notes, key=None, thr=THR, ylo=None, yhi=None):
    """测到的音高 + 每个音 → curve.json 的内容。
    notes：[开始秒, 结束秒, 该唱 MIDI, 小节, 第几遍, 谱上的音, 扣掉整体偏移后的偏差, 实际偏差（, 实唱 Hz（, 调突然变了 SLIP））]，
    开始秒是 None 的不画"""
    notes = [n for n in (notes or []) if n[0] is not None]
    if ylo is None or yhi is None:
        if notes:
            targets = [n[2] for n in notes]
            ylo, yhi = float(np.floor(min(targets)) - 2), float(np.ceil(max(targets)) + 3)
    ok = (~np.isnan(f0)) & (prob >= thr)
    if notes:   # 对照了谱子：只画唱的那一段，前后各留 1 秒（前奏、尾奏里分离出的"人声"多半是伴奏漏进来的，画出来像在唱；10-28）
        ok &= (t >= min(n[0] for n in notes) - 1.0) & (t <= max(n[1] if n[1] is not None else n[0] for n in notes) + 1.0)
    m = hz_to_midi(np.where(ok, f0, 1.0))
    if ylo is None:                                         # 没对照谱子：按唱到的音高定范围
        ylo, yhi = float(np.floor(np.percentile(m[ok], 2)) - 2), float(np.ceil(np.percentile(m[ok], 98)) + 2)
    ok &= (m >= ylo) & (m <= yhi)
    vt = t[ok]
    if not len(vt):
        return None
    a0, a1 = max(0.0, float(vt[0]) - 0.5), float(vt[-1]) + 0.5
    ts, ms = _line(t, m, ok, 2)                              # 隔一帧取一个点（约 12 毫秒一个），看不出差别，数据少一半
    bars = {}
    for n in notes:
        k = (n[3], n[4])
        bars[k] = min(n[0], bars.get(k, n[0]))
    return {"v": VERSION, "key": _r(key, 3), "ylo": ylo, "yhi": yhi, "a0": round(a0, 2), "a1": round(a1, 2),
            "t": ts, "m": ms,
            "notes": [[_r(n[0], 3), _r(n[1], 3), _r(n[2], 2), int(n[3]), int(n[4]), n[5], _r(n[6], 2), _r(n[7], 2), _sung_hz(n),
                       int(n[9]) if len(n) > 9 and n[9] else 0, _r(n[10], 2) if len(n) > 10 else None]
                      for n in notes],
            "bars": [[b, p, round(float(t_), 3)] for (b, p), t_ in sorted(bars.items(), key=lambda x: x[1])]}


def _line(t, m, ok, step):
    """黑线上的点：ok 的帧每 step 帧取一个 → (时间, MIDI)，断开处 MIDI 是 None"""
    ts, ms, last = [], [], None
    for i in np.flatnonzero(ok)[::step]:
        # 中间没声音就断开。唱名的辅音（sol 的 s、fa 的 f）测不到音高，每个音之间常空几十毫秒：
        # 空得短（0.1 秒以内）、前后音高又差不到一个半音的连起来，不然一条线碎成很多小段
        if last is not None:
            gap, jump = t[i] - last, abs(m[i] - ms[-1])
            if gap > 0.1 or (gap > 0.03 and jump > 1.2):
                ts.append(round(float((t[i] + last) / 2), 3)); ms.append(None)
        ts.append(round(float(t[i]), 3)); ms.append(round(float(m[i]), 2))
        last = t[i]
    return ts, ms


RMVPE_HOP = 0.01      # _rmvpe.npz 每 10 毫秒一个音高（analyze_singing.rmvpe_track）


def use_rmvpe(data, d):
    """黑线改用 RMVPE 测的音高画（11-04 你定的：只改图；分数、每个音的数字还是 pYIN 测的）。
    pYIN 的音高 0.1 个半音一档，长音在两档之间跳，画出来像台阶、像虚线；轻一点的地方还会漏测几十毫秒（第 25 讲）。
    RMVPE（_rmvpe.npz，10-30 起每个录音都算，颤音用它）连续、没有台阶。取哪段、纵轴范围、断开的规则和 pack 一样，每帧都取。
    有伴奏的不换：分离出的人声里有钢琴残渣，pYIN 那条线分析时去掉过，RMVPE 没去；没有 _rmvpe.npz 的也不换"""
    p = os.path.join(d, "_rmvpe.npz")
    if not data or not os.path.exists(p):
        return data
    try:
        with open(os.path.join(d, "job.json"), encoding="utf-8") as fh:
            if json.load(fh).get("has_accomp"):
                return data
        f0 = np.asarray(np.load(p)["f0"], float)
    except (OSError, ValueError, KeyError):
        return data
    t = np.arange(len(f0)) * RMVPE_HOP
    ok = f0 > 0
    notes = [n for n in data.get("notes") or [] if n[0] is not None]
    if notes:                                                # 只画唱的那一段，前后各留 1 秒（和 pack 一样）
        ok &= (t >= min(n[0] for n in notes) - 1.0) & (t <= max(n[1] if n[1] is not None else n[0] for n in notes) + 1.0)
    m = hz_to_midi(np.where(ok, f0, 1.0))
    ok &= (m >= data["ylo"]) & (m <= data["yhi"])
    if not ok.any():
        return data
    data["t"], data["m"] = _line(t, m, ok, 1)
    data["line"] = "rmvpe"
    return data


def save(d, data):
    out = os.path.join(d, "curve.json")
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, out)


def notes_from_files(d):
    """以前分析的结果：从 notes.csv（+ rhythm_notes.csv 的拍数）还原每个音；返回 (notes, key)"""
    rows = _rows(os.path.join(d, "notes.csv"))
    beats = []
    try:
        beats = [_num(r.get("拍数")) for r in _rows(os.path.join(d, "rhythm_notes.csv"))]
    except OSError:
        pass
    notes, keys = [], []
    for i, r in enumerate(rows):
        lab, hz, t0 = r["谱子上的音"], _num(r["应唱(Hz)"]), _num(r["开始时间(秒)"])
        if not hz:
            continue
        target = float(hz_to_midi(hz))
        deg = lab[-1:]
        if deg in DEG and lab[:-1] in OCT:
            keys.append(target - DEG[deg] - 12 * OCT[lab[:-1]])
        notes.append([t0, None, target, int(r["小节"]), int(r.get("第几遍") or 1), lab,
                      _num((r.get("扣掉小节整体偏移后(半音)") or "").replace("+", "")),
                      _num((r.get("偏差(半音)") or "").replace("+", "")),
                      beats[i] if i < len(beats) else None, _num(r.get("实唱(Hz)")), SLIP.get(r.get("调突然变了") or "", 0),
                      _num((r.get("比旁边几小节(半音)") or "").replace("+", ""))])
    if not notes or not keys:
        return None, None
    # 音的结束时间文件里没有：每拍几秒 = 相邻两个音的间隔 ÷ 前一个音的拍数，取中位数（大多数音后面紧跟着下一个音）；
    # 结束 = 开始 + 拍数 × 每拍几秒，不超过下一个音的开始
    timed = [n for n in notes if n[0] is not None]
    spb = [(b[0] - a[0]) / a[8] for a, b in zip(timed, timed[1:]) if a[8] and b[0] > a[0]]
    spb = float(np.median(spb)) if spb else 0.5
    for a, b in zip(timed, timed[1:] + [None]):
        end = a[0] + (a[8] or 1) * spb - GRID_T
        if b is not None:
            end = min(end, b[0] - GRID_T)
        a[1] = max(end, a[0] + 0.05)
    return [n[:8] + n[9:] for n in notes], float(np.median(keys))


def build(d, f0=None, start=None, end=None):
    """以前分析的结果 → curve.json 的内容。f0：替换缓存里的音高（有伴奏时去掉钢琴残渣后的）；start/end：只留这一段"""
    z = np.load(os.path.join(d, "_pitch_cache.npz"))
    t, prob = z["t"], z["prob"]
    f0 = z["f0"] if f0 is None else f0
    if start is not None or end is not None:
        f0 = np.where((t < (start or 0)) | (t > (end if end is not None else 1e9)), np.nan, f0)
    notes, key = notes_from_files(d)
    if not notes:
        return None
    return pack(t, f0, prob, notes, key)


def load(d):
    """读 curve.json；没有（或比分析结果旧、版本不对）就从已有文件现算一份写进去。算不出来返回 None"""
    out = os.path.join(d, "curve.json")
    src = [os.path.join(d, f) for f in ("_pitch_cache.npz", "notes.csv")]
    if os.path.exists(out) and (not all(os.path.exists(p) for p in src)
                                or os.path.getmtime(out) >= max(os.path.getmtime(p) for p in src)):
        with open(out, encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("v") == VERSION:
            return data
    if not all(os.path.exists(p) for p in src):
        return None
    data = build(d)
    if data:
        save(d, data)
    return data


# ---------------------------------------------------------------- 画图前加上的东西（网页、打印用的同一份）


def fit_view(data):
    """画图的范围（10-30 你说：第 1 小节的 1 没显示、第 1 小节的曲线贴着底边像被截断）：
    横轴从第一个小节线（或第一个音）起，以前从第一次出声前 0.5 秒起，第 1 小节的小节号和谱上的音落在左边外面；
    纵轴比谱上最低的音多留一个半音（共 3 个），并把实际唱到的高低（去掉最高、最低的 1%）包进去，最多再多 4 个半音（偶尔测错的音不把图压扁）。
    网页（app.curve_view）用，PDF 是打印网页，也是它；curve.json 本身不改"""
    if not data:
        return data
    starts = [b[2] for b in data.get("bars") or []] + [n[0] for n in data.get("notes") or [] if n[0] is not None]
    if starts:
        data["a0"] = round(max(0.0, min(data["a0"], min(starts) - 0.3)), 2)
    lo, hi = data["ylo"] - 1, data["yhi"]
    m = [v for v in data.get("m") or [] if v is not None]
    if m:
        lo = max(data["ylo"] - 4, min(lo, float(np.floor(np.percentile(m, 1))) - 1))
        hi = min(data["yhi"] + 4, max(hi, float(np.ceil(np.percentile(m, 99))) + 1))
    data["ylo"], data["yhi"] = float(lo), float(hi)
    return data


def attach_slips(data, job_dir):
    """调突然变了（10-28）：data["slips"] = [[从第几小节, 到第几小节, 第几遍（0 = 不分）, 一句话（当前语言）], ...]，
    曲线上在小节号和谱子之间画一条括线、写这一句（代替以前的"420 Hz，比第13小节的 6 低 0.6"）。见 summary.slip_spans"""
    import i18n
    import summary
    sp = summary.slip_spans(job_dir)
    if sp:
        data["slips"] = [[a, b, int(k) if k else 0, i18n.tr(t)] for a, b, k, t in sp]
    return data


def attach_score(data, job_dir):
    """一行谱子要的节奏（10-28）：这次结果用的谱子（score.txt）每小节的音和拍数 →
    data["score"] = {"小节号": [[唱名或"0", 高低, 升降, 拍数], ...]}，data["bpb"] = 每小节几拍。没有谱子就不加（那一行只画唱名）"""
    p = os.path.join(job_dir, "score.txt")
    if not data or not os.path.exists(p):
        return data
    import score_edit
    sj = score_edit.score_json(p)
    data["score"] = {str(i): [[n["d"], n["oct"], n["acc"], n["beats"]] for n in b["notes"]] for i, b in enumerate(sj["bars"], 1)}
    # 歌词（10-30 你要的：曲线上那行谱子也放歌词）：{"小节号": [[第 1 段每个音的字（休止也占一格）], [第 2 段], ...]}，没有词的小节不放
    lyr = {str(i): b["lyrics"] for i, b in enumerate(sj["bars"], 1) if any(any(c for c in v) for v in b.get("lyrics") or [])}
    if lyr:
        data["lyrics"] = lyr
    data["bpb"] = float(sj["meta"].get("beats_per_bar") or 4)
    return data


def bar_offsets(notes):
    """每小节整体偏高 / 偏低（和网页 curve.js 一样，10-27）：[(开始秒, 结束秒, 半音, 小节, 第几遍), ...]，按时间排。
    半音 = 这一小节各个音实际偏差的中位数（和全曲的"1"比，两位小数，四舍五入；10-28 以前一位）；从这一小节第一个音画到最后一个音结束"""
    by = {}
    for n in notes:
        by.setdefault((n[3], n[4]), []).append(n)
    out = []
    for (b, p), ns in by.items():
        v = [n[7] for n in ns if n[7] is not None]
        if v:
            out.append((min(n[0] for n in ns), max(n[1] for n in ns), float(np.floor(np.median(v) * 100 + 0.5) / 100), b, p))
    return sorted(out)


def attach_grades(data, job_dir):
    """每个音准不准（10-28 你定的：谱子、曲线上的颜色和"唱准"扣分一个标准，summary.note_grades）：
    data["grades"] = [等级, ...]，和 data["notes"] 一一对应（按小节、第几遍、开始时间对上 notes.csv 的行）。
    等级见 summary.note_grade：ok / off（黄）/ bad（红）/ short（太短，不算）/ glitch（测量可疑，不算）/ None（没测到）"""
    import summary
    if not data:
        return data
    by = {}
    for r, g in summary.note_grades(job_dir):
        t = summary._num(r.get("开始时间(秒)"))
        if t is not None:
            by.setdefault((str(r.get("小节")), str(r.get("第几遍") or "1")), []).append((t, g))

    def find(n):
        for t, g in by.get((str(n[3]), str(n[4])), []):
            if abs(t - n[0]) < 0.03:
                return g
        return summary.note_grade(n[6])
    data["grades"] = [find(n) for n in data.get("notes") or []]
    return data


def slip_dev(n):
    """调突然变了的音和旁边几小节比偏了多少（虚线框、说明用）：10-28 起存在第 11 项；以前的 curve.json 没有，"扣掉偏移后"那一项就是它"""
    return n[10] if len(n) > 10 and n[10] is not None else n[6]


def _grade(n, g):
    """一个音画什么颜色（和网页 curve.js 的 grade 一样）：g 是 attach_grades 算好的；太短、测量可疑的不标（当准的画）"""
    if n is None or n[6] is None:
        return "miss"
    if g is None:
        import summary
        g = summary.note_grade(n[6])
    return g if g in ("off", "bad") else "ok"


if __name__ == "__main__":
    import sys
    c = build(sys.argv[1])
    print(json.dumps({k: v for k, v in c.items() if k not in ("t", "m", "notes")}, ensure_ascii=False))
    print(len(c["t"]), "points,", len(c["notes"]), "notes;", c["notes"][:3])
