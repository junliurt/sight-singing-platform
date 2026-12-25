# -*- coding: utf-8 -*-
"""
"更多专业测量分析"的英文（10-22）：两份详细报告（report.md 音准、rhythm_report.md 速度节奏）是分析程序按固定句式写的中文，
网站其他地方还要从里面读数字（summary.py、history.py 用正则找"每分钟 N 拍"等），所以报告本身不改，**显示时再翻**。
句式是从服务器上全部 53 次结果的报告里收集的（10-22，130 种行），新旧写法都覆盖；翻不了的行原样显示（test_i18n.py 会查出来）。
"""
import re

# 整行固定的句子（模板里的数字也是固定的）
LINES = {
    '说明：偏差单位是"半音"。+1.00 = 高了一个半音，-2.00 = 低了一个全音。表里 "低5" 就是谱子上的 5̣（下加点）。':
        'Note: deviations are in semitones. +1.00 = one semitone too high, -2.00 = a whole tone too low. In the tables, "low 5" is 5̣ in the score (dot below).',
    '说明：偏差单位是"半音"。+1.0 = 高了一个半音，-2.0 = 低了一个全音。表里 "低5" 就是谱子上的 5̣（下加点）。':
        'Note: deviations are in semitones. +1.0 = one semitone too high, -2.0 = a whole tone too low. In the tables, "low 5" is 5̣ in the score (dot below).',
    '以开头几个小节为基准（0），看后面各段整体升高还是降低。超过 ±0.70 个半音就算跑调了。':
        'Taking the first few bars as the reference (0), this shows whether later sections drifted up or down as a whole. More than ±0.70 semitones counts as going off key.',
    '以开头几个小节为基准（0），看后面各段整体升高还是降低。超过 ±0.7 个半音就算跑调了。':
        'Taking the first few bars as the reference (0), this shows whether later sections drifted up or down as a whole. More than ±0.7 semitones counts as going off key.',
    '| 段落 | 整体偏移（半音） | 这一段的"1" |': '| Section | Overall shift (semitones) | This section\'s "1" |',
    '| 小节 | 第几遍 | 开始时间 | 整体偏移<br>（半音，和全曲的“1”比） | 比上一小节<br>（半音） |':
        '| Bar | Pass | Start time | Overall shift<br>(semitones, against the whole song\'s "1") | vs. previous bar<br>(semitones) |',
    '| 小节 | 第几遍 | 开始时间 | 整体偏移（半音，和全曲的“1”比） | 比上一小节 |':
        '| Bar | Pass | Start time | Overall shift (semitones, against the whole song\'s "1") | vs. previous bar |',
    '| 小节 | 第几遍 | 开始时间 | 整体偏移（半音，和全曲的“1”比） |':'| Bar | Pass | Start time | Overall shift (semitones, against the whole song\'s "1") |',
    '| 小节 | 第几遍 | 开始时间 | 整体偏移（半音，相对开头） |':'| Bar | Pass | Start time | Overall shift (semitones, vs. the start) |',
    '把附近（这一小节和前后各一小节）的整体偏移扣掉以后，仍然比该唱的音高/低 0.7 个半音以上的音。这类错误说明这个音和前后音的距离没唱对（不是整体跑调）。':
        'Notes that are still more than 0.7 semitones above or below the target after removing the overall shift of the surrounding bars '
        '(this bar and one on each side). '
        'This kind of error means the distance between this note and its neighbours was off (not an overall drift).',
    '和前后的音比（把附近——这一小节和前后各一小节——的整体偏移扣掉以后），偏到 0.55 个半音以上的音：就是“唱准”扣分里“唱偏的音”，谱子上标黄（1.20 以上标红）。不到 0.15 秒的音、测量可疑的小节不算；调突然变了时整段一起偏的那一下算在唱稳里，不算这里。这类错误说明这个音和前后音的距离没唱对（不是整体跑调）。':
        'Notes 0.55 semitones or more off compared with the notes around them (after removing the overall shift of the nearby bars: this bar and one on each side). '
        'These are the off notes in the In-tune score, shown yellow in the score (red from 1.20). Notes shorter than 0.15 s and unreliable bars are not counted; when the key suddenly shifts, the shift of the whole passage counts under Steady key, not here. '
        'This kind of error means the distance between this note and its neighbours was off (not an overall drift).',
    '和前后的音比（把附近——这一小节和前后各一小节——的整体偏移扣掉以后），偏到 0.55 个半音以上的音：就是“唱准”扣分里“唱偏的音”，谱子上标黄（1.10 以上标红）。不到 0.15 秒的音、测量可疑的小节不算；调突然变了时整段一起偏的那一下算在唱稳里，不算这里。这类错误说明这个音和前后音的距离没唱对（不是整体跑调）。':
        'Notes 0.55 semitones or more off compared with the notes around them (after removing the overall shift of the nearby bars: this bar and one on each side). '
        'These are the off notes in the In-tune score, shown yellow in the score (red from 1.10). Notes shorter than 0.15 s and unreliable bars are not counted; when the key suddenly shifts, the shift of the whole passage counts under Steady key, not here. '
        'This kind of error means the distance between this note and its neighbours was off (not an overall drift).',
    '| 时间 | 小节 | 第几遍 | 谱子上的音 | 偏差（半音） | 唱的频率 |': '| Time | Bar | Pass | Note in score | Deviation (semitones) | Sung frequency |',
    '没有发现明显的音程错误 ✓': 'No clear interval errors found ✓',
    '| 时值 | 个数 | 中位数 | 中间一半 |': '| Note value | Count | Median | Middle half |',
    '| 小节 | 第几遍 | 音 | 拍数 | 实际发声（秒） | 唱满率 |': '| Bar | Pass | Note | Beats | Actual sound (s) | Fill ratio |',
    '*实际长度 ÷ 谱上长度，1.00 = 完全按谱*': '*actual length ÷ written length; 1.00 = exactly as written*',
    '*唱满率 = 实际发声长度 ÷ 谱上时值*': '*fill ratio = actual sounding length ÷ written length*',
    '| 时间段 | 频率 | 音名 | 简谱（以所唱的"1"为准） |': '| Time range | Frequency | Note name | Jianpu (relative to the "1" sung) |',
}

