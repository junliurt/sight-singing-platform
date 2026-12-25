# -*- coding: utf-8 -*-
"""
唱歌音准分析工具

把一段清唱录音和简谱对齐，测出每个音唱的频率，算出：
  - 你唱的"1"是多少赫兹、相当于哪个音
  - 速度（每分钟多少拍）
  - 每个小节整体偏高/偏低多少（看有没有跑调）
  - 哪些音和前后的音距离不对（音程错误）
并画出音高曲线图（黑点 = 你唱的，红线 = 谱子应该唱的）。

用法（详见 音准分析方法.md）：
  python analyze_singing.py 录音.m4a
  python analyze_singing.py 录音.m4a --score 练习曲一.score.txt
  python analyze_singing.py 录音.m4a --measure 3.4-3.7 10-10.5
  python analyze_singing.py 合唱.mp3 --no-score --spectrogram
"""
import argparse
import json
import csv
import os
import re
import shutil
import subprocess
import sys

import numpy as np

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

try:
    import librosa
    from PIL import Image, ImageDraw, ImageFont
except ImportError as e:
    sys.exit(f"缺少 Python 库：{e.name}。请先运行：python -m pip install librosa pillow")

SR = 22050          # 采样率
HOP = 128           # 每 128 个采样点（约 5.8 毫秒）测一次音高
HOP_T = HOP / SR
CAP = 4.0           # 对齐时单个音的最大惩罚（半音），避免跑调把对齐带偏
DEG = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11}
DEG_INV = {v: k for k, v in DEG.items()}
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- 基础换算
def hz_to_midi(hz):
    return 69 + 12 * np.log2(np.asarray(hz, float) / 440.0)


def midi_to_hz(m):
    return 440.0 * 2 ** ((np.asarray(m, float) - 69) / 12)


def midi_name(m):
    """把半音编号换成音名，例如 48 -> C3，并附上偏差（音分，100 音分 = 1 个半音）"""
    n = int(round(float(m)))
    cents = (float(m) - n) * 100
    return f"{NOTE_NAMES[n % 12]}{n // 12 - 1}", cents


def parse_key(text):
    """--key 参数：可以写 F3、A#2、174.6（赫兹）"""
    try:
        return float(hz_to_midi(float(text)))
    except ValueError:
        pass
    t = text.strip().upper().replace("♯", "#")
    name, octv = t[:-1], int(t[-1])
    flats = {"DB": "C#", "EB": "D#", "GB": "F#", "AB": "G#", "BB": "A#"}
    name = flats.get(name, name)
    return float(NOTE_NAMES.index(name) + (octv + 1) * 12)


# ---------------------------------------------------------------- 音频
def find_ffmpeg(user_path):
    if user_path:
        return user_path
    p = shutil.which("ffmpeg")
    if p:
        return p
    for c in [r"D:\software\ffmpeg\bin\ffmpeg.exe", r"C:\ffmpeg\bin\ffmpeg.exe"]:
        if os.path.exists(c):
            return c
    sys.exit("找不到 ffmpeg。请安装 ffmpeg，或用 --ffmpeg 指定 ffmpeg.exe 的完整路径。")


def low_noise_ratio(path, ffmpeg):
    """录音里有多少时间被低频杂音（80 Hz 以下，比人声还低）盖住。
    用 9 段录音校准过：有杂音的录音约 24%–70%，干净的录音都不到 2%。"""
    p = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                       capture_output=True, check=True)
    y = np.frombuffer(p.stdout, np.float32)
    if len(y) < 16000:
        return 0.0
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=8000)) ** 2          # 每 0.5 秒一帧
    fr = librosa.fft_frequencies(sr=16000, n_fft=2048)
    low = S[(fr >= 20) & (fr < 80)].sum(0)
    tot = S[(fr >= 20) & (fr < 4000)].sum(0) + 1e-12
    loud = tot > np.percentile(tot, 30)                                     # 只看有声音的帧
    return float(np.mean(low[loud] / tot[loud] > 0.15))


def decide_highpass(value, path, ffmpeg):
    """--highpass 可以写数字，也可以写 auto：有低频杂音就滤（230 Hz），没有就不滤"""
    if str(value).lower() != "auto":
        return float(value), None
    r = low_noise_ratio(path, ffmpeg)
    return (230.0 if r > 0.10 else 0.0), r


def load_audio(path, ffmpeg, highpass, workdir):
    """用 ffmpeg 转成单声道 wav；highpass>0 时滤掉低于该频率的声音（去掉低频杂音）"""
    wav = os.path.join(workdir, "_audio.wav")
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", str(SR)]
    if highpass > 0:
        cmd += ["-af", f"highpass=f={highpass}:poles=2,highpass=f={highpass}:poles=2"]
    subprocess.run(cmd + [wav], check=True)
    y, _ = librosa.load(wav, sr=SR)
    os.remove(wav)
    return y


def track_pitch(y, fmin, fmax):
    """pYIN 算法测基频。返回 时间、基频(Hz，测不到为 nan)、是人声的置信度"""
    f0, _, prob = librosa.pyin(y, fmin=fmin, fmax=fmax, sr=SR,
                               frame_length=2048, hop_length=HOP)
    t = np.arange(len(f0)) * HOP_T
    return t, f0, prob


ACC_HOP = HOP * 2    # 测伴奏音高的帧距：只要每个音唱的时候伴奏弹什么（中位数），不用每 6 毫秒一次（放大 4 倍时短音不到 3 帧、测不到）


def accomp_pitch(ya, notes, fmin, fmax):
    """伴奏此刻弹的音要用的音高：只测唱到的那几段（前后各多 0.2 秒），帧距放大 2 倍。返回 时间、基频、置信度。
    10-27 以前把整段伴奏按每 6 毫秒测一遍，和录音一样长（279 秒的录音要测 279 秒的伴奏，前奏、间奏也测）"""
    spans = sorted((n["t"], n.get("t_end", n["t"]) + 0.05) for n in notes if not np.isnan(n.get("t", np.nan)))
    merged = []
    for a, b in spans:
        if merged and a - merged[-1][1] < 0.5:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    ts, fs, ps = [np.zeros(0)], [np.zeros(0)], [np.zeros(0)]
    for a, b in merged:
        i0, i1 = max(0, int((a - 0.2) * SR)), min(len(ya), int((b + 0.2) * SR))
        if i1 - i0 < 2048:
            continue
        f0, _, prob = librosa.pyin(ya[i0:i1], fmin=fmin, fmax=fmax, sr=SR, frame_length=2048, hop_length=ACC_HOP)
        ts.append(i0 / SR + np.arange(len(f0)) * ACC_HOP / SR)
        fs.append(f0)
        ps.append(prob)
    return np.concatenate(ts), np.concatenate(fs), np.concatenate(ps)


# ---------------------------------------------------------------- 谱子
SETTINGS = ("title", "beats_per_bar", "key", "tempo", "passes")   # passes：整首唱了几遍（10-27，网站认出来以后加上）


def score_meta(path):
    """谱子文件开头的设置：title（曲名）、beats_per_bar（每小节拍数）、key（调号，如 F）、tempo（速度）"""
    meta = {}
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = re.split(r"(?:^|\s)#(?=\s|$)", raw)[0].strip()
            if ":" in line and line.split(":", 1)[0].strip() in SETTINGS:
                k, v = (x.strip() for x in line.split(":", 1))
                meta[k] = v
    return meta


def bar_beats(meter):
    """拍号的写法 → 每小节几拍（四分音符 = 1 拍）：6、9、12 是 6/8、9/8、12/8（八分音符为一拍），每小节 3、4.5、6 拍；别的照旧（12-15）"""
    return meter / 2 if meter in (6, 9, 12) else meter


def parse_score(path, keep_mute=False, mute_notes=False):
    """读谱子文件，展开反复记号。返回 (标题, 每小节拍数, 展开后的小节列表)
    注释用"# "（# 后面跟空格）；"#4"、"b7" 表示升 4、降 7
    keep_mute：唱过以后又出现的不唱小节（间奏）照样占拍子，写成休止（有伴奏、按伴奏的拍子计时时用，10-27）。
    《主，我邀请你（完整版）》中间有 9 小节间奏：以前跳过，后面的副歌、主歌整段对早了 25 秒。开头的前奏照旧跳过（从哪儿开始唱另外找）
    mute_notes：不唱的小节连音一起留着（清唱时拿伴奏弹的旋律帮着对齐，见 mute_variant，10-28）；
    parse_score.mute_cat 和展开后的小节一一对应：要唱的是 None，不唱的是 "intro"（前奏）/ "inner"（间奏）/ "outro"（尾奏）"""
    title, bpb, passes = os.path.basename(path), 2.0, 1
    bars = []
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = re.split(r"(?:^|\s)#(?=\s|$)", raw)[0].strip()
            if not line:
                continue
            if ":" in line and line.split(":", 1)[0].strip() in SETTINGS:
                k, v = (x.strip() for x in line.split(":", 1))
                if k == "title":
                    title = v
                elif k == "beats_per_bar":
                    bpb = bar_beats(float(v))
                elif k == "passes":
                    passes = max(1, min(4, int(float(v or 1))))
                continue
            rep_start = rep_end = False
            toks = line.split()
            mute = len(toks) >= 2 and toks[0] == "(" and toks[-1] == ")"   # ( … )：不唱的小节（前奏、间奏、尾奏）
            if mute:
                toks = toks[1:-1]
            if toks and toks[0] == "|:":
                rep_start, toks = True, toks[1:]
            if toks and toks[-1] == ":|":
                rep_end, toks = True, toks[:-1]
            tail = 0                                            # :| 在小节中间：后面的音只在最后一遍唱（二房）
            if ":|" in toks:
                k = toks.index(":|")
                rep_end, tail, toks = True, len(toks) - k - 1, toks[:k] + toks[k + 1:]
            notes = []
            for tok in toks:
                lab, beats = tok.split(":")
                beats = float(beats.rstrip("()~"))            # 圆滑线 ( ) 和延音线 ~ 对分析没影响（延音的两个音各算一个）
                acc = 1 if lab.startswith("#") else (-1 if lab.startswith("b") else 0)
                d = lab[1:2] if acc else lab[0:1]
                if d == "0":
                    notes.append((None, None, beats))
                    continue
                if d not in DEG:
                    raise ValueError(f"谱子里看不懂的音：{tok}")
                octv = lab.count("'") - lab.count("_")
                notes.append((lab, DEG[d] + acc + 12 * octv, beats))
            bars.append(dict(no=len(bars) + 1, notes=notes, rs=rep_start, re=rep_end, mute=mute, tail=tail))
    # 展开反复（不唱的小节跳过，小节号照旧）
    expanded, i, start, done, rests, mutes = [], 0, 0, set(), set(), []
    while i < len(bars):
        b = bars[i]
        if b["rs"]:
            start = i
        if not b["mute"] or mute_notes:
            first_pass = b["re"] and i not in done
            notes = b["notes"][:len(b["notes"]) - b["tail"]] if first_pass and b["tail"] else b["notes"]
            expanded.append((b["no"], 2 if i in done else 1, notes))
            mutes.append(b["mute"])
        elif keep_mute and expanded:
            expanded.append((b["no"], 2 if i in done else 1, [(None, None, x[2]) for x in b["notes"]]))
            rests.add(len(expanded) - 1)
        if b["re"] and i not in done:
            done.update(range(start, i + 1))
            i = start
            continue
        i += 1
    while expanded and len(expanded) - 1 in rests:          # 最后面的尾奏不留（唱完就结束了，网页按 total_beats 往后推尾奏）
        rests.discard(len(expanded) - 1)
        expanded.pop()
    sung = [k for k, m in enumerate(mutes) if not m]
    parse_score.mute_cat = [None if not m else "intro" if not sung or k < sung[0] else "outro" if k > sung[-1] else "inner"
                            for k, m in enumerate(mutes)] if mute_notes else []
    if passes > 1:                                          # 整首唱了几遍（10-27）：整首再展开几遍；"第几遍" = 这个小节第几次唱
        once, seen, expanded = expanded, {}, []
        for _ in range(passes):
            for no, _, notes in once:
                seen[no] = seen.get(no, 0) + 1
                expanded.append((no, seen[no], notes))
    return title, bpb, expanded


