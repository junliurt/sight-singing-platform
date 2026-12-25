# -*- coding: utf-8 -*-
"""
SoulX-Singer 的输入：
  1) 目标（要唱的谱子）：python score_to_soulx.py target 谱子.score.txt 输出.json --one-midi 53 [--bpm 90]
     每个音唱它的唱名（哆 来 咪 发 唆 拉 西），按反复展开，遇到休止符分段（每段不超过 --seg 秒）。
  2) 示范声音（从一次分析结果里取：录音 + 每个音的开始时间）：
     python score_to_soulx.py prompt 结果文件夹 输出前缀 [--seconds 12] [--config soulxsinger.yaml]
     生成 前缀.wav（录音开头一段，24 kHz 单声道）和 前缀.json（这一段唱了什么、什么音高、每个音多长、f0）。
     模型就照这个人的音色唱。
SoulX 的元数据格式（每段一个 dict）：index, language, time[起止毫秒], duration(每个音几秒), text, phoneme(zh_拼音+声调),
note_pitch(MIDI，休止 0), note_type(休止 1，音 2), f0(可选，每帧一个 Hz)。
"""
import argparse
import csv
import json
import os
import sys

# jianpu.py 在网站的程序里：本机在 ../网站，node3 上在 /opt/singing/app/网站
for _p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "网站"), "/opt/singing/app/网站"):
    if os.path.exists(os.path.join(_p, "jianpu.py")):
        sys.path.insert(0, _p)
import jianpu  # noqa: E402
import score_to_ds  # noqa: E402
import en_lyrics  # noqa: E402
from score_to_ds import DEG, expand, read_meta  # noqa: E402

TEXT = dict(zip("1234567", "哆来咪发唆拉西"))
PHONE = {"1": "zh_duo1", "2": "zh_lai2", "3": "zh_mi1", "4": "zh_fa1", "5": "zh_suo1", "6": "zh_la1", "7": "zh_xi1"}
PHONE_SET = "/data/svs/soulx/soulxsinger/utils/phoneme/phone_set.json"
_ZH = None


def zh_phone(py):
    """拼音 → SoulX 的中文音素。它的表里有的音节缺某个声调（10-27：《到主前》的"哦"是 zh_o2，表里只有 o1、o4、o5，唱词版克隆整段做不出来）：
    换同一个音节最近的声调（唱歌时声调本来就让给旋律了）；整个音节都没有的照原样（SoulX 会报错，和以前一样）"""
    global _ZH
    if _ZH is None:
        try:
            _ZH = {x for x in json.load(open(PHONE_SET, encoding="utf-8")) if str(x).startswith("zh_")}
        except (OSError, ValueError):
            _ZH = set()                                       # 不在 node3 上（本机测试）：不换
    ph = "zh_" + py
    if not _ZH or ph in _ZH or not py[-1:].isdigit():
        return ph
    tone = int(py[-1])
    near = sorted((t for t in range(1, 6) if f"zh_{py[:-1]}{t}" in _ZH), key=lambda t: (abs(t - tone), t))
    return f"zh_{py[:-1]}{near[0]}" if near else ph