NOTE_VALUES = {"十六分音符": "sixteenth note", "八分音符": "eighth note", "四分音符": "quarter note",
               "附点四分音符": "dotted quarter note", "二分音符": "half note", "附点八分音符": "dotted eighth note"}
PARTS = {"女高音": "soprano", "女低音": "alto", "男高音": "tenor", "男低音": "bass", "第一声部": "part 1", "第二声部": "part 2", "第三声部": "part 3",
         "第一行": "part 1", "第二行": "part 2", "第三行": "part 3"}   # 后三个是 11-03 以前的叫法


def _ordinal(k):
    return {"1": "1st", "2": "2nd", "3": "3rd"}.get(str(k), f"{k}th")


def section_name(s):
    """段落名：反复之前 / 反复第2遍 / 反复之后 / 全曲 / 第1–8小节"""
    s = s.strip()
    fixed = {"反复之前": "Before the repeat", "反复之后": "After the repeat", "全曲": "Whole song"}
    if s in fixed:
        return fixed[s]
    m = re.fullmatch(r"反复第(\d)遍", s)
    if m:
        return f"Repeat, {_ordinal(m[1])} time"
    m = re.fullmatch(r"第(\d)遍", s)                       # 整首唱了几遍（10-27）
    if m:
        return f"{_ordinal(m[1])} time through"
    m = re.fullmatch(r"第(\d+)[–-](\d+)小节", s)
    if m:
        return f"bars {m[1]}–{m[2]}"
    return s


