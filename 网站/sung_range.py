# -*- coding: utf-8 -*-
"""
录音唱的是整首，还是只唱了前面一部分？

不能只看录音长度：同样 50 秒，可能是按谱上的速度唱了一半，也可能是唱得快、唱完了整首。
这里比较"音高怎么起伏"：假设速度大致均匀，把谱子前 k 个小节的音按时间平铺到录音里有声音的那一段，
看录音的音高和谱上的音高是不是一起高、一起低（相关），而且起伏的幅度一样大（斜率接近 1）。
和调、唱的"1"有多高都无关（只看相对起伏），也和速度无关。
"""
import csv
import math
import os
import sys
import tempfile

import numpy as np


def sung_pitch(pitch_csv, conf=0.5):
    """pitch.csv → (时间, 半音) 两个数组，只要有把握的点"""
    t, s = [], []
    with open(pitch_csv, encoding="utf-8-sig") as fh:
        for row in list(csv.reader(fh))[1:]:
            try:
                tt, f, c = float(row[0]), float(row[1]), float(row[3])
            except (ValueError, IndexError):
                continue
            if f > 0 and c >= conf:
                t.append(tt)
                s.append(12 * math.log2(f / 440))
    return np.array(t), np.array(s)


def score_notes(score_text, parse_score):
    """谱子文本 → 展开反复以后的 [(半音或 None（休止）, 拍数), ...]"""
    with tempfile.NamedTemporaryFile("w", suffix=".score.txt", delete=False, encoding="utf-8") as fh:
        fh.write(score_text)
        path = fh.name
    try:
        _, _, bars = parse_score(path)
    finally:
        os.remove(path)
    return [(semi, beats) for _, _, notes in bars for _, semi, beats in notes]


def fit(t, s, notes, bpb):
    """谱上的音平铺到 [t 的开头, t 的结尾]，按小节取平均（只比大轮廓：小节里快速来回的音，时间稍错一点就对不上），
    返回 (相关系数, 斜率)"""
    ends = np.cumsum([b for _, b in notes])
    total = ends[-1] if len(ends) else 0
    if total <= 0:
        return 0.0, 0.0
    pos = (t - t[0]) / max(1e-6, t[-1] - t[0]) * total     # 每个音高点对应谱上第几拍
    exp_bar, sung_bar = [], []
    for b0 in np.arange(0, total, bpb):
        b1 = min(total, b0 + bpb)
        # 这一小节谱上的平均音高（按拍数加权，不算休止）
        w = sv = 0.0
        start = 0.0
        for (semi, beats), end in zip(notes, ends):
            lo, hi = max(start, b0), min(end, b1)
            if semi is not None and hi > lo:
                w += hi - lo
                sv += semi * (hi - lo)
            start = end
        seg = s[(pos >= b0) & (pos < b1)]
        if w > 0 and len(seg) >= 5:
            exp_bar.append(sv / w)
            sung_bar.append(float(np.median(seg)))
    if len(exp_bar) < 4 or np.std(exp_bar) < 0.5:
        return 0.0, 0.0
    e, y = np.array(exp_bar), np.array(sung_bar)
    r = float(np.corrcoef(e, y)[0, 1])
    b = float(np.cov(e, y)[0, 1] / np.var(e, ddof=1))
    return r, b


MAX_PASSES = 4       # 整首最多认几遍（赞美诗多是三四段词）
TEMPO_MIN, TEMPO_MAX = 40, 200   # "只唱了前几小节"照这样唱出来的速度（每分钟几拍）得在这个范围里，不然后面其实还在唱（10-28）
PAUSE = 1.0          # 认唱了几遍时，停顿超过这么久的压短到 PAUSE_TO 秒（间奏、报幕后的前奏不占时间，不然后面几遍铺歪）
PAUSE_TO = 0.3


def squeeze(t):
    """时间轴上去掉长停顿：每段停顿超过 PAUSE 秒的，只算 PAUSE_TO 秒"""
    if len(t) < 2:
        return t
    gaps = np.diff(t)
    gaps = np.where(gaps > PAUSE, PAUSE_TO, gaps)
    return np.concatenate([[t[0]], t[0] + np.cumsum(gaps)])


