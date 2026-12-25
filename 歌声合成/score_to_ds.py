# -*- coding: utf-8 -*-
"""
把简谱（score.txt）变成 DiffSinger 的输入（.ds）：每个音唱它的唱名。
  python score_to_ds.py 谱子.score.txt 输出.ds --lang zh|ja --one-midi 53 [--bpm 90]
  zh：duo lai mi fa suo la xi（中国人唱唱名的读法）
  ja：ド レ ミ ファ ソ ラ シ（do re mi fa so ra shi）
--one-midi：唱名"1"的高度（MIDI 号，例如 F3 = 53、F4 = 65）。反复照谱展开。
音长交给声音模型自己的"时长模型"去排（不给 ph_dur），每段从休止符或每 4 小节分开。
"""
import argparse
import json
import os
import sys

# jianpu.py 在网站的程序里：本机在 ../网站，node3 上在 /opt/singing/app/网站
for _p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "网站"), "/opt/singing/app/网站"):
    if os.path.exists(os.path.join(_p, "jianpu.py")):
        sys.path.insert(0, _p)
import jianpu  # noqa: E402
import en_lyrics  # noqa: E402

DEG = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11}
SOLFEGE = {
    "zh": {"1": ["d", "uo"], "2": ["l", "ai"], "3": ["m", "i"], "4": ["f", "a"], "5": ["s", "uo"], "6": ["l", "a"], "7": ["x", "i"]},
    "ja": {"1": ["d", "o"], "2": ["r", "e"], "3": ["m", "i"], "4": ["f", "a"], "5": ["s", "o"], "6": ["r", "a"], "7": ["sh", "i"]},
}
TEXT = {"zh": dict(zip("1234567", "哆来咪发唆拉西")), "ja": dict(zip("1234567", ["ド", "レ", "ミ", "ファ", "ソ", "ラ", "シ"]))}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
INITIALS = {"b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h", "j", "q", "x", "zh", "ch", "sh", "r", "z", "c", "s", "y", "w"}
PINYIN_FIX = {"祢": "ni3", "祂": "ta1", "阿": "a1", "哈": "ha1", "们": "men5"}   # 诗歌里常见、pypinyin 容易读错的字


def to_pinyin(chars):
    """汉字 → 带声调数字的拼音（"让" → "rang4"）；不是汉字返回 None"""
    try:
        from pypinyin import lazy_pinyin, Style
    except ImportError:
        return [None] * len(chars)
    out = []
    for c in chars:
        if c in PINYIN_FIX:
            out.append(PINYIN_FIX[c])
        elif "\u4e00" <= c <= "\u9fff":
            py = lazy_pinyin(c, style=Style.TONE3, neutral_tone_with_five=True)[0]
            out.append(py if py and py[-1].isdigit() else (py + "5" if py else None))
        else:
            out.append(None)
    return out


def read_dict(voice_dir):
    """声音包的拼音 → 音素词典（dsdur/dsdict-zh.yaml 或 dsdict.yaml）：{"rang": ["r", "ang"]}（去掉 zh/ 前缀）。没有返回 {}"""
    import re as _re
    for name in ("dsdict-zh.yaml", "dsdict.yaml"):
        for sub in ("dsdur", "dsacoustic", "dsvariance", "dspitch", ""):
            p = os.path.join(voice_dir, sub, name) if sub else os.path.join(voice_dir, name)
            if os.path.exists(p):
                txt = open(p, encoding="utf-8").read()
                d = {}
                # 一行一条的写法 {grapheme: ni, phonemes: [zh/n, zh/i]}：字后面紧跟逗号，不能算进字里（10-23 以前 Liam、Keiro 的
                # 词典读出来全是 "ni," 这种，一个字也查不到，"唱词"的示范其实全在唱唱名）
                for m in _re.finditer(r"grapheme:\s*\"?([^\s\",\}]+)\"?[^\n]*?phonemes:\s*\[([^\]]*)\]", txt):
                    d[m.group(1)] = [x.strip().split("/")[-1] for x in m.group(2).split(",") if x.strip()]
                for m in _re.finditer(r"- grapheme:\s*(\S+)\n\s*phonemes:\s*\n((?:\s*- \S+\n)+)", txt):
                    d[m.group(1)] = [x.strip()[2:].split("/")[-1] for x in m.group(2).strip().splitlines()]
                if d:
                    return d
    return {}