def note_label(s):
    """表格里的唱名：低5 → low 5，高1 → high 1，倍低5 → double-low 5"""
    m = re.fullmatch(r"((?:倍低|倍高|低|高)*)([0-7][̣']*)", s.strip())
    if not m or not m[1]:
        return s
    words = {"倍低": "double-low", "倍高": "double-high", "低": "low", "高": "high"}
    pre = " ".join(words[w] for w in re.findall(r"倍低|倍高|低|高", m[1]))
    return f"{pre} {m[2]}"


def paren(s):
    """全角括号 → 半角（"262 Hz（C4）" → "262 Hz (C4)"）"""
    return s.replace("（", " (").replace("）", ")")


def title_line(t):
    """"对照谱子"后面的歌名：歌名不翻，附注（女高音）等翻"""
    def rep(m):
        return f" ({PARTS.get(m[1], m[1])})"
    return re.sub(r"（(女高音|女低音|男高音|男低音|第[一二三]声部|第[一二三]行)）", rep, t)


def slip_en(s):
    """"第 14 小节起一下子比前面低了约 0.7 个半音：第 13 小节的 6 唱 435 Hz，第 14 小节的 6 唱 420 Hz"这类句子
    （analyze_singing.slip_text）→ 英文；认不出就原样"""
    head, _, ev = s.partition("：")
    # 两种写法：10-28 起"第 14 小节起一下子比前两小节低了约 0.7"（写明和谁比），以前"第 14 小节一下子掉了约 0.7"
    m = re.fullmatch(r"第 (\d+)(?:–(\d+))? 小节(?:（第(\d)遍）)?唱(高|低)了约 ([\d.]+) 个半音，第 (\d+) 小节(?:起一下子比前两小节(低|高)|一下子(掉|升))了约 ([\d.]+) 个半音"
                     r"(?:，(?:掉|升)过了头，之后几小节偏(高|低)约 ([\d.]+)|(，回到了原来的调))", head)
    h = None
    if m:                                                    # 掉回来 / 拉回来（kind="home"）
        down = (m[7] or m[8]) in ("低", "掉")
        h = (f"{f'bars {m[1]}–{m[2]} were' if m[2] else f'bar {m[1]} was'}{f' (time {m[3]})' if m[3] else ''} about {m[5]} semitones "
             f"{'high' if m[4] == '高' else 'low'}, then "
             + (f"from bar {m[6]} it was suddenly about {m[9]} semitones {'lower' if down else 'higher'} than the two bars before" if m[7] else
                f"at bar {m[6]} it suddenly {'dropped' if down else 'rose'} about {m[9]} semitones")
             + (f", overshooting: the next bars were about {m[11]} {'high' if m[10] == '高' else 'low'}" if m[11] else ", back to the original key"))
    m = None if h else re.fullmatch(r"第 (\d+) 小节(?:（第(\d)遍）)?起一下子比前面(高|低)了约 ([\d.]+) 个半音", head)
    if h:
        out = h
    elif m:
        out = (f"from bar {m[1]}{f' (time {m[2]})' if m[2] else ''} suddenly about {m[4]} semitones "
               f"{'higher' if m[3] == '高' else 'lower'} than the bars before")
    else:
        m = re.fullmatch(r"第 (\d+)–(\d+) 小节(?:（第(\d)遍）)?一下子比前后(高|低)了约 ([\d.]+) 个半音，第 (\d+) 小节又回来了", head)
        if not m:
            return s
        out = (f"bars {m[1]}–{m[2]}{f' (time {m[3]})' if m[3] else ''} suddenly about {m[5]} semitones "
               f"{'higher' if m[4] == '高' else 'lower'} than the bars around them, back on pitch at bar {m[6]}")
    if not ev:
        return out
    where, bar = r"第 (\d+) 小节(?:（第(\d)遍）)?", lambda b, p: f"bar {b}" + (f" (time {p})" if p else "")
    e = re.fullmatch(rf"{where}的 (\S+) 唱 (\d+) Hz，{where}的 (\S+) 唱 (\d+) Hz", ev)
    if e:
        return out + (f": the {note_label(e[3])} in {bar(e[1], e[2])} was sung at {e[4]} Hz, "
                      f"the {note_label(e[7])} in {bar(e[5], e[6])} at {e[8]} Hz")
    e = re.fullmatch(rf"从{where}的 (\S+) 到{where}的 (\S+) 应该(升|降) (\d+) 个半音，唱成了(升|降) ([\d.]+) 个", ev)
    if e:
        way = lambda w: "rise" if w == "升" else "fall"
        return out + (f": from the {note_label(e[3])} in {bar(e[1], e[2])} to the {note_label(e[6])} in {bar(e[4], e[5])} "
                      f"should {way(e[7])} {e[8]} semitones, sung as a {way(e[9])} of {e[10]}")
    return s