def segment(items, lead=0.3, tail=0.3, max_sec=28.0):
    """items: [(唱名 or None, 时长秒, MIDI or 0)]（按时间顺序）→ SoulX 的段落列表。在休止符处分段"""
    segs, cur, t, seg_t = [], [], 0.0, 0.0
    for i, item in enumerate(items):
        d, dur, midi = item[0], item[1], item[2]
        cur.append(item)
        t += dur
        nxt = items[i + 1] if i + 1 < len(items) else None
        # 休止符后，或者已经够长，就在这里断开（下一段从下一个音开始）
        if cur and (nxt is None or (d is None and t - seg_t >= max_sec * 0.6) or (t - seg_t >= max_sec and (nxt[0] is None or d is None))):
            while cur and cur[-1][0] is None:
                cur.pop()
            if cur:
                segs.append((seg_t, cur))
            cur, seg_t = [], t
    out = []
    for start, notes in segs:
        text, ph, pitch, typ, durs = ["<SP>"], ["<SP>"], [0], [1], [lead]
        for item in notes:
            d, dur, midi = item[0], item[1], item[2]
            syl = item[3] if len(item) > 3 else None                  # (字, zh_拼音, 是否拖腔)
            if d is None:
                text.append("<SP>"); ph.append("<SP>"); pitch.append(0); typ.append(1)
            elif syl:
                text.append(syl[0]); ph.append(syl[1]); pitch.append(midi); typ.append(3 if syl[2] else 2)
            else:
                text.append(TEXT[d]); ph.append(PHONE[d]); pitch.append(midi); typ.append(2)
            durs.append(round(dur, 3))
        text.append("<SP>"); ph.append("<SP>"); pitch.append(0); typ.append(1); durs.append(tail)
        t0 = start                                                    # 每段前面垫 lead 秒：整首歌的时间 = 谱上的时间 + lead
        out.append({"index": f"seg_{int(t0 * 1000)}", "language": "Mandarin", "time": [int(t0 * 1000), int((t0 + sum(durs)) * 1000)],
                    "duration": " ".join(f"{x:.3f}" for x in durs), "text": " ".join(text), "phoneme": " ".join(ph),
                    "note_pitch": " ".join(map(str, pitch)), "note_type": " ".join(map(str, typ))})
    return out


def target(score, one_midi, bpm=None, lyrics=False):
    """lyrics=True：唱歌词（谱子里有 # 词 行才有效；拖腔的音 note_type=3 接上一个字）"""
    meta = read_meta(score)
    spb = 60.0 / (bpm or float(meta.get("tempo") or 75))
    seq = expand(jianpu.parse(score))
    cells = score_to_ds.lyric_cells(seq) if lyrics else None
    ens = None                                                # 英文歌词（10-23：照原谱唱）：每个音的音素，SoulX 写成 en_HH-AY1
    if cells and any(en_lyrics.is_latin(c) for cs in cells for c in cs):
        flat = en_lyrics.pron([c for cs in cells for c in cs], en_lyrics.tables()[0], en_lyrics.soulx_phones())
        ens, k0 = [], 0
        for cs in cells:
            ens.append(flat[k0:k0 + len(cs)]); k0 += len(cs)
    items, prev = [], None
    for k, item in enumerate(seq):
        b = item[1]
        words = cells[k] if cells else None
        pys = score_to_ds.to_pinyin([w.strip("，。！？、；：,.!?…") if w else "" for w in words]) if words else None
        if pys:                                           # SoulX 的音素表里 ü 写成 u:（略 lu:e4、女 nu:3），pypinyin 给的是 v
            pys = [p.replace("v", "u:") if p and p[0] in "ln" else p for p in pys]
        for ni, (acc, d, octv, beats) in enumerate(b["notes"]):
            if d == "0":
                prev = None                                   # 休止以后是新的一句：不再接上一个字
                if items and items[-1][0] is None:
                    items[-1] = (None, items[-1][1] + beats * spb, 0)
                else:
                    items.append((None, beats * spb, 0))
                continue
            midi = one_midi + DEG[d] + (1 if acc == "#" else -1 if acc == "b" else 0) + 12 * octv
            syl = None
            if words:
                w = words[ni] if ni < len(words) else ""
                if (w == "-" or not w) and prev:             # 拖腔；谱上没有字的音（识谱写 _）也接着上一个字唱，不突然唱唱名
                    syl = (prev[0], prev[1], True)
                elif w and ens and ens[k][ni]:
                    syl = (en_lyrics.clean(w), en_lyrics.soulx(ens[k][ni]), False)
                    prev = syl
                elif w and pys and pys[ni]:
                    syl = (w.strip("，。！？、；：,.!?…"), zh_phone(pys[ni]), False)
                    prev = syl
            items.append((d, beats * spb, midi, syl))
    return segment(items)