def score_passes(path):
    """谱子文件头的 passes：整首唱了几遍（没写就是 1）"""
    try:
        return max(1, min(4, int(float(score_meta(path).get("passes") or 1))))
    except ValueError:
        return 1


def build_expected(expanded):
    """把谱子展开成"单位格"序列（每格 = 最短时值），用于对齐"""
    durs = [n[2] for _, _, ns in expanded for n in ns if n[1] is not None]
    if not durs:
        raise ValueError("谱子里没有要唱的音")
    unit = min(durs)
    units, ubeats, notes, beat = [], [], [], 0.0
    for bar_no, pas, ns in expanded:
        bar_beat0 = beat
        for lab, rel, beats in ns:
            if rel is not None:
                k = max(1, int(round(beats / unit)))
                notes.append(dict(bar=bar_no, pas=pas, label=lab, rel=rel, beats=beats,
                                  u0=len(units), u1=len(units) + k, beat=beat,
                                  pos=beat - bar_beat0))
                units += [rel] * k
                ubeats += [beat + i * beats / k for i in range(k)]
            beat += beats
    return np.array(units, float), np.array(ubeats), beat, notes


# ---------------------------------------------------------------- 对齐
GRID_T = 0.03        # 对齐用的时间格：30 毫秒
NAN_COST = 1.0       # 某一格测不到音高（换气、休止、太轻）时的代价
STEP_PEN = 1.2       # 每"快一点/慢一点"一次的代价：保证速度不会忽快忽慢
BAND = 3.0           # 每个音只在"按匀速估算的位置"前后这么多秒内寻找
GAP_T = 0.15         # 一个音前面分到的没声音的格子超过这么久（换气、空拍），开始时间按出声的地方算（assign_notes）
STEPS = np.array([[1, 1], [1, 0], [0, 1]])