def lyric_cells(bars_seq):
    """展开后的小节序列 [(索引, 小节, 第几遍)] → 每个音的歌词字（按第几遍选第几行歌词；没有歌词的音是 ""）"""
    out = []
    for item in bars_seq:
        i, b = item[0], item[1]
        ps = item[2] if len(item) > 2 else 1
        lyr = b.get("lyrics") or []
        line = lyr[min(ps - 1, len(lyr) - 1)] if lyr else []
        cells = []
        for k in range(len(b["notes"])):
            c = line[k] if k < len(line) else ""
            if not c:                                         # 这一行歌词在这个音上没有字（比如二房的音只写在第一行）：用别的行的
                c = next((l[k] for l in lyr if k < len(l) and l[k]), "")
            cells.append(c)
        out.append(cells)
    return out


def note_name(midi):
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"


def read_meta(path):
    meta = {}
    for line in open(path, encoding="utf-8"):
        if ":" in line and line.split(":")[0].strip() in ("tempo", "key", "beats_per_bar", "title"):
            meta[line.split(":")[0].strip()] = line.split(":", 1)[1].strip()
    return meta


def expand(bars):
    """展开反复：遇到反复结束，跳回反复开始再唱一遍（和网页、分析程序一样）。返回 [(小节索引, 小节, 第几遍)]"""
    out, i, start, done = [], 0, 0, set()
    while i < len(bars):
        b = bars[i]
        if b["rs"]:
            start = i
        if not b.get("mute"):                          # 不唱的小节（前奏等）示范也不唱
            ps = 2 if i in done else 1
            if b.get("end2") and b["re"] and i not in done:   # 二房：第一遍不唱结尾那几个音
                out.append((i, dict(b, notes=b["notes"][:len(b["notes"]) - b["end2"]]), ps))
            else:
                out.append((i, b, ps))
        if b["re"] and i not in done:
            done.update(range(start, i + 1))
            i = start
            continue
        i += 1
    return out