def prompt(job_dir, out_prefix, seconds, config, audio=None):
    """录音开头 seconds 秒（到一个休止或小节结束为止）做示范声音。audio：用哪个录音文件（默认 recording.mp3；有伴奏时是分离出的 vocals.mp3）"""
    import re
    import numpy as np
    import soundfile as sf
    import librosa
    # 只要配置里的采样率和帧长两个数（不装 yaml 库，直接找）
    txt = open(config, encoding="utf-8").read()
    sr = int((re.search(r"^\s*sample_rate:\s*(\d+)", txt, re.M) or [None, 24000])[1])
    hop = int((re.search(r"^\s*hop_size:\s*(\d+)", txt, re.M) or [None, 480])[1])
    rows = list(csv.DictReader(open(os.path.join(job_dir, "notes.csv"), encoding="utf-8-sig")))
    notes = []
    for r in rows:
        try:
            t, hz = float(r["开始时间(秒)"]), float(r["应唱(Hz)"])
        except (ValueError, KeyError):
            continue
        d = r["谱子上的音"].strip().lstrip("低高倍").lstrip("升降")[-1]
        if d in TEXT:
            notes.append((t, d, int(round(librosa.hz_to_midi(hz)))))
    notes.sort()
    # 取开头一段：从开始唱起 seconds 秒附近、且和下一个音之间有空隙（>0.4 秒）的地方停。
    # 10-27 以前按"离录音开头"算：《到主前》原唱先报幕、弹前奏，21.7 秒才开始唱，一开始就超过 12 秒，只取到 0.9 秒、1 个音，唱词版克隆做不出来
    end_i = len(notes) - 1
    for i in range(len(notes) - 1):
        if notes[i][0] - notes[0][0] >= seconds and notes[i + 1][0] - notes[i][0] > 0.4:
            end_i = i
            break
    sel = notes[:end_i + 1]
    a = max(0.0, sel[0][0] - 0.3)
    b = sel[-1][0] + min(1.0, (notes[end_i + 1][0] - sel[-1][0]) if end_i + 1 < len(notes) else 1.0)
    items = []
    for i, (t, d, midi) in enumerate(sel):
        nxt = sel[i + 1][0] if i + 1 < len(sel) else b
        gap = nxt - t
        items.append((d, min(gap, 1.2) if gap > 1.4 else gap, midi))
        if gap > 1.4:
            items.append((None, gap - 1.2, 0))
    y, _ = librosa.load(audio or os.path.join(job_dir, "recording.mp3"), sr=sr, mono=True, offset=a, duration=b - a)
    y = y / max(1e-6, np.abs(y).max()) * 0.9
    sf.write(out_prefix + ".wav", y, sr)
    f0, _, _ = librosa.pyin(y, fmin=60, fmax=1000, sr=sr, frame_length=2048, hop_length=hop)
    f0 = np.where(np.isnan(f0), 0.0, f0)
    seg = segment(items, lead=sel[0][0] - a, tail=b - sel[-1][0] - items[-1][1] if items[-1][0] is None else 0.0, max_sec=999)[0]
    seg["index"] = os.path.basename(job_dir)[:8]
    seg["time"] = [0, int((b - a) * 1000)]
    seg["f0"] = " ".join(f"{x:.1f}" for x in f0)
    json.dump([seg], open(out_prefix + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"示范声音：{b - a:.1f} 秒，{len(sel)} 个音（{sel[0][2]}–{max(n[2] for n in sel)} MIDI），f0 {len(f0)} 帧")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["target", "prompt"])
    ap.add_argument("src"); ap.add_argument("out")
    ap.add_argument("--one-midi", type=int, default=53); ap.add_argument("--bpm", type=float)
    ap.add_argument("--seconds", type=float, default=12); ap.add_argument("--config", default="soulxsinger/config/soulxsinger.yaml")
    a = ap.parse_args()
    if a.what == "target":
        segs = target(a.src, a.one_midi, a.bpm)
        json.dump(segs, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"{len(segs)} 段，最后到 {segs[-1]['time'][1] / 1000:.1f} 秒")
    else:
        prompt(a.src, a.out, a.seconds, a.config)