RULES = [
    (r"- 录音长度：([\d.]+) 秒", lambda m: f"- Recording length: {m[1]} s"),
    (r"- 对照谱子：(.*)", lambda m: f"- Score: {title_line(m[1])}"),
    (r'- (?:你|所)唱的"1"（全曲平均）：\*\*([\d.]+) Hz\*\*，约等于 \*\*([A-G][#b]?-?\d)\*\*（偏 ([+-]?\d+) 音分）',
     lambda m: f'- Your "1" (average over the song): **{m[1]} Hz**, about **{m[2]}** ({m[3]} cents off)'),
    (r"- 速度：约 \*\*每分钟 (\d+) 拍\*\*", lambda m: f"- Tempo: about **{m[1]} BPM**"),
    (r"- 低频滤波：关(?:，自动判断：录音中有低频杂音的时间约占 (\d+)%)?",
     lambda m: "- Low-frequency filter: off" + (f"; automatic check: low-frequency noise in about {m[1]}% of the recording" if m[1] else "")),
    (r"- 低频滤波：开（([\d.]+) Hz 以下滤掉）(?:，自动判断：录音中有低频杂音的时间约占 (\d+)%)?",
     lambda m: f"- Low-frequency filter: on (below {m[1]} Hz removed)" + (f"; automatic check: low-frequency noise in about {m[2]}% of the recording" if m[2] else "")),
    (r"- 伴奏：有（人声分离后分析，按伴奏的拍子计时）(?:；有 (\d+) 个音钢琴和所唱的是同一个音，人声分不出来，没法单独评判（谱上标成蓝灰色，不算“没测到”）)?",
     lambda m: "- Accompaniment: yes (the voice was separated before analysis; timing follows the accompaniment's beat)"
               + (f"; {m[1]} notes were the same pitch as the piano, so the voice can't be told apart and they can't be judged "
                  "(shown blue-grey in the score, not counted as \"not detected\")" if m[1] else "")),
    (r"另有 (\d+) 个音没有测到（可能唱得太轻、被杂音盖住，或者漏唱了）。",
     lambda m: f"Another {m[1]} notes were not detected (sung too softly, covered by noise, or skipped)."),
    (r"\*\*回到反复开头（第 (\d+) 小节）时：\*\* 第二遍比第一遍 (高|低)了 ([\d.]+) 个半音(，回得很准 ✓|，没有回到原来的\"1\" ⚠️)",
     lambda m: f"**Returning to the start of the repeat (bar {m[1]}):** the second time was {m[3]} semitones "
               f"{'higher' if m[2] == '高' else 'lower'} than the first"
               + (" — back on pitch ✓" if "很准" in m[4] else ' — did not return to the original "1" ⚠️')),
    (r"\*\*调突然变了：\*\* (.+?) ⚠️", lambda m: f"**Sudden pitch shift:** {slip_en(m[1])} ⚠️"),     # 10-27 analyze_singing.key_slips
    (r"- 整体速度：约 \*\*每分钟 (\d+) 拍\*\*(?:（谱上 ([\d.]+)）)?",
     lambda m: f"- Overall tempo: about **{m[1]} BPM**" + (f" (score: {m[2]})" if m[2] else "")),
    (r"- 各段：(.*)", lambda m: "- By section: " + ", ".join(
        (lambda p: f"{section_name(p[0])} {p[1]}")(x.rsplit(" ", 1)) if " " in x else x for x in m[1].split("，"))),
    (r"- 每小节速度波动：变异系数 ([\d.—]+)%（中间 (\d+)% 的小节在 ([\d—]+)–([\d—]+) 拍之间）",
     lambda m: f"- Bar-to-bar tempo variation: coefficient of variation {m[1]}% (the middle {m[2]}% of bars are between {m[3]}–{m[4]} BPM)"),
    (r"- 起音检测：(\d+) 个起音，(\d+)/(\d+) 个音找到了对应的起音",
     lambda m: f"- Onset detection: {m[1]} onsets; {m[2]}/{m[3]} notes matched an onset"),
    (r"十六分音符均匀度（同一小节内间隔的变异系数，越小越均匀）：([\d.—]+)%",
     lambda m: f"Evenness of sixteenth notes (coefficient of variation of the gaps within a bar; smaller is more even): {m[1]}%"),
    (r"第 (\d+) 小节“(.+?)”的声音结束后，到第 (\d+) 小节开始，停了 ([\d.—]+) 拍（谱上休止半拍；“.+?”唱短了，这里就会变长）",
     lambda m: f'After "{m[2]}" in bar {m[1]} ended, there was a gap of {m[4]} beats before bar {m[3]} '
               f'(the score has a half-beat rest; if "{m[2]}" is cut short, this gap gets longer)'),
]
RULES = [(re.compile(rx), f) for rx, f in RULES]