def choose_passes(pitch_csv, bar_lines, to_score, parse_score, bpb, start=None, log=None, info=None):
    """整首唱了几遍（10-27）：把谱子整首重复 1、2、3、4 遍，各自平铺到录音里有声音的那一段（长停顿先压短），看哪个起伏最像。
    《到主前》原唱：报幕、前奏，唱一遍，间奏，再唱一遍；谱子只有一遍，以前第二遍没人管。
    要求明显比"一遍"像（代价少 0.3 以上）、本身也像（相关 ≥ 0.6）才认；拿不准就是 1。
    start：从第几秒算起（第一次分析找到的开始唱的地方）——不然开头的报幕也被当成在唱，《到主前》一遍、两遍都只有 0.32，去掉以后两遍 0.79、一遍 0.04
    info：给了就把"整首唱一遍"对得怎样写进去（info["one"] = (相关, 幅度比)），判"只唱了前几小节"之前先看它（10-28）"""
    t, s = sung_pitch(pitch_csv)
    if start is not None:
        keep = t >= start - 0.5
        t, s = t[keep], s[keep]
    if len(t) < 100:
        return 1
    tq = squeeze(t)
    try:
        one = score_notes(to_score(bar_lines), parse_score)
    except ValueError:
        return 1
    res = []
    for n in range(1, MAX_PASSES + 1):
        r, b = fit(tq, s, one * n, bpb)
        res.append((n, r, b, abs(math.log(b)) + 2 * (1 - r) if b > 0 else 99.0))
    if log:
        log("唱了几遍：" + "；".join(f"{n} 遍 相关 {r:.2f}、幅度比 {b:.2f}" for n, r, b, _ in res))
    if info is not None:
        info["one"] = (res[0][1], res[0][2])
    best = min(res, key=lambda x: x[3])
    if best[0] > 1 and best[1] >= 0.6 and best[3] < res[0][3] - 0.3:
        return best[0]
    return 1


def no_repeat(bar_lines):
    """去掉反复记号（只唱一遍）；谱里没有反复就返回 None。1. 2. 房子识谱时已经按演唱顺序展开了，所以只有 |: 和 :|"""
    if not any("|:" in l or ":|" in l for l in bar_lines):
        return None
    return [l.replace("|:", " ").replace(":|", " ").strip() for l in bar_lines]


def mute_outside(blocks, a, b):
    """只唱了第 a–b 小节（10-28）：整首谱子照留，别的小节加括号当"不唱"——小节号、结果页上的谱子都和整首一样（标"这次没唱"），
    分析程序、节奏、示范都跳过它们（和前奏一样）。以前是把谱子剪成这几小节，结果页上同一首歌的谱子有长有短，看不出剪过。
    反复记号只留唱的那一段里成对的：:| 在没唱的那段里时 |: 也去掉，不然分析程序会跳回去再对一遍。
    blocks：核对页格式、每小节一块（小节那一行连同下面的 // 歌词行）"""
    keep, opened = set(), None
    for i in range(a - 1, b):
        head = blocks[i].split("\n", 1)[0]
        if "|:" in head:
            opened = i
        if ":|" in head:
            if opened is not None:
                keep |= {(opened, "|:"), (i, ":|")}
                opened = None
            elif a == 1:                                       # 没有 |:：从头反复
                keep.add((i, ":|"))
    out = []
    for i, blk in enumerate(blocks):
        head, _, rest = blk.partition("\n")
        for sign in ("|:", ":|"):
            if sign in head and (i, sign) not in keep:
                head = head.replace(sign, " ")
        head = " ".join(head.split())
        if not (a - 1 <= i < b) and not head.startswith("("):
            head = f"( {head} )"
        out.append(head + ("\n" + rest if rest else ""))
    return out