def observed_grid(t, f0, prob, thr):
    """把录音的音高按 30 毫秒一格排好。没声音的格子记为 nan（保留在时间轴上，不抽掉）"""
    m = hz_to_midi(np.where(np.isnan(f0), 1.0, f0))
    ok = (~np.isnan(f0)) & (prob >= thr)
    k = max(1, int(round(GRID_T / HOP_T)))
    n = len(m) // k
    bt, bm = np.zeros(n), np.full(n, np.nan)
    for c in range(n):
        s = slice(c * k, (c + 1) * k)
        bt[c] = t[s].mean()
        if ok[s].sum() >= max(1, k // 2):
            bm[c] = np.median(m[s][ok[s]])
    bm = remove_outliers(bt, bm)
    v = np.where(~np.isnan(bm))[0]
    if len(v) == 0:
        return bt[:0], bm[:0]
    return bt[v[0]:v[-1] + 1], bm[v[0]:v[-1] + 1]


def remove_outliers(bt, bm, win=0.6):
    """去掉测错的点：和前后 0.6 秒的中位数相差超过半个八度的点。
    刚好差一个或两个八度的（算法把泛音当成了基音），挪回原来的八度；其余的当作没测到。"""
    out = bm.copy()
    good = ~np.isnan(bm)
    for i in np.where(good)[0]:
        sel = good & (np.abs(bt - bt[i]) <= win)
        diff = bm[i] - np.median(bm[sel])
        if abs(diff) > 6:
            k = round(diff / 12)
            out[i] = bm[i] - 12 * k if (k != 0 and abs(diff - 12 * k) <= 2) else np.nan
    return out


def expected_grid(notes, total_beats, n_cells):
    """按匀速把谱子展开成和录音一样多的时间格：每格对应的谱面音高（休止为 nan）和音的序号"""
    beats = (np.arange(n_cells) + 0.5) / n_cells * total_beats
    starts = np.array([n["beat"] for n in notes])
    ends = starts + np.array([n["beats"] for n in notes])
    idx = np.searchsorted(starts, beats, side="right") - 1
    rel, nidx = np.full(n_cells, np.nan), np.full(n_cells, -1)
    for c, i in enumerate(idx):
        if i >= 0 and beats[c] < ends[i]:
            rel[c], nidx[c] = notes[i]["rel"], i
    return rel, nidx


def dtw_cost(obs, rel, key, band_cells, backtrack=False, offset=None):
    """动态时间规整（DTW）：把录音的音高序列和谱子的音高序列对齐。
    offset：每一格允许的整体偏移（用来容纳慢慢跑调）"""
    target = rel + key + (0 if offset is None else offset)
    C = np.minimum(np.abs(obs[:, None] - target[None, :]), CAP)
    C[np.isnan(C)] = NAN_COST
    if band_cells:
        ii = np.arange(len(obs))[:, None]
        jj = np.arange(len(rel))[None, :]
        C[np.abs(ii - jj) > band_cells] = 50.0
    w = np.array([0.0, STEP_PEN, STEP_PEN])
    if backtrack:
        D, wp = librosa.sequence.dtw(C=C, step_sizes_sigma=STEPS, weights_add=w, backtrack=True)
        return D[-1, -1], wp[::-1]
    D = librosa.sequence.dtw(C=C, step_sizes_sigma=STEPS, weights_add=w, backtrack=False)
    return D[-1, -1], None


def find_key(obs, rel, band_cells, fixed_key=None):
    """在一系列可能的"1"里，找出和录音最吻合的那一个"""
    if fixed_key is not None:
        return fixed_key
    med = np.nanmedian(obs) - np.nanmedian(rel)
    cands = np.arange(med - 6, med + 6.01, 0.5)
    costs = [dtw_cost(obs, rel, k, band_cells)[0] for k in cands]
    best = cands[int(np.argmin(costs))]
    fine = np.arange(best - 0.5, best + 0.51, 0.1)
    costs = [dtw_cost(obs, rel, k, band_cells)[0] for k in fine]
    return float(fine[int(np.argmin(costs))])


def assign_notes(bt, bm, notes, nidx, path):
    """按对齐结果，算出每个音实际唱的音高和开始时间"""
    frames = [[] for _ in notes]
    for i, j in path:
        if nidx[j] >= 0:
            frames[nidx[j]].append(i)
    for n, fr in zip(notes, frames):
        fr = sorted(set(fr))
        if not fr:
            n["t"], n["sung"] = np.nan, np.nan
            continue
        # 前面分到了一段停顿（换气、空拍，GAP_T 以上没声音）的，开始按真正出声的格子算（10-26）：对齐时停顿的空格子也会分给后一个音，
        # 以前拿第一格当开始，《到主前》"安"后面换气停了 0.4 秒，"人"的开始被算在停顿中间，晚进、唱短都看不出来。
        # 只空了一两格的（快的音音高测得慢一点）不挪：十六分音符的开始挪几十毫秒，长短就测乱了
        voiced = [f for f in fr if not np.isnan(bm[f])] or fr
        start = voiced[0] if bt[voiced[0]] - bt[fr[0]] >= GAP_T else fr[0]
        end = voiced[-1] if bt[fr[-1]] - bt[voiced[-1]] >= GAP_T else fr[-1]
        n["t"], n["t_end"] = bt[start], bt[end]
        vals = bm[voiced]
        a = int(len(vals) * 0.2)
        core = vals[a:len(vals) - a] if len(vals) >= 5 else vals   # 去掉头尾的滑音
        core = core[~np.isnan(core)]
        n["sung"] = float(np.median(core)) if len(core) else np.nan


# ---------------------------------------------------------------- 颤音（规则 C，10-30，第 19 讲）
# pYIN 碰上宽颤音会偏向摆动的上沿（往下摆的帧没把握被筛掉、还"粘"在高处），原唱的长音被多判偏高。
# 办法：RMVPE（rmvpe_f0.py，神经网络，跟得上颤音）把整段测一遍；摆得够宽、又有规律地来回摆的音，音高换成 RMVPE 的平均（颤音的中心）。
# 只看摆幅不行：会众"摆幅大"的音多是滑音（从下面滑上来），平均会被滑音拖偏，所以还要"有规律"。65 段推演：会众最多差 1 分
VIB_SWING = (1.5, 4.0)    # 摆幅（音中段 RMVPE 帧上下 10% 之间，半音）在这个范围才算宽颤音；超过 4 更像滑音、装饰音
VIB_REG = 0.3             # 规律性（vib_regularity）到这个数才算颤音；原唱 0.45–0.70，滑音约 0；0.4 时慢 20% 的原唱有两个颤音（0.34、0.35）认不出
VIB_MOVE = 3.0            # 颤音中心和 pYIN 差 3 个半音以上：多半有一边测错了，不换
RMVPE_PY = os.environ.get("RMVPE_PYTHON", "/data/sep/venv-as/bin/python")   # 有 PyTorch 的环境（分离服务的）
RMVPE_HOP = 0.01


def vib_regularity(st):
    """颤音有多规律：去掉直线趋势后，周期 120–280 毫秒（每秒 3.5–8 次；放慢 20% 的录音颤音约每秒 4 次）里自相关的最高值。
    1 = 完全规律的来回摆动；滑音、乱晃接近 0 或是负数。帧太少（不到 0.3 秒）返回 0"""
    st = np.asarray(st, float)
    if len(st) < 30:
        return 0.0
    i = np.arange(len(st))
    x = st - np.polyval(np.polyfit(i, st, 1), i)
    x = x - x.mean()
    ac = np.correlate(x, x, "full")[len(x) - 1:] / (np.dot(x, x) + 1e-9)
    lags = np.arange(12, min(29, len(ac)))
    return float(ac[lags].max()) if len(lags) else 0.0


def rmvpe_track(audio, out):
    """RMVPE 测的音高（Hz，每 10 毫秒一个，0 = 没在唱）；存在结果文件夹的 _rmvpe.npz（同一个录音文件不重算）。
    没有 PyTorch 环境（本机试运行）或出错就返回 None：颤音照 pYIN 算"""
    cache = os.path.join(out, "_rmvpe.npz")
    st = os.stat(audio)
    sig = f"{os.path.basename(audio)}|{st.st_size}"
    try:
        z = np.load(cache)
        if str(z["sig"]) == sig:
            return z["f0"]
    except (OSError, KeyError, ValueError):
        pass
    if not os.path.exists(RMVPE_PY):
        print("（没有 RMVPE 的环境，颤音照 pYIN 算）")
        return None
    tmp = os.path.join(out, "_rmvpe_new.npz")
    try:
        # 线程数跟着网站给每段分析的限制走（OMP_NUM_THREADS=2：几段同时分析时不互相抢）；单独运行时 4 个
        subprocess.run([RMVPE_PY, os.path.join(HERE, "rmvpe_f0.py"), audio, tmp, "--threads", os.environ.get("OMP_NUM_THREADS") or "4"],
                       check=True, timeout=600, capture_output=True)
        f0 = np.load(tmp)["f0"]
    except (subprocess.SubprocessError, OSError, KeyError, ValueError) as e:
        print(f"（RMVPE 没算成，颤音照 pYIN 算：{str(e)[:120]}）")
        return None
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    np.savez_compressed(os.path.join(out, "_rmvpe.tmp.npz"), f0=f0, sig=sig)
    os.replace(os.path.join(out, "_rmvpe.tmp.npz"), cache)
    return f0


def vibrato_fix(notes, f0, key, hop=RMVPE_HOP):
    """宽、又有规律的颤音：音高换成 RMVPE 的平均（颤音的中心）。音的时间段和曲线上一样（t 到 t_end + GRID_T），只看中段（去掉头尾各 15%）。
    原来 pYIN 测的留在 n["sung_pyin"]。返回换了的音：[{bar, pas, t, pyin, center, swing, reg}]（pyin、center 是和谱上的音比的半音）"""
    f0 = np.asarray(f0, float)
    fixed = []
    for n in notes:
        if np.isnan(n.get("t", np.nan)) or np.isnan(n.get("sung", np.nan)):
            continue
        a, b = n["t"], n.get("t_end", n["t"]) + GRID_T
        v = f0[int(a / hop):int(b / hop)]
        v = v[v > 0]
        v = v[int(len(v) * 0.15):max(int(len(v) * 0.85), 1)]
        if len(v) < 5:
            continue
        st = hz_to_midi(v)
        swing = float(np.percentile(st, 90) - np.percentile(st, 10))
        if not (VIB_SWING[0] < swing <= VIB_SWING[1]):
            continue
        reg, center = vib_regularity(st), float(np.mean(st))
        if reg < VIB_REG or abs(center - n["sung"]) > VIB_MOVE:
            continue
        tg = key + n["rel"]
        fixed.append(dict(bar=int(n["bar"]), pas=int(n.get("pas", 1)), t=round(float(a), 3), pyin=round(float(n["sung"] - tg), 2),
                          center=round(center - tg, 2), swing=round(swing, 2), reg=round(reg, 2)))
        n["sung_pyin"], n["sung"] = n["sung"], center
    return fixed


def track_beats(y, bpm_hint):
    """伴奏（钢琴）的拍子：每一拍的时刻。按谱上的速度找；找成了两倍 / 一半的速度就修回来"""
    tempo, frames = librosa.beat.beat_track(y=y, sr=SR, start_bpm=bpm_hint or 90, units="frames")
    beats = librosa.frames_to_time(frames, sr=SR)
    if len(beats) < 4:
        return beats, float(np.atleast_1d(tempo)[0])
    bpm = 60.0 / float(np.median(np.diff(beats)))
    if bpm_hint and bpm > 1.6 * bpm_hint:          # 数成了两倍：隔一拍取一拍
        beats = beats[::2]
    elif bpm_hint and bpm < 0.6 * bpm_hint:        # 数成了一半：中间补一拍
        beats = np.sort(np.concatenate([beats, (beats[:-1] + beats[1:]) / 2]))
    return beats, 60.0 / float(np.median(np.diff(beats)))


def beat_positions(times, beats):
    """时刻 → 在伴奏拍子里的位置（第几拍，可以是小数）；拍子范围之外按平均拍长外推"""
    step = float(np.median(np.diff(beats)))
    pos = np.interp(times, beats, np.arange(len(beats)))
    pos = np.where(times < beats[0], (times - beats[0]) / step, pos)
    pos = np.where(times > beats[-1], len(beats) - 1 + (times - beats[-1]) / step, pos)
    return pos


def beat_grid(notes, total_beats, pos, start):
    """按伴奏的拍子铺谱子：每个时间格对应谱上的哪个音（谱子的第 0 拍落在伴奏的第 start 拍）"""
    beats = pos - start
    starts = np.array([n["beat"] for n in notes])
    ends = starts + np.array([n["beats"] for n in notes])
    idx = np.searchsorted(starts, beats, side="right") - 1
    rel, nidx = np.full(len(pos), np.nan), np.full(len(pos), -1)
    for c, i in enumerate(idx):
        if i >= 0 and 0 <= beats[c] < min(ends[i], total_beats):
            rel[c], nidx[c] = notes[i]["rel"], i
    return rel, nidx


SEG_GAP = 1.5        # 有伴奏时找"从哪儿开始唱"：停了这么久以后又出声的地方，也当可能的开头（10-27）
SEG_SPAN = 40.0      # 只看第一次出声以后这么多秒里的（再往后多半是唱第二遍了）
SEG_MAX = 4          # 最多几个可能的开头
SHORTLIST = 2        # 粗排以后，前几个候选再细找"1"的高度（10-27 三段伴奏录音里粗排第一名都就是最后选中的，第三名差得很远）


def sing_starts(bt, bm):
    """可能开始唱的地方（格子序号）：第一次出声，和之后停了 SEG_GAP 秒以上又出声的地方。
    10-27：《到主前》原唱开头先报幕"第三百九十四首……"，再弹前奏，约 20 秒才开始唱；以前只在第一次出声处找，整份谱子早了 21 秒"""
    v = np.where(~np.isnan(bm))[0]
    out = [int(v[0])]
    for a, b in zip(v[:-1], v[1:]):
        if bt[b] - bt[a] >= SEG_GAP and bt[b] - bt[v[0]] <= SEG_SPAN and len(out) < SEG_MAX:
            out.append(int(b))
    return out


def align_beats(bt, bm, notes, total_beats, key, beats, bpb, log=print):
    """有伴奏时的对齐：时间由伴奏的拍子定，只需要找歌声从伴奏的第几拍开始唱谱子的第 1 拍。
    候选：每个可能开始唱的地方（sing_starts）前后几拍。先粗排：每个候选的"1"按音高差的中位数估一下，只对齐一次；
    再把最好的 SHORTLIST 个细找"1"的高度、取最好的（10-27 以前每个候选都细找，要对齐 300 来次，159 秒的录音要 4 分钟），交给 align 做跑调修正。"""
    pos = beat_positions(bt, beats)
    step = float(np.median(np.diff(beats)))
    band = int(round(step / GRID_T))                   # 允许偏离拍子网格一拍
    starts = sorted({s for c in sing_starts(bt, bm)
                     for s in range(int(np.floor(pos[c])) - int(bpb), int(np.ceil(pos[c])) + int(bpb) + 1)})
    rough = []
    for start in starts:
        rel, nidx = beat_grid(notes, total_beats, pos, start)
        both = ~np.isnan(rel) & ~np.isnan(bm)
        if np.sum(~np.isnan(rel)) < 10 or both.sum() < 10:
            continue
        k0 = key if key is not None else float(np.median(bm[both] - rel[both]))
        rough.append((dtw_cost(bm, rel, k0, band)[0], start, rel, nidx))
    best = None
    for _, start, rel, nidx in sorted(rough, key=lambda x: x[0])[:SHORTLIST]:
        k = find_key(bm, rel, band, key)
        cost = dtw_cost(bm, rel, k, band)[0]
        if best is None or cost < best[0]:
            best = (cost, start, k, rel, nidx)
    if best is None:
        raise RuntimeError("歌声和伴奏的拍子对不上")
    cost, start, k, rel, nidx = best
    t_start = float(np.interp(start, np.arange(len(beats)), beats)) if 0 <= start < len(beats) else beats[0] + start * step
    log(f"按伴奏计时：每拍 {step:.3f} 秒（每分钟 {60 / step:.0f} 拍），歌声从伴奏的第 {start + 1} 拍（{t_start:.1f} 秒）开始唱谱子的第 1 小节")
    align_beats.info = dict(beats=[round(float(b), 3) for b in beats], start_beat=int(start), step=round(step, 4), bpb=bpb)
    return align(bt, bm, notes, total_beats, k, step, grid=(rel, nidx))


def fill_from_grid(bt, bm, notes, nidx):
    """有伴奏时每个音该在哪几拍是知道的：DTW 没分到帧的音（多半是唱得离谱太远，被对齐跳过了），
    直接取它那几拍里测到的音高——这样“唱成了别的音”会老实报出来，而不是“没测到”"""
    for i, n in enumerate(notes):
        if not np.isnan(n.get("t", np.nan)):
            continue
        cells = np.where(nidx == i)[0]
        vals = bm[cells] if len(cells) else np.array([])
        good = cells[~np.isnan(vals)]
        if len(good) >= 2:
            n["t"], n["t_end"] = bt[good[0]], bt[good[-1]]
            n["sung"] = float(np.median(bm[good]))


def align(bt, bm, notes, total_beats, key, band_s, iters=5, win=2.0, grid=None):
    """先对齐一次，估计每个地方整体偏高/偏低多少，再带着这个偏移重新对齐，反复几次。
    这样即使唱着唱着整体跑调了几个半音，音和谱子也还能对得上。
    grid：(rel, nidx) 预先铺好的谱子格（有伴奏时按拍子铺）；不给就按匀速铺"""
    rel, nidx = grid if grid is not None else expected_grid(notes, total_beats, len(bm))
    band = int(band_s / GRID_T) if band_s and band_s > 0 else 0
    key = find_key(bm, rel, band, key)
    offset = np.zeros(len(rel))
    for _ in range(iters + 1):
        _, path = dtw_cost(bm, rel, key, band, backtrack=True, offset=offset)
        assign_notes(bt, bm, notes, nidx, path)
        if grid is not None:
            fill_from_grid(bt, bm, notes, nidx)
        ts = np.array([n["t"] for n in notes])
        ds = np.array([n["sung"] - key - n["rel"] for n in notes])
        ok = ~np.isnan(ds) & ~np.isnan(ts)
        if ok.sum() < 3:
            break
        loc = np.zeros(len(notes))
        for i, t in enumerate(ts):
            if np.isnan(t):
                continue
            sel = ok & (np.abs(ts - t) <= win)
            loc[i] = np.clip(np.median(ds[sel]) if sel.sum() >= 3 else np.median(ds[ok]), -6, 6)
        new = np.where(nidx >= 0, loc[np.maximum(nidx, 0)], 0.0)
        if np.max(np.abs(new - offset)) < 0.05:
            break
        offset = new
    return key


START_SPAN = 45.0    # 清唱找"从哪儿开始唱谱子的第 1 小节"：在第一次出声以后这么多秒里找（10-28）
START_STEP = 0.25    # 每隔这么久试一个开头


def fit_score(notes, key):
    """对齐得好不好：要唱的音（不唱小节的音不算）里，测到、而且扣掉整体偏移后在 0.7 个半音以内的占多少（没测到的算没对上）"""
    sung = [n for n in notes if not n.get("mute")]
    d = np.array([n["sung"] - key - n["rel"] for n in sung if not np.isnan(n.get("sung", np.nan))])
    if not sung or len(d) < 5:
        return 0.0
    return float(np.sum(np.abs(d - np.median(d)) <= 0.7)) / len(sung)


def mute_variant(path, cats_keep):
    """谱子展开，不唱的小节里 cats_keep 那几类（"intro" / "inner" / "outro"）连音留着、标 mute：对齐时当参照（伴奏弹的就是这些音），
    不评分（10-28）。返回 (音, 一共几拍)"""
    _, _, full = parse_score(path, mute_notes=True)
    keep = [(e, c) for e, c in zip(full, parse_score.mute_cat) if c is None or c in cats_keep]
    _, _, total, notes = build_expected([e for e, _ in keep])
    mbars = {(e[0], e[1]) for e, c in keep if c}
    for n in notes:
        n["mute"] = (n["bar"], n["pas"]) in mbars
    return notes, total


def best_start(bt, bm, notes, total_beats, key):
    """清唱找从哪一格开始唱谱子的第 1 拍（10-28）：第一次出声以后 START_SPAN 秒里每隔 START_STEP 秒试一个开头，
    把谱子按匀速铺到"开头 → 最后出声"，数有声音的格子里和谱上差不到 1 个半音的占多少（不对齐，很快），取最多的。
    audio.mp3 那段《主，我邀请你》开头 8 秒是很轻的钢琴，以前从第一次出声（0.3 秒）铺，第 18 小节对到 0.3 秒"""
    v = np.where(~np.isnan(bm))[0]
    if len(v) < 20:
        return 0
    best, out, last = -1.0, int(v[0]), -1e9
    for c in v[bt[v] <= bt[v[0]] + START_SPAN]:
        if bt[c] - last < START_STEP:
            continue
        last = bt[c]
        rel, _ = expected_grid(notes, total_beats, len(bm) - c)
        obs = bm[c:]
        both = ~np.isnan(rel) & ~np.isnan(obs)
        if both.sum() < 20:
            continue
        score = float(np.mean(np.abs(obs[both] - key - rel[both]) <= 1.0)) * both.sum() / max(1, (~np.isnan(obs)).sum())
        if score > best:
            best, out = score, int(c)
    return out


SPEECH_GAP = 1.5     # 开头说话（报幕、念白）：按停这么久以上的地方切成一段一段
SPEECH_STEADY = 0.15 # 一段里有声的帧，落在"稳住的音"上的不到这么多，算说话（11-09：457 原唱开头念白 0–17 秒约 3%，唱的两遍约 40%）
STEADY_LEN, STEADY_RANGE = 0.2, 0.5   # 稳住的音：连续这么多秒以上，音高在这么多个半音以内


def speech_intro_end(t, f0):
    """开头是说话（报幕、念白：音高一直在滑，几乎没有稳住的音）的话，歌声从第几秒开始；不是返回 None（11-09，示范的原声）。
    有声的帧按停顿切段，从头往后，稳住的音占不到 SPEECH_STEADY 的段算说话，碰到第一段像唱歌的就停；说话占了一大半就当没判出来"""
    m = np.where(np.isnan(f0), np.nan, 12 * np.log2(np.where(np.isnan(f0), 1.0, f0) / 440.0) + 69)
    v = np.where(~np.isnan(m))[0]
    if len(v) < 20:
        return None
    steady = np.zeros(len(m), bool)
    i = 0
    while i < len(m):
        if np.isnan(m[i]):
            i += 1
            continue
        j, lo, hi = i, m[i], m[i]
        while j + 1 < len(m) and not np.isnan(m[j + 1]) and max(hi, m[j + 1]) - min(lo, m[j + 1]) <= STEADY_RANGE:
            j += 1
            lo, hi = min(lo, m[j]), max(hi, m[j])
        if t[j] - t[i] >= STEADY_LEN:
            steady[i:j + 1] = True
        i = j + 1
    cuts = [0] + [k + 1 for k in range(len(v) - 1) if t[v[k + 1]] - t[v[k]] >= SPEECH_GAP] + [len(v)]
    for a, b in zip(cuts[:-1], cuts[1:]):
        seg = v[a:b]
        if steady[seg].mean() >= SPEECH_STEADY:
            if a == 0 or a > len(v) / 2:                       # 一开头就是唱；或者"说话"占了一大半（多半判错了）
                return None
            return float(t[seg[0]])
    return None


PASS_GAP = 0.8       # 清唱、整首唱了几遍：在停顿超过这么久的地方切开


def split_passes(bt, bm, passes):
    """清唱、整首唱了几遍（10-27）：切成几段 [(开始格, 结束格), ...]。按有声音的格子数平分，
    切在离等分点一遍的 20% 以内最长的停顿处（几遍之间常停一下、换气）；那附近没有停顿就切在离等分点最近的停顿，再没有就切在等分点"""
    v = np.where(~np.isnan(bm))[0]
    if passes <= 1 or len(v) < passes * 10:
        return [(0, len(bm))]
    gaps = [(i, bt[v[i + 1]] - bt[v[i]]) for i in range(len(v) - 1) if bt[v[i + 1]] - bt[v[i]] >= PASS_GAP]
    one = len(v) / passes
    cuts = []
    for k in range(1, passes):
        target = k * one
        near = [(g, i) for i, g in gaps if abs(i + 1 - target) <= 0.2 * one]
        if near:
            i = max(near)[1]
        elif gaps:
            i = min(gaps, key=lambda x: abs(x[0] + 1 - target))[0]
        else:
            i = int(round(target)) - 1
        cuts.append(int(v[min(len(v) - 1, i + 1)]))
    edges = [0] + sorted(set(cuts)) + [len(bm)]
    out = []
    for a, b in zip(edges[:-1], edges[1:]):                  # 每段只留有声音的部分：段尾的停顿算进去，这一遍会被均匀铺长（速度测慢）
        w = v[(v >= a) & (v < b)]
        if len(w):
            out.append((int(w[0]), int(w[-1]) + 1))
    return out


def align_passes(notes, total_beats, passes, one_pass):
    """整首唱了几遍（10-27）：一遍一遍地对，每一遍从谱子第 1 小节起、各自找开头（中间的间奏多长都不影响）。
    one_pass(p, 这一遍的音, 一遍几拍) → 这一遍的"1"；对之前把这一遍的音的拍子位置挪成从 0 起，对完挪回。返回第一遍的"1" """
    n1, b1 = len(notes) // passes, total_beats / passes
    keys = []
    for p in range(passes):
        ns = notes[p * n1:(p + 1) * n1]
        for n in ns:
            n["beat"] -= p * b1
        try:
            keys.append(one_pass(p, ns, b1))
        finally:
            for n in ns:
                n["beat"] += p * b1
    return keys[0]


BLOCK_MIN = 8        # 有伴奏时按"跳回去"切段：一段至少这么多个音，太短的并到前一段


def repeat_blocks(notes):
    """谱子"跳回去"的地方（反复记号回到前面、整首再唱一遍）切开：[(开始, 结束), ...]（音的序号）；太短的段并到前一段"""
    cuts = [0] + [i for i in range(1, len(notes)) if notes[i]["bar"] < notes[i - 1]["bar"]]
    cuts = [c for k, c in enumerate(cuts) if k == 0 or c - cuts[k - 1] >= BLOCK_MIN]
    if len(notes) - cuts[-1] < BLOCK_MIN and len(cuts) > 1:
        cuts.pop()
    return list(zip(cuts, cuts[1:] + [len(notes)]))


def align_beats_passes(bt, bm, notes, total_beats, key, beats, bpb, passes=1):
    """有伴奏：在谱子跳回去的地方切开、一段一段地对（10-27）。每一段先把前面几段唱过的那段遮掉，再从后面找这一段从伴奏的第几拍开始，
    中间有没有间奏、多长都不影响。一开始只在整首唱几遍时切（passes）；同一天看到《主，我邀请你》原唱反复记号的两遍之间有钢琴间奏，
    第二遍接在第一遍后面铺就整体对早了（第一遍唱准 100%，第二遍 29%），改成反复记号也切。返回 (第一段的"1", 每一段的 align_beats.info)"""
    infos, keys, prev_end = [], [], None
    for a, b in repeat_blocks(notes):
        ns = notes[a:b]
        off = ns[0]["beat"] - ns[0]["pos"]                     # 这一段第一个小节在展开后的谱子上第几拍
        nb = (notes[b]["beat"] - notes[b]["pos"] if b < len(notes) else total_beats) - off
        bm_p = bm.copy()
        if prev_end is not None:
            bm_p[bt <= prev_end + 0.3] = np.nan
        for n in ns:
            n["beat"] -= off
        try:
            keys.append(align_beats(bt, bm_p, ns, nb, key, beats, bpb))
            infos.append(align_beats.info)
        except (RuntimeError, IndexError, ValueError):        # 后面没有歌声了（这一段没唱）：这一段的音都算没测到
            for n in ns:
                n["t"] = n["t_end"] = n["sung"] = np.nan
        finally:
            for n in ns:
                n["beat"] += off
        ends = [n.get("t_end", n["t"]) for n in ns if not np.isnan(n.get("t_end", n["t"]))]
        if ends:
            prev_end = max(ends)
    return keys[0], infos


# ---------------------------------------------------------------- 分析
def looks_like_error(diff, n, accomp):
    """和前后的音（或本小节）差得离谱，是测错了还是真唱错了？
    清唱：超过半个八度就当测错（清唱录音里这么大的差多半是算法抓到了泛音）。
    有伴奏：时间是伴奏定的、每个音的位置可靠，差得多就是真唱错了，要老实报出来；只有两种情况当测错：
    正好差一两个八度（抓到泛音），或者唱的和伴奏这一刻弹的是同一个音（多半是伴奏漏进人声里，不是她唱的）"""
    if abs(diff) <= 6:
        return False
    if not accomp:
        return True
    return abs(abs(diff) - 12) < 1.5 or abs(abs(diff) - 24) < 1.5


SLIP_MIN, SLIP_MAX = 0.6, 2.0   # 调突然变了：相邻几小节的整体偏移一下子变了这么多（半音）；再多多半是唱错音、谱子配错，另有判法
SLIP_STEADY = 0.6               # 变之前两小节、变之后三小节，各自的整体偏移相差不超过这么多（是"一下子"变的，不是慢慢跑的）
SLIP_STEP = 0.7                 # 变的那一步（前一小节最后一个音 → 这一小节第一个音）音程差这么多以上、方向一样
SLIP_RUN = 4                    # "又回来了"时，前面偏的那段最多几小节；再长算心里的"1"变了（跑调），不标音
SLIP_HOME = 0.3                 # 变之前已经比开头的调偏了这么多、变完离开头更近：是"掉回来 / 拉回来"（kind="home"），不标音


def key_slips(have, meds, bars):
    """调突然变了的地方（10-27）：[dict(kind, keys=按哪几个小节重判, ref=按什么高度判, at, end, back, jump), ...]
    起因：老师说《到主前》一段录音第 14 小节"交给我"的 6 唱低了，网站 100%。第 10–13 小节整体高了约 0.5 个半音（第 13 小节的 6
    唱 435 Hz），第 14 小节的 6 掉到 420 Hz（按全曲的"1"应唱 425 Hz）：同一个 6 前后差 0.6 个半音，4 → 6 的大三度只唱了 3 个半音；
    之后几小节一直偏低，被"连着几个小节都偏照样扣掉"当成心里的"1"变了。耳朵是和刚唱过的比，所以听着是第 14 小节低了。
    判法：前两小节、后三小节各自稳定，整体偏移一下子变了 SLIP_MIN–SLIP_MAX 个半音，变的那一步音程也错了、方向一样。
    前面偏的那一段（往前找到整体偏移和"变之前"差不到 SLIP_STEADY 的小节为止）不长于 SLIP_RUN 小节、也是一下子进去的，
    而且变完回到了进去之前的高度：是"偏了一段又回来了"（kind="back"），毛病在那一段，按变完的高度判；
    变之前已经比开头的调（前 8 小节，不过变之前那两小节）偏了 SLIP_HOME 以上、变完离开头更近：是"掉回来 / 拉回来"（kind="home"，10-27：
    那段录音按全曲的"1"算第 14 小节的 6 是准的，毛病是第 11–13 小节慢慢唱高了，第 14 小节掉回来还掉过了头），不标音，
    报告说全过程（level：偏的那段整体偏多少，over：掉过了头以后偏多少，都和全曲的"1"比、和曲线下面的小柱子一样；mark：图上写 Hz 的小节）；
    别的都是"从这里掉下去 / 升上去了"（kind="leave"），变完的第一小节按变之前的高度判。
    （哪边偏不拿全曲的中位数定：变低以后的小节比之前多，全曲中位数就落在低的那边，会说反；和开头的调比。）"""
    vals = [meds[k] for k in have]
    if len(vals) < 5:
        return []
    spread = lambda v: max(v) - min(v)
    out, i = [], 2
    while i <= len(have) - 3:
        before, after = float(np.median(vals[i - 2:i])), float(np.median(vals[i:i + 3]))
        jump = after - before
        prev = [x for x in bars[have[i - 1]] if not np.isnan(x["dev"])]
        cur = [x for x in bars[have[i]] if not np.isnan(x["dev"])]
        step = cur[0]["dev"] - prev[-1]["dev"] if prev and cur else 0.0
        if not (SLIP_MIN <= abs(jump) <= SLIP_MAX and spread(vals[i - 2:i]) <= SLIP_STEADY and spread(vals[i:i + 3]) <= SLIP_STEADY
                and abs(step) >= SLIP_STEP and np.sign(step) == np.sign(jump)):
            i += 1
            continue
        a = i - 2
        while a > 0 and abs(vals[a - 1] - before) <= SLIP_STEADY:
            a -= 1
        pre = float(np.median(vals[max(0, a - 2):a])) if a > 0 else None
        if pre is not None and i - a <= SLIP_RUN and abs(pre - after) <= SLIP_STEADY \
                and abs(float(np.median(vals[a:a + 2])) - pre) >= SLIP_MIN:
            out.append(dict(kind="back", keys=have[a:i], ref=after, at=have[a], end=have[i - 1], back=have[i], jump=before - after,
                            ev=slip_evidence([x for k in have[a:i] for x in bars[k]],
                                             [x for k in have[max(0, a - 2):a] + [have[i]] for x in bars[k]])))
        else:
            ev = slip_evidence(cur, prev + [x for x in bars[have[i - 2]] if not np.isnan(x["dev"])], step=(prev[-1], cur[0]))
            home = float(np.median(vals[:max(1, min(8, i - 2))]))          # 开头的调
            off = before - home
            if abs(off) > SLIP_HOME and abs(after - home) < abs(off):
                s = i                                                       # 偏的那段：往前找比开头偏 0.25 以上、同一个方向的小节
                while s > 0 and np.sign(vals[s - 1] - home) == np.sign(off) and abs(vals[s - 1] - home) >= 0.25:
                    s -= 1
                s = min(s, i - 1)
                e = i                                                       # 掉过了头的那段：往后找偏到另一边的小节
                while e < len(vals) and np.sign(vals[e] - home) == -np.sign(off) and abs(vals[e] - home) >= 0.1:
                    e += 1
                level = float(np.median(vals[s:i]))
                over = float(np.median(vals[i:e])) if e > i else 0.0
                out.append(dict(kind="home", keys=[], mark=[have[i]], ref=None, at=have[s], end=have[i - 1], back=have[i], jump=jump,
                                level=level, over=over if np.sign(over) == -np.sign(level) and abs(over) >= 0.25 else None, ev=ev))
            else:
                out.append(dict(kind="leave", keys=[have[i]], ref=before, at=have[i], end=have[i], back=None, jump=jump, ev=ev))
        i += 3
    return out


def slip_evidence(inside, outside, step=None):
    """说"调突然变了"时拿得出来的证据（10-27：曲线上的条按全曲的"1"画，变了以后的音可能正好压在条上，光说"低了 0.7"图上对不上）：
    同一个唱名在变之前（"又回来了"时也看回来的那一小节）唱过、变了以后又唱，两次各唱了多少 Hz，网页上点音对得上：
    ("same", (小节, 第几遍, 唱名, Hz), (小节, 第几遍, 唱名, Hz))，按先后排；
    没有同一个唱名，就说变的那一步（step=(前一个音, 这一个音)）该升（降）几个半音、唱成了几个：
    ("step", (小节, 第几遍, 唱名), (小节, 第几遍, 唱名), 该差几个半音, 唱的差几个半音)；都没有是 None"""
    sung = lambda ns: [x for x in ns if not np.isnan(x["dev"])]
    inside, outside = sung(inside), sung(outside)
    for x in inside:
        same = [y for y in outside if y["label"] == x["label"]]
        if same:
            y = min(same, key=lambda y: abs(y["t"] - x["t"]))
            return ("same",) + tuple((z["bar"], z["pas"], note_label(z["label"]), float(midi_to_hz(z["sung"])))
                                     for z in sorted([x, y], key=lambda z: z["t"]))
    if step:
        p, c = step
        return ("step", (p["bar"], p["pas"], note_label(p["label"])), (c["bar"], c["pas"], note_label(c["label"])),
                float(c["target"] - p["target"]), float(c["sung"] - p["sung"]))
    return None


def slip_text(s):
    """报告里的一句（report_en、summary.metrics 按这个格式认）。说"比前面""比前后"：比的是旁边几小节，不是曲线上的条（条按全曲的
    "1"画）；后面跟着网页上点音对得上的频率（slip_evidence）"""
    where = lambda b, p: f"第 {b} 小节" + (f"（第{p}遍）" if p > 1 else "")
    how = f"一下子比{'前面' if s['kind'] == 'leave' else '前后'}{'高' if s['jump'] > 0 else '低'}了约 {abs(s['jump']):.2f} 个半音"
    if s["kind"] == "home":                                  # 掉回来 / 拉回来：说全过程
        seg = (f"第 {s['at'][0]}–{s['end'][0]} 小节" if s["at"] != s["end"] else f"第 {s['end'][0]} 小节") \
            + (f"（第{s['at'][1]}遍）" if s["at"][1] > 1 else "")
        way = "掉" if s["jump"] < 0 else "升"
        # 写明和谁比（10-28 你问"第 14 小节比谁掉了 0.7"）：jump = 这一小节起三小节的中位数 − 前两小节的中位数（见 key_slips）
        t = (f"{seg}唱{'高' if s['level'] > 0 else '低'}了约 {abs(s['level']):.2f} 个半音，"
             f"第 {s['back'][0]} 小节起一下子比前两小节{'低' if s['jump'] < 0 else '高'}了约 {abs(s['jump']):.2f} 个半音")
        t += (f"，{way}过了头，之后几小节偏{'低' if s['over'] < 0 else '高'}约 {abs(s['over']):.2f}" if s["over"] is not None
              else "，回到了原来的调")
    elif s["kind"] == "leave":
        t = f"{where(*s['at'])}起{how}"
    else:
        t = f"第 {s['at'][0]}–{s['end'][0]} 小节" + (f"（第{s['at'][1]}遍）" if s["at"][1] > 1 else "") \
            + f"{how}，第 {s['back'][0]} 小节又回来了"
    ev = s.get("ev")
    if ev and ev[0] == "same":
        t += "：" + "，".join(f"{where(b, p)}的 {lab} 唱 {hz:.0f} Hz" for b, p, lab, hz in ev[1:])
    elif ev and ev[0] == "step":
        (b1, p1, l1), (b2, p2, l2), want, got = ev[1:]
        way = lambda v: "升" if v > 0 else "降"
        t += f"：从{where(b1, p1)}的 {l1} 到{where(b2, p2)}的 {l2} 应该{way(want)} {abs(want):.0f} 个半音，唱成了{way(got)} {abs(got):.2f} 个"
    return t


def analyze(notes, key, bpb, accomp=False):
    for n in notes:
        n["target"] = key + n["rel"]
        n["dev"] = n["sung"] - n["target"]
        # 有伴奏：唱偏了 2 个半音以上、又和伴奏此刻弹的音一样的，多半是伴奏漏进来的，当作没测到
        # （不论八度：漏进来的常是伴奏低八度弹的同一个音）
        if accomp and not np.isnan(n["dev"]) and abs(n["dev"]) > 2 and not np.isnan(n.get("acc", np.nan))                 and abs(((n["sung"] - n["acc"] + 6) % 12) - 6) <= 0.8:
            n["sung"] = n["dev"] = np.nan
    ts = np.array([n["t"] for n in notes])
    ds = np.array([n["dev"] for n in notes])
    bad = []
    for i, n in enumerate(notes):
        if np.isnan(n["dev"]):
            continue
        sel = (np.abs(ts - n["t"]) <= 3) & ~np.isnan(ds)
        sel[i] = False
        if sel.sum() >= 3 and looks_like_error(n["dev"] - np.median(ds[sel]), n, accomp):
            bad.append(i)
    for i in bad:
        notes[i]["sung"] = notes[i]["dev"] = np.nan
    # 每个小节（区分第几遍）的整体偏移 = 该小节各音偏差的中位数
    bars = {}
    for n in notes:
        bars.setdefault((n["bar"], n["pas"]), []).append(n)
    bar_rows, kept = [], {}
    for (b, p), ns in bars.items():
        devs = [x["dev"] for x in ns if not np.isnan(x["dev"])]
        off = float(np.median(devs)) if devs else np.nan
        # 和本小节其他音差得离谱（超过半个八度）的，多半是测错了，当作没测到（有伴奏时只有八度错才算测错）
        for x in ns:
            if not np.isnan(x["dev"]) and looks_like_error(x["dev"] - off, x, accomp):
                x["sung"] = x["dev"] = np.nan
        devs = [x["dev"] for x in ns if not np.isnan(x["dev"])]
        off = float(np.median(devs)) if devs else np.nan
        kept[(b, p)] = devs
        t0 = min((x["t"] for x in ns if not np.isnan(x["t"])), default=np.nan)
        bar_rows.append(dict(bar=b, pas=p, offset=off, t=t0, n=len(devs)))
    # 每个音唱没唱准：扣掉附近的整体偏移再看（10-26）——这一小节和前后各一小节（按唱的先后；开头、结尾取最前、最后三个小节）
    # 各自的整体偏移，取中间那个。以前只扣这一小节自己的：小节里音少时，唱错的音把"整体偏移"拉过去——《我心快乐》第 12 小节
    # "5 5 3"两个 5 唱低了 1.8 个半音，整体偏移算成 −1.8，准的 3 反倒成了"偏高 1.8"，评语也说成 3 唱高了；
    # 只有一个音的小节永远算唱准，两个音的小节错误各摊一半。按小节取中间、不按音：音多的小节不会压过两边音少的小节。
    # 连着两个小节以上都偏（慢慢跑调、心里的"1"变了）照样扣掉，不算唱错音；只有一个小节偏，就是这几个音唱错了
    have = [k for k in bars if kept[k]]
    meds = {k: float(np.median(kept[k])) for k in have}
    for k in bars:
        for x in bars[k]:
            x["interval_err"] = np.nan
    for i, k in enumerate(have):
        j = min(max(0, i - 1), max(0, len(have) - 3))
        ref = float(np.median([meds[kk] for kk in have[j:j + 3]]))
        for x in bars[k]:
            x["interval_err"] = x["dev"] - ref
    # 调突然变了（10-27）：上面"连着几个小节都偏照样扣掉"会把突然掉下来、之后一直没回来的那一下也吞掉（见 key_slips）
    # 这几个音另外记下来（notes.csv 的"调突然变了"），曲线上另画虚线框（照旁边几小节的调该唱到的高度）。
    # 10-28 起不再按旁边的调重判（以前三小节一起高了，唱准扣 3 分、唱稳又扣 5 分，同一件事扣两次）："扣掉附近整体偏移后"照常
    # 和附近三小节（也就是这一段自己）比，段里真唱错的音照样算唱准；整段一起偏的那一下只扣唱稳。和旁边几小节比偏了多少另存（slip_err）
    analyze.slips = key_slips(have, meds, bars)
    for n in notes:
        n["slip"] = ""
    for s in analyze.slips:
        for k in s["keys"]:
            for x in bars[k]:
                x["slip_err"] = x["dev"] - s["ref"]
                if not np.isnan(x["dev"]):
                    x["slip"] = "比前面" if s["kind"] == "leave" else "比前后"
        for k in s.get("mark", []):                          # 掉回来 / 拉回来：音不重判，只记下来（图上写同一个唱名前后的 Hz）
            for x in bars[k]:
                if not np.isnan(x["dev"]):
                    x["slip"] = "回原调"
    # 速度：音的开始时间对拍子位置做直线拟合。整首唱了几遍时每一遍各自去掉平均、合起来拟合（10-27：几遍之间的间奏不算进速度）
    ok = [n for n in notes if not np.isnan(n["t"])]
    blk = np.array([n.get("blk", 0) for n in ok])
    x, y = np.array([n["beat"] for n in ok], float), np.array([n["t"] for n in ok], float)
    for k in set(blk.tolist()):
        x[blk == k] -= x[blk == k].mean()
        y[blk == k] -= y[blk == k].mean()
    sec_per_beat = float(np.sum(x * y) / np.sum(x * x))
    bpm = 60.0 / sec_per_beat
    return bar_rows, bpm


def section_name(row, has_repeat, first_rep_bar, last_rep_bar):
    if not has_repeat:
        return "全曲"
    if row["bar"] < first_rep_bar:
        return "反复之前"
    if row["bar"] > last_rep_bar:
        return "反复之后"
    return f"反复第{row['pas']}遍"


def note_label(lab):
    """5_ -> 低5，1' -> 高1，方便在表格里看"""
    if lab is None:
        return "0"
    low, high = lab.count("_"), lab.count("'")
    return ("低" * low) + ("高" * high) + (lab[:2] if lab[0] in "#b" else lab[0])   # 10-27 以前 #4 只写成"#"


# ---------------------------------------------------------------- 画图
FONT_FILES = (r"C:\Windows\Fonts\msyh.ttc",                          # Windows：微软雅黑
              "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",       # Debian：文泉驿微米黑
              "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")


def cjk_font(size=12):
    """能显示中文的字体；找不到就返回 None（图上改用英文标签）"""
    for p in FONT_FILES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                pass
    return None


def draw_contour(t, f0, prob, thr, key, notes, bar_rows, a, b, out, ylo, yhi, full=None):
    # 网页上一张图大约按原大小显示，所以字用 20 像素；只标唱名、小节号，不标字母音名和秒数（看不懂，也用不上）
    # 放大过一次（2026-10-14）：每秒 150 像素、每个半音 30 像素、字 27 像素，一张图 7 秒约 1200 像素宽
    pps, PX, LM, BOT, TOP = 150, 30, 125, 20, 64
    # 每张图一样宽（最后一段不够长也画满 full 秒的宽度）：网页上按同一比例缩放，字的大小才一致
    W, H = int(max(b - a, full or 0) * pps), int((yhi - ylo) * PX)
    img = Image.new("RGB", (W + LM + 12, H + BOT + TOP), "white")
    d = ImageDraw.Draw(img)
    font, small = cjk_font(27), cjk_font(21)
    zh = font is not None
    Y = lambda m: TOP + H - (m - ylo) * PX
    X = lambda s: LM + int((s - a) * pps)
    # 半音细线（灰）
    for m in range(int(np.floor(ylo)), int(np.ceil(yhi)) + 1):
        d.line([(LM, Y(m)), (LM + W, Y(m))], fill=(236, 236, 236), width=1)
    # 简谱唱名线（蓝），以你唱的"1"为准
    if key is not None:
        for octv in range(-3, 4):
            for deg, st in DEG.items():
                m = key + st + 12 * octv
                if ylo <= m <= yhi:
                    d.line([(LM, Y(m)), (LM + W, Y(m))], fill=(150, 150, 255), width=2)
                    nm, _ = midi_name(m)
                    if zh:
                        lab = {-2: "倍低", -1: "低", 0: "", 1: "高", 2: "倍高"}.get(octv, "") + deg
                    else:
                        lab = deg + {-2: "__", -1: "_", 0: "", 1: "'", 2: "''"}.get(octv, "")
                    d.text((8, Y(m) - 16 if zh else Y(m) - 6), lab if zh else f"{lab} ({nm})", fill=(0, 0, 170), font=font)
    else:
        for m in range(int(np.ceil(ylo)), int(np.floor(yhi)) + 1):
            d.text((2, Y(m) - 6), midi_name(m)[0], fill=(120, 120, 120))
    if not zh:                                    # 没有中文字体时（命令行用）照旧标秒数
        s = np.ceil(a * 2) / 2
        while s < b:
            d.line([(X(s), TOP), (X(s), TOP + H)], fill=(255, 205, 205) if s % 1 else (255, 150, 150))
            d.text((X(s) + 2, TOP + H - 12), f"{s:g}s", fill="black")
            s += 0.5
    # 小节号。网页上几张图横着接成一整条（app.py 的 curve_strip，每张切掉左边标签区和右边空白）：
    # 小节线落在上一张图末尾时，它的字会被切掉一半，所以这张图开头也把字画出来（只画字、画在同一个时间位置），两边拼起来正好完整
    for r in bar_rows or []:
        if zh and not np.isnan(r["t"]) and a - 1.0 <= r["t"] < a:
            d.text((X(r["t"]) + 5, 2), f"第{r['bar']}小节", fill=(0, 120, 0), font=font)
            if r["pas"] == 2:
                d.text((X(r["t"]) + 5, 34), "第2遍", fill=(0, 120, 0), font=small)
        if not np.isnan(r["t"]) and a <= r["t"] < b:
            d.line([(X(r["t"]), 4), (X(r["t"]), TOP + H)], fill=(0, 160, 0), width=3)
            if zh:
                d.text((X(r["t"]) + 5, 2), f"第{r['bar']}小节", fill=(0, 120, 0), font=font)
                if r["pas"] == 2:
                    d.text((X(r["t"]) + 5, 34), "第2遍", fill=(0, 120, 0), font=small)
            else:
                d.text((X(r["t"]) + 3, 2), f"bar{r['bar']}" + ("(2)" if r["pas"] == 2 else ""), fill=(0, 120, 0))
    # 谱子应唱的音（红线）
    for n in notes or []:
        if np.isnan(n.get("t", np.nan)):
            continue
        t0, t1 = n["t"], n.get("t_end", n["t"]) + GRID_T
        if t1 < a or t0 > b:
            continue
        y = Y(n["target"])
        d.line([(max(X(t0), LM), y), (min(X(t1), LM + W), y)], fill=(230, 40, 40), width=7)
    # 你唱的音高（黑点）
    m = hz_to_midi(np.where(np.isnan(f0), 1.0, f0))
    for i in range(int(a / HOP_T), min(int(b / HOP_T), len(m))):
        if np.isnan(f0[i]) or prob[i] < thr or not (ylo <= m[i] <= yhi):
            continue
        x, y = X(t[i]), Y(m[i])
        d.ellipse([x - 3, y - 3, x + 3, y + 3], fill="black")
    img.save(out)


def write_curve(out, t, f0, prob, thr, key, notes, ylo, yhi):
    """音高曲线的数据 curve.json（网站上由浏览器画图，格式见 网站/curve_data.py）。
    用的就是画图那一刻的音高（有伴奏时已去掉钢琴残渣，指定了 --start/--end 时段外已去掉）和每个音准确的起止时间"""
    sys.path.insert(0, os.path.join(HERE, "网站"))
    try:
        import curve_data
    except ImportError:                                        # 单独拷走用的时候没有 网站/ 文件夹：不写
        return
    rows = []
    for n in notes or []:
        if np.isnan(n.get("t", np.nan)):
            continue
        rows.append([float(n["t"]), float(n.get("t_end", n["t"])) + GRID_T, float(n["target"]), int(n["bar"]), int(n["pas"]),
                     note_label(n["label"]), n.get("interval_err", np.nan), n.get("dev", np.nan),
                     None, curve_data.SLIP.get(n.get("slip", ""), 0), n.get("slip_err", np.nan)])
    data = curve_data.pack(t, f0, prob, rows, key=key, thr=thr, ylo=float(ylo), yhi=float(yhi))
    if data:
        data["src"] = "analyze"                                 # 分析程序写的（音的起止时间是准的），打开页面时不会被重算覆盖
        curve_data.save(out, data)


def draw_spectrogram(y, a, b, out, lo_note="E2", n_oct=3, key=None):
    """频谱图：适合合唱、有伴奏的录音。最下面那条亮线一般是基音"""
    fmin = librosa.note_to_hz(lo_note)
    nb = 36 * n_oct
    C = np.abs(librosa.cqt(y[int(a * SR):int(b * SR)], sr=SR, hop_length=256,
                           fmin=fmin, n_bins=nb, bins_per_octave=36))
    D = librosa.amplitude_to_db(C, ref=np.max)
    pps, H, LM = 60, 4, 70
    W = max(1, int((b - a) * pps))
    D = D[:, np.linspace(0, D.shape[1] - 1, W).astype(int)]
    v = np.clip((D + 50) / 50, 0, 1)
    rgb = np.stack([v * 255, v ** 1.8 * 230, v ** 4 * 120], -1).astype(np.uint8)[::-1]
    rgb = np.repeat(rgb, H, axis=0)
    img = Image.new("RGB", (W + LM, nb * H + 20), "black")
    img.paste(Image.fromarray(rgb), (LM, 0))
    d = ImageDraw.Draw(img)
    lo = int(round(float(hz_to_midi(fmin))))
    for mi in range(lo, lo + 12 * n_oct):
        yy = nb * H - ((mi - lo) * 3 + 1) * H - H // 2
        nm = midi_name(mi)[0]
        rel = None if key is None else int(round(mi - key)) % 12
        if key is not None and rel in DEG_INV:
            d.line([(LM, yy), (LM + W, yy)], fill=(0, 120, 140))
            d.text((2, yy - 6), f"{DEG_INV[rel]} {nm}", fill=(0, 255, 255))
        elif key is None and "#" not in nm:
            d.line([(LM, yy), (LM + W, yy)], fill=(0, 90, 110))
            d.text((2, yy - 6), nm, fill=(0, 255, 255))
    for s in range(int(np.ceil(a)), int(b)):
        x = LM + int((s - a) * pps)
        d.line([(x, nb * H), (x, nb * H + 6)], fill="white")
        d.text((x - 6, nb * H + 6), str(s), fill="white")
    img.save(out)


# ---------------------------------------------------------------- 报告
def fmt_dev(x):
    return "—" if np.isnan(x) else f"{x:+.1f}"


def fmt_dev2(x):
    """notes.csv 里的偏差两位小数（10-28：音准扣分的门槛是 0.55，一位小数分不出 0.50 和 0.54）；网页上照样显示一位"""
    return "—" if np.isnan(x) else f"{x:+.2f}"


def pitch_sections(out, key, notes, bar_rows):
    """报告的一、二、三节（markdown 的行）。out：结果文件夹（第三节读这次刚写的 notes.csv、curve.json）。
    10-28 拆出来：网站/重算_20261028.py 只重算偏差、不重新对齐时也用它重写这三节"""
    L = []
    rep_bars = [r["bar"] for r in bar_rows if r["pas"] == 2]
    has_rep = bool(rep_bars)
    fr, lr = (min(rep_bars), max(rep_bars)) if has_rep else (0, 0)
    whole = has_rep and fr == min(r["bar"] for r in bar_rows) and lr == max(r["bar"] for r in bar_rows)   # 整首唱了几遍（10-27）：段落叫"第几遍"，不叫"反复第几遍"
    sections = {}
    for r in bar_rows:
        sections.setdefault(f"第{r['pas']}遍" if whole else section_name(r, has_rep, fr, lr), []).append(r)
    base = [r["offset"] for r in bar_rows if r["bar"] <= 8 and r["pas"] == 1 and not np.isnan(r["offset"])]
    base = float(np.median(base)) if base else 0.0

    L.append("## 一、有没有跑调（各段整体偏移）\n")
    L.append("以开头几个小节为基准（0），看后面各段整体升高还是降低。超过 ±0.70 个半音就算跑调了。\n")
    L.append("| 段落 | 整体偏移（半音） | 这一段的\"1\" |")
    L.append("|---|---|---|")
    for name, rows in sections.items():
        offs = [r["offset"] for r in rows if not np.isnan(r["offset"])]
        if not offs:
            continue
        o = float(np.median(offs)) - base
        k = key + base + o
        flag = " ⚠️" if abs(o) > 0.7 else ""
        L.append(f"| {name} | {o:+.2f}{flag} | {float(midi_to_hz(k)):.0f} Hz（{midi_name(k)[0]}） |")
    L.append("")
    for s in getattr(analyze, "slips", []):                  # 调突然变了（10-27，key_slips）
        L.append(f"**调突然变了：** {slip_text(s)} ⚠️\n")

    if has_rep:
        last1 = [r for r in bar_rows if r["bar"] == lr and r["pas"] == 1]
        first2 = [r for r in bar_rows if r["bar"] == fr and r["pas"] == 2]
        first1 = [r for r in bar_rows if r["bar"] == fr and r["pas"] == 1]
        if first1 and first2 and not np.isnan(first2[0]["offset"]):
            jump = first2[0]["offset"] - first1[0]["offset"]
            verdict = "，回得很准 ✓" if abs(jump) <= 0.5 else '，没有回到原来的"1" ⚠️'
            updown = "高" if jump > 0 else "低"
            L.append(f"**回到反复开头（第 {fr} 小节）时：** 第二遍比第一遍 "
                     f"{updown}了 {abs(jump):.2f} 个半音{verdict}\n")

    L.append("## 二、每个小节的整体偏移\n")
    # 每小节整体偏移和全曲的"1"比，算法和曲线下面的小柱子一样（网站/curve_data.bar_offsets：各音偏差先取两位小数，取中位数，四舍五入）。
    # 10-28 以前减了开头的调（"相对开头"），和小柱子差一个常数（《到主前》第 13 小节表上 +0.5、柱子 +0.7），你定的统一成小柱子的
    # 最后一列"比上一小节"（10-28 你要的 d 列）：这一小节比上一个唱了的小节高低多少，"调突然变了"就是这一列里一下子跳了一大步
    # 表头分两行（10-28 你定的：只占表头的高度），两列都写单位
    L.append("| 小节 | 第几遍 | 开始时间 | 整体偏移<br>（半音，和全曲的“1”比） | 比上一小节<br>（半音） |")
    L.append("|---|---|---|---|---|")
    prev = np.nan
    devs = {}
    for n in notes:
        if not np.isnan(n["dev"]):
            devs.setdefault((n["bar"], n["pas"]), []).append(round(float(n["dev"]), 2))   # 10-28 起两位小数
    for r in sorted(bar_rows, key=lambda r: (r["t"] if not np.isnan(r["t"]) else 1e9)):
        v = devs.get((r["bar"], r["pas"]))
        o = float(np.floor(np.median(v) * 100 + 0.5) / 100) if v else np.nan
        flag = " ⚠️" if not np.isnan(o) and abs(o) > 0.7 else ""
        d = round(o - prev, 2) if not (np.isnan(o) or np.isnan(prev)) else np.nan
        dflag = " ⚠️" if not np.isnan(d) and abs(d) >= SLIP_MIN else ""
        L.append(f"| {r['bar']} | {r['pas']} | {r['t']:.1f}s | {fmt_dev2(o)}{flag} | {fmt_dev2(d)}{dflag} |")
        prev = o if not np.isnan(o) else prev
    L.append("")

    L.append("## 三、音程有问题的音\n")
    L += interval_lines(out, notes)
    return L


def interval_lines(out, notes):
    """第三节"音程有问题的音"：网站的 summary.interval_md（10-28：和"唱准"扣分里"唱偏的音"、谱子上的黄 / 红是同一批音）。
    单独拷走、没有 网站/ 文件夹时，照同样的门槛（0.55 个半音）自己列，不去掉太短的音"""
    sys.path.insert(0, os.path.join(HERE, "网站"))
    try:
        import summary
        return summary.interval_md(out)
    except ImportError:
        pass
    L = ["把附近（这一小节和前后各一小节）的整体偏移扣掉以后，仍然比该唱的音高/低 0.55 个半音以上的音。"
         "这类错误说明这个音和前后音的距离没唱对（不是整体跑调）。\n"]
    bad = [n for n in notes if not np.isnan(n.get("interval_err", np.nan)) and abs(n["interval_err"]) >= 0.55]
    if bad:
        L.append("| 时间 | 小节 | 第几遍 | 谱子上的音 | 偏差（半音） | 唱的频率 |")
        L.append("|---|---|---|---|---|---|")
        for n in bad:
            L.append(f"| {n['t']:.1f}s | {n['bar']} | {n['pas']} | {note_label(n['label'])} | "
                     f"{'偏高' if n['interval_err'] > 0 else '偏低'} {abs(n['interval_err']):.2f} | "
                     f"{float(midi_to_hz(n['sung'])):.0f} Hz |")
    else:
        L.append("没有发现明显的音程错误 ✓")
    L.append("")
    miss = [n for n in notes if np.isnan(n["sung"])]
    if miss:
        L.append(f"另有 {len(miss)} 个音没有测到（可能唱得太轻、被杂音盖住，或者漏唱了）。\n")
    return L


def write_notes_csv(out, notes, accomp):
    """notes.csv：每个音一行（偏差两位小数）。10-28 拆出来：网站/重算_20261028.py 重算偏差后也用它写"""
    with open(os.path.join(out, "notes.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["小节", "第几遍", "谱子上的音", "开始时间(秒)", "应唱(Hz)", "实唱(Hz)",
                    "偏差(半音)", "扣掉小节整体偏移后(半音)"] + (["伴奏此刻(Hz)", "备注"] if accomp else []) + ["调突然变了", "比旁边几小节(半音)"])
        for n in notes:
            w.writerow([n["bar"], n["pas"], note_label(n["label"]),
                        "" if np.isnan(n["t"]) else f"{n['t']:.2f}",
                        f"{float(midi_to_hz(n['target'])):.1f}",
                        "" if np.isnan(n["sung"]) else f"{float(midi_to_hz(n['sung'])):.1f}",
                        fmt_dev2(n["dev"]), fmt_dev2(n.get("interval_err", np.nan))]
                       + ([("" if np.isnan(n.get("acc", np.nan)) else f"{float(midi_to_hz(n['acc'])):.1f}"),
                           "伴奏同音" if n.get("unison") else ""] if accomp else [])
                       + [n.get("slip", ""), "" if np.isnan(n.get("slip_err", np.nan)) else f"{n['slip_err']:+.2f}"])


def write_report(out_md, audio, title, key, bpm, notes, bar_rows, measures, args, dur):
    L = []
    nm, c = midi_name(key)
    L.append(f"# 音准分析报告：{os.path.basename(audio)}\n")
    L.append(f"- 录音长度：{dur:.1f} 秒")
    L.append(f"- 对照谱子：{title}")
    L.append(f"- 你唱的\"1\"（全曲平均）：**{float(midi_to_hz(key)):.1f} Hz**，"
             f"约等于 **{nm}**（偏 {c:+.0f} 音分）")
    L.append(f"- 速度：约 **每分钟 {bpm:.0f} 拍**")
    hp_txt = f"开（{args.highpass:g} Hz 以下滤掉）" if args.highpass > 0 else "关"
    if getattr(args, "noise_ratio", None) is not None:
        hp_txt += f"，自动判断：录音中有低频杂音的时间约占 {args.noise_ratio * 100:.0f}%"
    L.append(f"- 低频滤波：{hp_txt}")
    uni = sum(1 for n in notes if n.get("unison"))
    if getattr(args, "accomp", None):
        L.append(f"- 伴奏：有（人声分离后分析，按伴奏的拍子计时）" + (f"；有 {uni} 个音钢琴和所唱的是同一个音，人声分不出来，没法单独评判（谱上标成蓝灰色，不算“没测到”）" if uni else ""))
    L.append("")
    L.append("说明：偏差单位是\"半音\"。+1.00 = 高了一个半音，-2.00 = 低了一个全音。"
             "表里 \"低5\" 就是谱子上的 5̣（下加点）。\n")

    L += pitch_sections(os.path.dirname(os.path.abspath(out_md)), key, notes, bar_rows)

    if measures:
        L.append("## 四、指定时间段的测量\n")
        L.append("| 时间段 | 频率 | 音名 | 简谱（以你的\"1\"为准） |")
        L.append("|---|---|---|---|")
        for (a, b, hz) in measures:
            if np.isnan(hz):
                L.append(f"| {a}-{b}s | 测不到 | | |")
                continue
            m = float(hz_to_midi(hz))
            nm, c = midi_name(m)
            rel = int(round(m - key)) if key is not None else None
            deg = ""
            if rel is not None and rel % 12 in DEG_INV:
                octv = rel // 12
                deg = DEG_INV[rel % 12] + {-2: "（低两个八度）", -1: "（低八度）", 0: "", 1: "（高八度）"}.get(octv, "")
            L.append(f"| {a}-{b}s | {hz:.1f} Hz | {nm}（{c:+.0f}音分） | {deg} |")
        L.append("")

    L.append("## 图\n")
    L.append("音高曲线的数据在同一个文件夹的 curve.json 里，网站上由浏览器画成曲线图；"
             "命令行加 --png 时，同一个文件夹里还有 contour_*.png：黑点是你唱的，红线是谱子应该唱的（按你的\"1\"换算），"
             "蓝线是简谱唱名线，绿线是小节开头。\n")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    return "\n".join(L)


def measure_ranges(t, f0, prob, thr, ranges):
    res = []
    for r in ranges:
        a, b = (float(x) for x in r.split("-"))
        s = (t >= a) & (t < b) & (~np.isnan(f0)) & (prob >= thr)
        res.append((a, b, float(np.median(f0[s])) if s.any() else np.nan))
    return res


# ---------------------------------------------------------------- 主程序
def main():
    ap = argparse.ArgumentParser(description="唱歌音准分析")
    ap.add_argument("audio", help="录音文件（m4a / mp3 / wav 都可以）")
    ap.add_argument("--score", default=os.path.join(HERE, "练习曲一.score.txt"), help="谱子文件")
    ap.add_argument("--no-score", action="store_true", help="不对照谱子，只画音高曲线")
    ap.add_argument("--key", help='指定"1"的音高，例如 F3、A#2、174.6；不写就自动判断')
    ap.add_argument("--out", help="结果放在哪个文件夹（默认：录音旁边的 分析结果/录音名/）")
    ap.add_argument("--highpass", default="230",
                    help="滤掉低于这个频率的杂音，0 = 不滤，auto = 有杂音才滤（默认 230）")
    ap.add_argument("--fmin", type=float, default=60, help="最低可能的音（Hz），默认 60")
    ap.add_argument("--fmax", type=float, default=900, help="最高可能的音（Hz），默认 900")
    ap.add_argument("--thr", type=float, default=0.02, help="人声置信度门槛，默认 0.02")
    ap.add_argument("--measure", nargs="*", default=[], help="测量指定时间段，例如 3.4-3.7 10-10.5")
    ap.add_argument("--spectrogram", action="store_true", help="另外画频谱图（合唱、有伴奏时有用）")
    ap.add_argument("--png", action="store_true",
                    help="另外画 7 秒一张的音高曲线 PNG（网站不用：网站由浏览器按 curve.json 现场画）")
    ap.add_argument("--chunk", type=float, default=7, help="每张曲线图包含多少秒，默认 7（网页上按原大小显示，字看得清）")
    ap.add_argument("--band", type=float, default=BAND,
                    help="对齐时允许偏离匀速估算位置的秒数，默认 3；中途有长停顿时可调大，0 = 不限制")
    ap.add_argument("--start", type=float, help="从第几秒开始分析（跳过开头不是唱谱的部分）")
    ap.add_argument("--end", type=float, help="分析到第几秒为止")
    ap.add_argument("--skip-speech", action="store_true", help="开头的报幕、念白（说话）不算（示范的原声，11-09）")
    ap.add_argument("--pass-starts", help="整首唱了几遍时，各遍从第几秒开始（逗号隔开；示范的原声按歌词认出来，11-09）")
    ap.add_argument("--ffmpeg", help="ffmpeg.exe 的路径（找不到 ffmpeg 时用）")
    ap.add_argument("--accomp", help="分离出来的伴奏文件：有伴奏时按伴奏的拍子计时（歌声文件作为 audio 传入）")
    ap.add_argument("--no-vibrato", action="store_true", help="颤音不换成 RMVPE 测的中心（默认换，见 vibrato_fix）")
    args = ap.parse_args()

    audio = os.path.abspath(args.audio)
    if not os.path.exists(audio):
        sys.exit(f"找不到录音文件：{audio}")
    stem = os.path.splitext(os.path.basename(audio))[0]
    out = args.out or os.path.join(os.path.dirname(audio), "分析结果", stem)
    os.makedirs(out, exist_ok=True)
    ffmpeg = find_ffmpeg(args.ffmpeg)

    args.highpass, args.noise_ratio = decide_highpass(args.highpass, audio, ffmpeg)
    print(f"[1/5] 读取录音：{audio}（低频滤波：{args.highpass:g} Hz）")
    y = load_audio(audio, ffmpeg, args.highpass, out)
    dur = len(y) / SR
    cache = os.path.join(out, "_pitch_cache.npz")
    sig = np.array([os.path.getmtime(audio), os.path.getsize(audio), args.highpass, args.fmin, args.fmax])
    t = None
    if os.path.exists(cache):
        z = np.load(cache)
        if z["sig"].shape == sig.shape and np.allclose(z["sig"], sig):
            t, f0, prob = z["t"], z["f0"], z["prob"]
            print("[2/5] 使用上次测好的音高（缓存）")
    if t is None:
        print(f"[2/5] 测量音高（{dur:.0f} 秒的录音，大约需要 {max(10, dur):.0f} 秒）……")
        t, f0, prob = track_pitch(y, args.fmin, args.fmax)
        np.savez_compressed(cache, t=t, f0=f0, prob=prob, sig=sig)
    if args.start is not None or args.end is not None:     # 只分析指定时间段
        s0 = args.start if args.start is not None else 0
        s1 = args.end if args.end is not None else dur
        outside = (t < s0) | (t > s1)
        f0 = np.where(outside, np.nan, f0)
    if args.skip_speech:                                     # 示范的原声（11-09）：开头报幕、念白不算，不然从说话的地方对谱子
        s = speech_intro_end(t, f0)
        if s is not None:
            print(f"开头到 {s:.1f} 秒像是说话（报幕、念白），不算")
            f0 = np.where(t < s - 0.05, np.nan, f0)
        with open(os.path.join(out, "sing_start.json"), "w", encoding="utf-8") as fh:   # 网站判断唱了几遍时从这里算起
            json.dump({"speech_until": s}, fh)

    with open(os.path.join(out, "pitch.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["时间(秒)", "频率(Hz)", "音名", "置信度"])
        for ti, fi, pi in zip(t, f0, prob):
            if not np.isnan(fi):
                w.writerow([f"{ti:.3f}", f"{fi:.1f}", midi_name(hz_to_midi(fi))[0], f"{pi:.3f}"])

    fixed_key = parse_key(args.key) if args.key else None
    notes, bar_rows, key, bpm, title = None, None, fixed_key, None, "（未对照谱子）"
    if not args.no_score:
        print(f"[3/5] 和谱子对齐：{args.score}")
        if os.path.exists(os.path.join(out, "align.json")):  # 上次清唱对齐选的（score_fit 看它），这次重新定
            os.remove(os.path.join(out, "align.json"))
        title, bpb, expanded = parse_score(args.score, keep_mute=bool(args.accomp))
        units, ubeats, total_beats, notes = build_expected(expanded)
        passes = score_passes(args.score)                    # 整首唱了几遍（10-27）：一遍一遍地对
        for i, n in enumerate(notes):
            n["blk"] = i * passes // len(notes)
        if passes > 1:
            print(f"整首唱了 {passes} 遍：一遍一遍地对，每一遍从谱子第 1 小节起")
        bt, bm = observed_grid(t, f0, prob, args.thr)
        if np.sum(~np.isnan(bm)) < 20:
            sys.exit("录音里几乎测不到歌声，无法分析。")
        if args.accomp:                                      # 有伴奏：钢琴定时间，人声定音高
            # 分离出的人声里，歌声没进来之前常有很轻的钢琴残渣（比歌声低 30 dB 以上），也能测出"音高"，
            # 会把"歌声从哪一拍进"带偏：比最响处低 26 dB 以上的帧不算
            rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=HOP)[0][:len(f0)]
            gate = 0.05 * np.percentile(rms, 95)
            f0 = np.where(rms < gate, np.nan, f0) if len(rms) == len(f0) else f0
            bt, bm = observed_grid(t, f0, prob, args.thr)
            ya = load_audio(os.path.abspath(args.accomp), ffmpeg, 0, out)
            beats, abpm = track_beats(ya, float(score_meta(args.score).get("tempo") or 0))
            key, infos = align_beats_passes(bt, bm, notes, total_beats, fixed_key, beats, bpb, passes)
            with open(os.path.join(out, "beats.json"), "w", encoding="utf-8") as fh:   # 网页上不唱的小节（前奏等）按它定位（几遍时按第一遍）
                json.dump(dict(infos[0], total_beats=float(total_beats / passes), pass_starts=[i["start_beat"] for i in infos if i]), fh)
            # 伴奏此刻弹的音（判断人声里的异常音是不是伴奏漏进来的）
            ta, f0a, pa = accomp_pitch(ya, notes, args.fmin, args.fmax)
            ma = hz_to_midi(np.where(np.isnan(f0a), 1.0, f0a))
            oka = (~np.isnan(f0a)) & (pa >= args.thr)
            for n in notes:
                if np.isnan(n["t"]):
                    continue
                sel = oka & (ta >= n["t"]) & (ta <= n.get("t_end", n["t"]) + 0.05)
                n["acc"] = float(np.median(ma[sel])) if sel.sum() >= 3 else np.nan
        else:
            segs = split_passes(bt, bm, passes)
            if args.pass_starts:                             # 各遍从第几秒开始是知道的（示范的原声按歌词认出来，11-09）：照它切，不按停顿猜
                ts = [float(x) for x in args.pass_starts.split(",")]
                if len(ts) == passes:
                    cut = [int(np.searchsorted(bt, x - 0.3)) for x in ts] + [len(bm)]
                    segs = []
                    for p in range(passes):                  # 每一遍只到最后一段真唱的声音（0.3 秒以上）：后面的间奏不算进这一遍，不然最后几小节被拉长去填间奏
                        lo, hi = cut[p], max(cut[p] + 1, cut[p + 1])
                        v = np.where(~np.isnan(bm[lo:hi]))[0]
                        end, run = hi, []
                        for i in v:
                            if run and i != run[-1] + 1:
                                if bt[lo + run[-1]] - bt[lo + run[0]] >= 0.3:
                                    end = lo + run[-1] + 1
                                run = []
                            run.append(i)
                        if run and bt[lo + run[-1]] - bt[lo + run[0]] >= 0.3:
                            end = lo + run[-1] + 1
                        segs.append((lo, max(lo + 1, min(hi, end))))
                    print("各遍从 " + "、".join(f"{x:.1f}" for x in ts) + " 秒开始（按歌词）")
            if len(segs) < passes:                           # 切不出来（几乎没有声音）：按时间平分
                segs = [(len(bm) * p // passes, len(bm) * (p + 1) // passes) for p in range(passes)]
            key = align_passes(notes, total_beats, passes,
                               lambda p, ns, nb: align(bt[segs[p][0]:segs[p][1]], bm[segs[p][0]:segs[p][1]], ns, nb, fixed_key, args.band))
            if passes == 1:
                # 清唱再试两种（10-28）：找"从哪儿开始唱"（开头的钢琴、报幕不算）；谱子里有间奏的，间奏小节的音也留着当参照
                # （伴奏弹的就是这些音，间奏占的时间也就有了），评分只算要唱的音。取要唱的音对上最多的（比原来至少多 2 个百分点才换）。
                # audio.mp3 那段钢琴很轻、判成清唱：开头 8 秒钢琴当成开始唱、间奏 24 秒没算进谱子，唱准只有 64%（同一段、按伴奏计时的 99%）
                tries = [("原来", fit_score(notes, key), notes, key, None, False)]
                _, _, full = parse_score(args.score, mute_notes=True)
                for name, cats in (("找开头", ()), ("找开头、带间奏", ("inner",))):
                    if cats and "inner" not in parse_score.mute_cat:
                        continue
                    ns, tb = mute_variant(args.score, cats)
                    c = best_start(bt, bm, ns, tb, key)
                    try:
                        k = align(bt[c:], bm[c:], ns, tb, key, args.band)
                    except (ValueError, IndexError):
                        continue
                    tries.append((name, fit_score(ns, k), ns, k, round(float(bt[c]), 2), bool(cats)))
                    print(f"  清唱对齐（{name}，从 {bt[c]:.1f} 秒起）：要唱的音对上 {tries[-1][1]:.0%}")
                pick = max(tries[1:], key=lambda x: x[1], default=None)
                print(f"  清唱对齐（原来）：要唱的音对上 {tries[0][1]:.0%}")
                if pick and pick[1] > tries[0][1] + 0.02:
                    notes, key = [n for n in pick[2] if not n.get("mute")], pick[3]
                    for n in notes:
                        n["blk"] = 0
                    print(f"清唱：按“{pick[0]}”对齐（要唱的音对上 {pick[1]:.0%}，原来 {tries[0][1]:.0%}）")
                    # 记下来：score_fit（录音和谱子对不对得上）要按同样的开头、同样带间奏比，不然又按"从第一次出声、不带间奏"铺，说成对不上
                    with open(os.path.join(out, "align.json"), "w", encoding="utf-8") as fh:
                        json.dump({"pick": pick[0], "start": pick[4], "inner": pick[5]}, fh, ensure_ascii=False)
        if not args.no_vibrato:                              # 颤音：宽、又有规律的，按 RMVPE 测的颤音中心（10-30，第 19 讲）
            f0r = rmvpe_track(audio, out)
            if f0r is not None:
                fixed = vibrato_fix(notes, f0r, key)
                with open(os.path.join(out, "vibrato.json"), "w", encoding="utf-8") as fh:
                    json.dump(dict(rule=dict(swing=VIB_SWING, reg=VIB_REG, move=VIB_MOVE), notes=fixed), fh, ensure_ascii=False)
                if fixed:
                    print(f"颤音：{len(fixed)} 个音按颤音的中心算（RMVPE）")
        bar_rows, bpm = analyze(notes, key, bpb, accomp=bool(args.accomp))
        if args.accomp:   # 没测到、而伴奏此刻弹的正是谱上这个音（同音名）：人声和钢琴分不开，不算"没测到"，单独标出来
            for n in notes:
                acc = n.get("acc", np.nan)
                n["unison"] = bool(np.isnan(n["sung"]) and not np.isnan(acc) and abs(((acc - n["target"] + 6) % 12) - 6) <= 0.8)
        write_notes_csv(out, notes, bool(args.accomp))
    else:
        print("[3/5] 不对照谱子（--no-score）")

    print("[4/5] 曲线数据……")
    m = hz_to_midi(f0[(~np.isnan(f0)) & (prob >= args.thr)])
    if len(m) == 0:
        sys.exit("录音里测不到歌声。")
    if notes:
        rels = [n["rel"] for n in notes]
        ylo, yhi = np.floor(key + min(rels)) - 2, np.ceil(key + max(rels)) + 3
    else:
        ylo, yhi = np.floor(np.percentile(m, 2)) - 2, np.ceil(np.percentile(m, 98)) + 2
    voiced_t = t[(~np.isnan(f0)) & (prob >= args.thr)]
    a0, a1 = max(0.0, voiced_t[0] - 0.5), voiced_t[-1] + 0.5
    write_curve(out, t, f0, prob, args.thr, key, notes, ylo, yhi)
    y_raw = None
    if args.spectrogram:
        y_raw = load_audio(audio, ffmpeg, 0, out) if args.highpass > 0 else y
    if args.png:
        with open(os.path.join(out, "contour_geom.json"), "w", encoding="utf-8") as fh:
            json.dump({"lm": 125, "pps": 150}, fh)             # 曲线图的几何参数（旧网页上播放时画竖线要用）
    k, s = 1, a0
    while (args.png or y_raw is not None) and s < a1:
        e = min(s + args.chunk, a1)
        if args.png:
            draw_contour(t, f0, prob, args.thr, key, notes, bar_rows, s, e,
                         os.path.join(out, f"contour_{k:02d}_{s:05.1f}-{e:05.1f}s.png"), ylo, yhi, full=args.chunk)
        if y_raw is not None:
            draw_spectrogram(y_raw, s, e, os.path.join(out, f"spectrogram_{k:02d}_{s:05.1f}-{e:05.1f}s.png"),
                             key=key)
        k, s = k + 1, e

    print("[5/5] 写报告……")
    measures = measure_ranges(t, f0, prob, args.thr, args.measure) if args.measure else []
    if notes is not None:
        text = write_report(os.path.join(out, "report.md"), audio, title, key, bpm,
                            notes, bar_rows, measures, args, dur)
        print()
        print(text)
    elif measures:
        for a, b, hz in measures:
            if np.isnan(hz):
                print(f"{a}-{b}s：测不到")
            else:
                nm, c = midi_name(hz_to_midi(hz))
                print(f"{a}-{b}s：{hz:.1f} Hz，{nm}（{c:+.0f} 音分）")
    print(f"\n完成。结果在：{out}")


if __name__ == "__main__":
    main()
