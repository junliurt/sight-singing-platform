# -*- coding: utf-8 -*-
"""
"1"的高度：哪几个高度让这首歌唱起来舒服（10-24）。网站（下拉框、默认高度）和 AI 示范后台（按哪个高度做常备的示范）共用，两边算出来一样。

以前默认高度只看调号：女声"1"在中央 C 那一组、男声低一组，完全不看旋律高低。《Hi-Ne-Ni》旋律在"1"上面 2–16 个半音，
女声唱到 C5–D6、男声唱到 C4–D5，都太高，有人说"太高"，听得最多的是 Liam 低 23 个半音。

做法：旋律相对"1"的最低、最高、按时值加权的中位数（lo、hi、med，半音）。每种声音有个舒服的音区（先按女声 A3–E5、男声 A2–E4，
以后按大家实际选的高度再调）。一个"1"的高度：整首旋律都落在音区里才算"合适"。合适的里面，谱上的调（任何一组）优先——
和原谱、伴奏同一个调；其次旋律中位数最靠音区中间的。排第一的是"推荐"。
都放不进去（音域太宽的歌）就取超出最少的几个。

高度的名字和网页、/job/{jid}/svs_one 一样：比谱上（调号第 4 组的"1"）高 s 个半音——0 = high，−12 = low，+3 = u3，−14 = d14。
"""
import statistics

import jianpu

PC = {"C": 0, "C#": 1, "Db": 1, "D": 2, "Eb": 3, "D#": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "Ab": 8, "G#": 8,
      "A": 9, "Bb": 10, "A#": 10, "B": 11}
DEG = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11}
RANGES = {"female": (57, 76), "male": (45, 64)}       # 舒服的音区（MIDI）：女声 A3–E5，男声 A2–E4
SHIFTS = list(range(5, -25, -1))                       # 网页上能选的：比谱上高 5 个半音到低两组
MAX_FITS = 5


def shift_name(s):
    return "high" if s == 0 else "low" if s == -12 else (f"u{s}" if s > 0 else f"d{-s}")


def name_shift(o):
    if o in (None, "", "high"):
        return 0
    if o == "low":
        return -12
    return int(o[1:]) * (1 if o[0] == "u" else -1)


def base_midi(key):
    """谱上的"1"：调号第 4 组（1=C 是中央 C）"""
    return 60 + PC.get(key or "C", 0)


def melody(path):
    """谱子 → (lo, hi, med)：旋律相对"1"的最低、最高、按时值加权的中位数（半音）。不唱的小节不算；没有音返回 None"""
    pts = []
    for b in jianpu.parse(path):
        if b.get("mute"):
            continue
        for acc, d, octv, beats in b["notes"]:
            if d not in DEG:
                continue
            pts.append((DEG[d] + 12 * octv + (1 if acc == "#" else -1 if acc == "b" else 0), beats))
    if not pts:
        return None
    weighted = [m for m, beats in pts for _ in range(max(1, int(round(beats * 4))))]
    return min(m for m, _ in pts), max(m for m, _ in pts), float(statistics.median(weighted))


def fits(key, mel, voice):
    """这种声音（female / male）合适的高度：[(名字, 比谱上高几个半音)]，最合适的在前；第一个就是推荐的"""
    lo_r, hi_r = RANGES[voice]
    center = (lo_r + hi_r) / 2
    lo, hi, med = mel
    base = base_midi(key)
    scored = []
    for s in SHIFTS:
        over = max(0, lo_r - (base + s + lo)) + max(0, (base + s + hi) - hi_r)
        # 谱上的调（高几组、低几组都行）放得进去就优先：和原谱、伴奏是同一个调
        scored.append((over, 0 if s % 12 == 0 else 1, abs(base + s + med - center), s))
    scored.sort()
    good = [x for x in scored if x[0] == 0][:MAX_FITS] or scored[:3]
    return [(shift_name(x[-1]), x[-1]) for x in good]


def octave_for(key, mel, voice, s):
    """同一个调（比谱上高 s 个半音，模 12），这种声音唱哪个八度最合适：旋律超出音区最少、中位数最靠音区中间（10-24：调共用、八度跟声音走）"""
    lo_r, hi_r = RANGES[voice]
    center = (lo_r + hi_r) / 2
    lo, hi, med = mel
    base = base_midi(key)
    cands = [t for t in range(s - 36, s + 37, 12) if SHIFTS[-1] <= t <= SHIFTS[0]]
    return min(cands, key=lambda t: (max(0, lo_r - (base + t + lo)) + max(0, (base + t + hi) - hi_r), abs(base + t + med - center)))


def recommend(key, mel, voice):
    """推荐的高度（名字）。女声：合适的里面排第一的；男声：和女声同一个调、男声合适的那个八度（男女唱同一个调，男声低八度）。
    旋律读不出来时按以前的规则：女声 high、男声 low"""
    if not mel:
        return "high" if voice == "female" else "low"
    f = fits(key, mel, "female")[0]
    return f[0] if voice == "female" else shift_name(octave_for(key, mel, "male", f[1]))


def singer_kind(sung_midi, mel):
    """唱的人这首歌的音区像女声还是男声：旋律在他唱的"1"上的中间，60.5（中央 C 稍上）以上算女声（和网页、decide 一样）"""
    return "female" if mel and sung_midi + mel[2] >= 60.5 else "male"


def voice_pitch(key, mel, voice, sung_midi=None):
    """这个普通 AI 声音默认唱哪个高度：(名字, MIDI)。有录音：和唱的人同一种（女 / 男）的照唱的"1"（mine）；另一种的同一个调、换到它合适的八度。
    只有谱子：推荐的高度（男女同一个调）"""
    base = base_midi(key)
    if sung_midi is not None:
        if not mel or singer_kind(sung_midi, mel) == voice:
            return "mine", int(round(sung_midi))
        t = octave_for(key, mel, voice, int(round(sung_midi - base)))
        return shift_name(t), base + t
    n = recommend(key, mel, voice)
    return n, base + name_shift(n)


def summary(path, key):
    """给网页的：旋律的音域、每种声音合适的高度和推荐。读不出旋律返回 None（网页照旧）"""
    try:
        mel = melody(path)
    except Exception:                                  # noqa: BLE001
        mel = None
    if not mel:
        return None
    out = {"lo": mel[0], "hi": mel[1], "med": mel[2], "base": base_midi(key), "fits": {}, "rec": {}, "ranges": RANGES}
    for voice in RANGES:
        rec = recommend(key, mel, voice)
        f = [n for n, _ in fits(key, mel, voice)]
        out["fits"][voice] = [rec] + [n for n in f if n != rec][:MAX_FITS - 1]   # 推荐的放第一个（男声的推荐和女声同一个调）
        out["rec"][voice] = rec
    return out
