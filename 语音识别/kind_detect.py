# -*- coding: utf-8 -*-
"""
听录音判断唱的是谱（哆来咪）还是词（歌词）。输入是语音识别（SenseVoice）的结果：每个字和它的时间。

  classify(tokens, times, lyrics=None) → ("solfege" | "lyrics", 说明)

规则（2026-10-16 定，先定规则再测）：
  1. 开头 SKIP 秒里认出的字不算：很多人唱之前先说一句歌名（"平安夜""第三五二首"），会被当成歌词。
  2. 唱名的字不算歌词：唱谱时认出来的多是"哆、瑞、米、嗦、扫"这类唱名的同音字。按拼音判断（同音字都算）。
  3. 不是唱名的字至少 2 个、并且占唱名和非唱名字的七成以上 → 唱词。
     有谱上的歌词时，另外：认出来的字里和歌词同音（拼音一样）的至少 LYR_MIN 个、并且占认出来的字的 LYR_RATIO 以上 → 也算唱词
     （救回认出字很少的唱词录音）。
  4. 拿不准就当唱谱（点错的后果本来就小，不再问人）。
"""
import re

SKIP = 4.0
LYR_MIN, LYR_RATIO = 3, 0.4
NOLYR_MIN, NOLYR_RATIO = 2, 0.7
# 唱名 do re mi fa sol la si/ti 常被认成的音（不带声调的拼音）
SOL_PY = {"duo", "dou", "du", "dao", "lai", "rui", "ruo", "re", "mi", "fa", "fo", "suo", "sou", "sao", "so",
          "la", "luo", "xi", "si", "ti"}
CJK = re.compile(r"[一-鿿]")


def _py(c):
    from pypinyin import lazy_pinyin
    return lazy_pinyin(c)[0]


def chars_after(tokens, times, skip=SKIP):
    """认出来的汉字，去掉开头 skip 秒里的（唱之前说的歌名）。
    试过"开头那一句整个跳过、直到出现停顿"，能去掉老师示范录音里念七八秒的歌名，
    但从第一秒就开始唱、中间没停顿的唱词录音会整段被跳过，第一批从 97.7% 掉到 95.4%，所以没用"""
    out = []
    for tok, t in zip(tokens, times):
        if t >= skip:
            out += [c for c in tok if CJK.match(c)]
    return out


def classify(tokens, times, lyrics=None, skip=SKIP):
    """先按"不是唱名的字够多"判断（不需要歌词）；有谱上的歌词时，和歌词同音的字够多也算唱词"""
    chars = chars_after(tokens, times, skip)
    pys = [_py(c) for c in chars]
    sol = sum(1 for p in pys if p in SOL_PY)
    other = [p for p in pys if p not in SOL_PY]
    base = len(other) >= NOLYR_MIN and len(other) >= NOLYR_RATIO * (len(other) + sol)
    lyr_py = {_py(c) for c in (lyrics or "") if CJK.match(c)} - SOL_PY
    hits = sum(1 for p in other if p in lyr_py)
    by_lyr = bool(lyr_py) and hits >= LYR_MIN and hits >= LYR_RATIO * max(1, len(chars))
    why = f"认出 {len(chars)} 字，不是唱名的 {len(other)}，唱名 {sol}" + (f"，和歌词同音 {hits}" if lyr_py else "（没有歌词可比）")
    return ("lyrics" if base or by_lyr else "solfege"), why