def choose(pitch_csv, bar_lines, to_score, parse_score, bpb, min_frac=0.25, log=None, start=None):
    """bar_lines：核对页格式的小节列表；to_score(前 k 小节) → 谱子文本。
    返回 (k, 不唱反复)：唱了前 k 个小节（k == len(bar_lines) 就是整首）；不唱反复 = True 是整首唱了一遍、反复的地方没再唱。
    10-19 加了"不唱反复"：谱上的反复常常是识谱时看到两行歌词猜的，唱谱的人一般从头到尾唱一遍就完了；
    以前只试"前 k 小节（带反复）"，整首唱一遍的录音被判成"只唱了前 5 小节"（整首带反复相关 0.24，不带反复 0.97）。
    10-28："前 k 小节"是平铺到整段有声音的地方比的，照这样唱出来的速度（长停顿压短后）不在 TEMPO_MIN–TEMPO_MAX 就不算：
    学员甲唱整首反复版（212 秒）被判成"前 23 小节"——前 17 小节是前奏，只剩 6 小节铺满 170 多秒，每分钟 8 拍，后面其实一直在唱。
    start：从第几秒算起（算速度用，开头的报幕不算）"""
    t, s = sung_pitch(pitch_csv)
    n = len(bar_lines)
    if len(t) < 100:
        return n, False
    tq = squeeze(t[t >= start - 0.5] if start is not None and (t >= start - 0.5).sum() >= 2 else t)
    dur = max(1e-6, float(tq[-1] - tq[0]))                    # 唱了多久（长停顿压短）
    best, out, slow = None, [], None
    for k in range(max(2, int(n * min_frac)), n + 1):
        try:
            notes_k = score_notes(to_score(bar_lines[:k]), parse_score)
            r, b = fit(t, s, notes_k, bpb)
        except ValueError:                             # 前 k 小节里没有要唱的音（都是前奏）
            continue
        if b <= 0:
            continue
        cost = abs(math.log(b)) + 2 * (1 - r)              # 起伏幅度对得上（斜率≈1）、一起高低（相关≈1）
        out.append((k, r, b, cost))
        bpm = 60 * sum(x for _, x in notes_k) / dur
        if k < n and not (TEMPO_MIN <= bpm <= TEMPO_MAX):    # 照这样唱速度不可能：后面其实还在唱（或者早就唱完了）
            if slow is None or cost < slow[3]:
                slow = (k, r, b, cost, bpm)
            continue
        if best is None or cost < best[3]:
            best = (k, r, b, cost)
    whole = next((x for x in out if x[0] == n), None)
    once = None                                            # 整首、不唱反复
    nr = no_repeat(bar_lines)
    if nr:
        try:
            r, b = fit(t, s, score_notes(to_score(nr), parse_score), bpb)
            if b > 0:
                once = ("once", r, b, abs(math.log(b)) + 2 * (1 - r))
        except ValueError:
            pass
    if log and (best or slow):
        log((f"整首：相关 {whole[1]:.2f}、幅度比 {whole[2]:.2f}；" if whole else "整首：对不上；")
            + (f"整首不唱反复：相关 {once[1]:.2f}、幅度比 {once[2]:.2f}；" if once else "")
            + (f"最合适的前几小节：前 {best[0]} 小节，相关 {best[1]:.2f}、幅度比 {best[2]:.2f}" if best else "")
            + (f"（前 {slow[0]} 小节相关 {slow[1]:.2f}，可照这样唱每分钟只有 {slow[4]:.0f} 拍、不可能，不算）"
               if slow and (not best or slow[3] < best[3]) else ""))
    # 整首带反复本身就对得很好（相关 ≥ 0.8）就按整首；否则"整首唱一遍、不唱反复"明显比它对得好（代价少 0.3 以上）、本身又不太离谱（相关 ≥ 0.5）就换。
    # 10-24 以前要求换过去的相关 ≥ 0.8：《我心快乐》第 5 次整首带反复 0.08、不唱反复 0.63，0.63 没到 0.8 就退回了最差的"带反复"，
    # 速度算成 166 拍/分（实际约 80），竖线跑得比声音快
    if whole and whole[1] >= 0.8:
        return n, False

    # "只唱了前几小节"还是要相关 ≥ 0.8：前几小节音少、本来就容易对得像，放宽了快嘴练习这类整首唱完的录音被判成"只唱了前 7 小节"（回放 51 份试过）
    def better(x, need):
        return x and x[1] >= need and (whole is None or x[3] < whole[3] - 0.3)
    if better(once, 0.5) and (not best or once[3] <= best[3] or not better(best, 0.8)):
        return n, True
    if best and best[0] < n and better(best, 0.8):
        return best[0], False
    return n, False


if __name__ == "__main__":
    # python sung_range.py pitch.csv job.json：本地试验
    import json
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.dirname(here))
    sys.path.insert(0, os.path.join(os.path.dirname(here), "看图识谱"))
    from analyze_singing import parse_score
    import score_ocr
    job = json.load(open(sys.argv[2], encoding="utf-8"))
    bars = [l for l in job["visual"].splitlines() if l.strip() and not l.strip().startswith("//")]
    conv = lambda ls: score_ocr.visual_to_score(job["title"], job["key"], float(job["beats_per_bar"]), int(job["tempo"]), "\n".join(ls))[0]
    t, s = sung_pitch(sys.argv[1])
    for k in range(2, len(bars) + 1):
        r, b = fit(t, s, score_notes(conv(bars[:k]), parse_score), float(job["beats_per_bar"]))
        print(k, f"r={r:.2f} b={b:.2f}")
    print("选（前几小节, 不唱反复）：", choose(sys.argv[1], bars, conv, parse_score, float(job["beats_per_bar"]), log=print))