def table_row(line):
    """表格的一行：逐格翻（段落名、时值、唱名、偏高 / 偏低、测不准、全角括号）"""
    cells = line.strip().strip("|").split("|")
    out = []
    for c in cells:
        t = c.strip()
        if t in NOTE_VALUES:
            t = NOTE_VALUES[t]
        elif re.fullmatch(r"反复之前|反复之后|全曲|反复第\d遍|第\d+[–-]\d+小节", t):
            t = section_name(t)
        elif t == "测不准":
            t = "unreliable"
        elif t == "测不到":
            t = "not detected"
        else:
            m = re.fullmatch(r"(偏高|偏低) ([\d.]+)", t)
            if m:
                t = f"{'high' if m[1] == '偏高' else 'low'} {m[2]}"
            else:
                t = paren(note_label(t))
        out.append(f" {t} ")
    return "|" + "|".join(out) + "|"


def translate(md):
    """一份报告（或报告里的一节）markdown → 英文"""
    out = []
    for line in md.splitlines():
        s = line.strip()
        if not re.search(r"[一-鿿]", s):
            out.append(line)
            continue
        if s in LINES:
            out.append(LINES[s])
            continue
        for rx, f in RULES:
            m = rx.fullmatch(s)
            if m:
                out.append(f(m))
                break
        else:
            out.append(table_row(s) if s.startswith("|") and s.endswith("|") else line)
    return "\n".join(out)


TITLES = {"音准的详细数据": "Pitch: detailed data", "有没有跑调（各段整体偏移）": "Did it drift off key? (overall shift by section)",
          "每个小节的整体偏移": "Overall shift of each bar", "音程有问题的音": "Notes with interval problems",
          "指定时间段的测量": "Measurements of chosen time ranges", "音高曲线": "Pitch curve",
          "节奏与速度的详细数据": "Rhythm and tempo: detailed data", "时值比例": "Note-length ratios",
          "长音唱满了吗": "Were long notes held for their full length?", "名词解释": "Glossary"}