def build(score, lang, one_midi, bpm=None, lead=0.3, tail=0.25, bars_per_seg=4, lyrics=False, voice_dir=None):
    """lyrics=True：唱歌词（谱子里有 # 词 行才有效）；voice_dir：声音包目录（读它的拼音词典）。查不到的字退回唱名"""
    meta = read_meta(score)
    bpm = bpm or float(meta.get("tempo") or 75)
    spb = 60.0 / bpm
    seq = expand(jianpu.parse(score))
    pdict = read_dict(voice_dir) if (lyrics and voice_dir) else {}
    cells = lyric_cells(seq) if lyrics else None
    ens = None                                                  # 英文歌词每个音的音素（10-23：照原谱唱，英文唱英文）
    if cells and any(en_lyrics.is_latin(c) for cs in cells for c in cs):
        edict, phones = en_lyrics.tables(voice_dir) if voice_dir and en_lyrics.find_dict(voice_dir) else ({}, set())
        if edict:                                               # 声音包没有英文（只会唱日文的）：英文的地方照旧唱唱名
            flat = en_lyrics.pron([c for cs in cells for c in cs], edict, phones)
            ens, k0 = [], 0
            for cs in cells:
                ens.append(flat[k0:k0 + len(cs)]); k0 += len(cs)
    segs, cur, t = [], None, 0.0

    def close():
        if cur and any(n is not None for n in cur["notes"]):
            segs.append(cur)

    prev_syl = None                                              # 上一个有字的音的音素（拖腔接它的母音）
    for k, item in enumerate(seq):
        bi, b = item[0], item[1]
        if cur is None or (k % bars_per_seg == 0 and cur["notes"] and cur["notes"][-1] is None):
            close()
            cur = {"start": t, "notes": [], "durs": []}
        words = cells[k] if cells else None
        pys = to_pinyin([w.strip("，。！？、；：,.!?…") if w else "" for w in words]) if words else None
        for ni, (acc, d, octv, beats) in enumerate(b["notes"]):
            dur = beats * spb
            if d == "0":
                prev_syl = None                                       # 休止以后是新的一句：不再接上一个字
                if cur["notes"] and cur["notes"][-1] is None:        # 连着的休止符合并
                    cur["durs"][-1] += dur
                else:
                    cur["notes"].append(None); cur["durs"].append(dur)
            else:
                midi = one_midi + DEG[d] + (1 if acc == "#" else -1 if acc == "b" else 0) + 12 * octv
                syl = None                                            # (文字, 音素列表)：None 就唱唱名
                if words:
                    w = words[ni] if ni < len(words) else ""
                    # 拖腔：只唱上一个字的母音。谱上这个音下面没有字（识谱写 _）也这样接着唱，
                    # 不然唱词的示范唱到这里突然唱起唱名（10-20：《主是我的诗歌》"超绝，"后面的 1 6 5 | 6———）
                    if (w == "-" or not w) and prev_syl:
                        syl = ("-", [prev_syl[1][en_lyrics.vowel_index(prev_syl[1]) if en_lyrics.is_en(prev_syl[1]) else
                                               (1 if len(prev_syl[1]) > 1 and prev_syl[1][0] in INITIALS else 0)]])
                    elif w and ens and ens[k][ni]:
                        syl = (en_lyrics.clean(w), ens[k][ni])          # 已经是声音包的名字（en/hh、hh）
                        prev_syl = syl
                    elif w and pys and pys[ni]:
                        base = pys[ni].rstrip("12345")
                        if base in pdict:
                            syl = (w.strip("，。！？、；：,.!?…"), pdict[base])
                            prev_syl = syl
                cur["notes"].append((d, midi, syl)); cur["durs"].append(dur)
            t += dur
        if k % bars_per_seg == bars_per_seg - 1:                      # 每 4 小节在下一个休止符或小节线断开
            close()
            cur = None
    close()

    out = []
    for s in segs:
        while s["notes"] and s["notes"][-1] is None:                  # 段尾的休止符去掉（用 tail 代替）
            s["notes"].pop(); s["durs"].pop()
        ph, text, notes, durs, is_vowel = ["SP"], ["SP"], ["rest"], [lead], [True]
        for n, d in zip(s["notes"], s["durs"]):
            if n is None:
                ph.append("SP"); text.append("SP"); notes.append("rest"); is_vowel.append(True)
            else:
                syl = n[2] if len(n) > 2 else None
                if syl:
                    phs = syl[1]
                    vi = 1 if (len(phs) > 1 and phs[0] in INITIALS) else 0   # 母音在哪个位置（有声母就是第 2 个）
                    if en_lyrics.is_en(phs):                                  # 英文：第一个元音（前面可能有几个辅音：str-）
                        vi = en_lyrics.vowel_index(phs)
                    ph += phs; text.append(syl[0]); is_vowel += [i == vi for i in range(len(phs))]
                else:
                    phs = SOLFEGE[lang][n[0]]
                    ph += phs; text.append(TEXT[lang][n[0]]); is_vowel += [i == len(phs) - 1 for i in range(len(phs))]
                notes.append(note_name(n[1]))
            durs.append(round(d, 4))
        ph.append("SP"); text.append("SP"); notes.append("rest"); durs.append(tail); is_vowel.append(True)
        # ph_num：每组从一个母音开始，前面的辅音算在上一组（DiffSinger 的规定）
        groups, cnt = [], 0
        for i, p in enumerate(ph):
            cnt += 1
            nxt = ph[i + 1] if i + 1 < len(ph) else None
            vowel_next = nxt is not None and nxt != "SP" and is_vowel[i + 1]
            if nxt is None or nxt == "SP" or vowel_next:
                groups.append(cnt); cnt = 0
        assert len(groups) == len(notes), (groups, notes)
        # 每段都从 start 开始、前面垫 lead 秒空白：整首歌的时间 = 谱上的时间 + lead（各段一致，才不会互相叠）
        out.append({"offset": round(s["start"], 4), "text": " ".join(text), "ph_seq": " ".join(ph),
                    "ph_num": " ".join(map(str, groups)), "note_seq": " ".join(notes),
                    "note_dur": " ".join(f"{d:g}" for d in durs), "note_slur": " ".join("0" for _ in notes)})
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("score"); ap.add_argument("out")
    ap.add_argument("--lang", default="zh", choices=["zh", "ja"])
    ap.add_argument("--one-midi", type=int, required=True)
    ap.add_argument("--bpm", type=float)
    a = ap.parse_args()
    ds = build(a.score, a.lang, a.one_midi, a.bpm)
    json.dump(ds, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(ds)} 段，{sum(len(s['note_seq'].split()) for s in ds)} 个音符（含休止）")
