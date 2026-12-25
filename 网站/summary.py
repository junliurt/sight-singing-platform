# -*- coding: utf-8 -*-
"""
总体评价：结果页和 PDF 最上面的一块。
  - 两个指标（音准、节奏）和一行速度：直接从分析程序写的报告里取数字，不经过大模型，保证数字准；
  - 一句话总评、做得好、要改进：把两份详细报告和谱子交给本机部署的大模型（Qwen3.8，不开思考，约 5 秒），
    让它按固定的 JSON 格式写短句。存成任务文件夹里的 summary.json（另存一份 summary.md 方便直接看）。
"""
import html
import json
import math
import os
import re
import statistics

from openai import OpenAI

PROMPT = """你是教会诗班的视唱老师，学员大多不是学音乐的。下面是电脑对一位学员视唱录音的测量结果，还有这首歌的简谱。
请照下面的样子给学员写点评：先肯定唱得好的地方（要多写、写具体），再写还可以改进的地方（这是最有价值的部分，要写清楚在哪里、怎么练），最后一句下一步建议。
只输出一个 JSON 对象：
{{
  "verdict": "一句话总评，鼓励为主，不超过 30 个字，例如：大部分音都唱准了，节奏也稳，第二遍反复要稳住调。",
  "good": [{{"title": "唱得好的地方，一句短话", "detail": "具体在哪几小节、好在哪里，一两句"}}],
  "improve": [{{"title": "还可以改进的地方，一句短话", "where": "位置，例如：第 13–16 小节（第二遍）",
               "detail": "听起来是怎样的、为什么会这样，一两句", "tip": "怎么练，一句话"}}],
  "next": "下一步建议，一两句话，说最该做的一两件事"
}}

要求：
- good 写 2–5 条，尽量找出真正唱得好的地方：唱准的段落、回到反复开头找准了"1"、低音或高音唱准了、长音唱满了、节奏稳、结尾回到原调等。只写测量结果支持的。
- improve 写 1–4 条，每条都要写清楚在哪里、听起来怎样、怎么练（不要一笔带过）。只谈音高和节奏。
  **如果下面"明显唱错的音"里有内容，improve 的第一条必须先说它们**，而且要像老师当面说的那样用唱名说：
  "第 17 小节的 3 4 唱成了 4 3"（谱上是什么、唱成了什么），不要说"高了几个半音"；同一小节里的几个音合在一条里说。
  名单里不在音阶上的音写成谱上的升降号，例如"唱成了 ♯1""唱成了 低♭7"：照名单写，不要换成旁边的唱名。
  位置只说第几小节（反复段说第几遍），不要用歌词的字来指位置（10-26 你定的：直接说第几小节最好）。
  之后再按重要性写：一段整体唱偏了（心里的"1"变了）、同一个地方反复出错、长短明显不对的音、长音没唱满、个别音程距离不对。
  **说某个音唱长了、唱短了时，位置只能用下面"长短明显不对的音"里列出的**，不许自己推测别的小节；那个列表是空的，就不要点名哪个小节的音长短不对。
  同一小节里前后两个音一长一短、**而且两个都在"长短明显不对的音"里**的，合起来像老师那样说："第 11 小节开头两个 6 唱成了前长后短（像附点），应该一样长"；
  名单里只列了一个音的，就只说那一个，不要推测它前后的音唱长了还是唱短了。
  长音没唱满的位置，用"速度与节奏测量结果"里"长音唱满了吗"那张表里的小节。
  "偏了一点的音"名单里的音（偏 0.55–1.10 个半音，大约一个钢琴键以内）只能说"高了一点""低了一点"，
  **不许说"不少""接近一个全音""唱成了某个音"**，也不要放在 improve 的第一条（第一条留给"明显唱错的音"）；
  零星几个音偏了一点、没有规律的，可以合成一条"零星几个音偏了一点，不必专门练"，让学员放心。
  真没什么可改的就直说"其他地方没问题"，不要硬凑。
- 每条 improve 先分清是哪一种，按这一种给练法：
  · 一段整体唱高了或唱低了（谱子其实读对了，是心里的"1"跑了）→ 在关键处（反复开头、长音之后、换段落）停一下，轻轻唱"3 2 1"重新找准"1"再接着唱；
  · 某个音和前后的音距离不对 → 把这两个音单独慢唱几遍，用钢琴对照；
  · 越唱越高或越唱越低（整首慢慢跑了）→ 唱的时候常回想开头的"1"，在反复开头、长音之后停一下，轻轻唱"3 2 1"对一下；练习时唱完一段用钢琴弹一下"1"，看跑了没有；
  · 同一个音有时唱高、有时唱低（唱稳扣分里的"第几小节的某个音比平常唱的高了 / 低了"）→ 说这一处的这个音比你平常唱它高了（低了），用钢琴弹"1"和这个音，多唱几遍，每次都唱到同一个位置；
  · 长音没唱满（声音提前停了）→ 心里数着拍子，把声音一直送到下一个音开始；可以先用"啊"或哼唱练长音；
  · 某几个音长短不对（唱长了、唱短了，或者一长一短唱成了附点）→ 慢速跟着节拍器拍手念这一小节的节奏，再唱；一样长的音心里数"1 和 2 和"。
  · 电脑量的是每个音有多长，不是进得早还是晚：只说"唱长了""唱短了"，不要说成"抢拍""拖拍""提前收声"。
- **说大白话**：不要出现 Hz、音程、半音、音分、滤波、起音、变异系数、中位数、唱满率、时值比例这些词，也不要写比例数字。
  偏差说成"高了一点""低了一点"（大约一个钢琴键以内）或"高了不少""低了不少"（一个钢琴键以上）；长音说成"只唱了一半的长度"。
  **偏多少一律不写数字**：不要写"约 1.4 个半音""近 1 个半音""0.25 个半音""一个全音"，只说"一点""不少"。
- 位置用"第几小节"，反复段说清"第几遍"；可以引用简谱里的音（例如"4345 6 5"），低音写成"低5"、高音写成"高1"。
- 这首歌{meter}；说"第几拍""数几拍"时不能超过每小节的拍数。
- verdict、good 不能和下面算好的分数矛盾：唱准或唱稳 95 分或更低（不是绿色）时，不要说这一项"非常稳""很准""都在线"。
  **唱稳 95 分或更低时，verdict 和 good 里不许用"稳"形容音高或调**（"调性很稳""调很稳""音准很稳"都不行；节奏可以说稳）。
  "音准测量结果"里的"没有跑调"只是说没有哪一段整体偏到 0.70 以上，不等于唱稳没问题：唱稳以上面的分数和扣分为准。
- 唱稳扣了分的，improve 里要说到每一项扣分（照扣分里写的位置，不要说数字）：
  · "第几小节的某个音比平常唱的高了 / 低了"：照扣分里写的位置说，例如"第 46 小节的 2 比你平常唱的 2 低了不少"，高低照扣分里写的说，不要说反；几处可以合成一条；
  · "越唱越高""越唱越低"：说整首唱着唱着慢慢跑高了（跑低了），到后面比开头高了（低了）；
    和"某一段整体唱高 / 唱低""第二遍整体跑高"是同一件事的，合成一条说，不要写两条；不要写"高了 3 个多半音"这样的数字，说"高了不少"；
  · "调突然变了"：说在第几小节调一下子变了。
- 只用测量结果里有的事实，不要编造；不要提"上次""以前"（没有以前的记录）；不要谈速度快慢。
- "测不准"的、没测到的音不要提。用"你"称呼学员，语气像老师鼓励学生。

==== 已经算好的（会显示在点评上方。点评里的说法要和它们完全一致：上面说"高了一点"就不能写成"高了不少"；不要另外写"多少个音里唱准了多少个"这类数字）====
{mets}

==== 明显唱错的音（电脑已换算成唱名；已扣掉附近几个小节一起偏的部分，只剩和前后音距离不对的音；整段唱偏了看"音准测量结果"；没有就是没有）====
{wrong}

==== 偏了一点的音（偏 0.55–1.10 个半音，大约一个钢琴键以内；只能说"高了一点 / 低了一点"；没有就是没有）====
{slight}

==== 长短明显不对的音（电脑测的，已扣掉整体快慢；没有就是没有）====
{rwrong}

==== 简谱（每行一个小节）====
{score}

==== 音准测量结果 ====
{pitch}

==== 速度与节奏测量结果 ====
{rhythm}
"""

# 名词解释（取自 v2 综合报告的基本概念）：放在结果页和 PDF 最后的附录里
GLOSSARY = ('<p><b>半音</b>：钢琴上相邻的两个键（包括黑键）差一个半音。偏差到 0.55 个半音以上算"偏了"（谱上标黄，1.10 以上标红）；一般人能听出 0.30–0.50 个半音的偏差。正文里的"高了一点"大约是一个键以内，"高了不少"是一个键以上。</p>'
            '<p><b>Hz（赫兹）</b>：声音每秒振动多少次，越高的音数字越大。唱的"1"是多少 Hz，就是你这次"1"起得多高。</p>'
            '<p><b>唱准和唱稳</b>：<b>唱准</b>看每个音唱对了没有——和前后的音比偏了多少，谱子上的黄色、红色就是它；<b>唱稳</b>看前后唱得一样不一样——同一个音每次唱得一样吗（谱上紫色的 ↑↓ 是扣分的那个音唱得最高、最低的两次），心里的“1”有没有慢慢跑或突然变（曲线下面每小节的小柱子、谱上的橙色括线）。</p>'
            '<p><b>长音唱满</b>：声音保持到谱上规定的长度。"只唱了7成"就是只保持了七成时间就停了。</p>'
            '<p><b>电脑做不到的</b>：太轻、太短的低音可能测不到；不评价音色、气息和感情；反复出现的问题才可靠，个别一个音可能是测量误差。</p>')
HOWTO = '<details class="howto"><summary>怎么看这些结果？</summary><p><b>半音</b>：钢琴上相邻的两个键（包括黑键）差一个半音。偏差到 0.55 个半音以上算问题；一般人能听出 0.30–0.50 个半音的偏差。</p><p><b>两种音准问题</b>：<b>整体跑调</b>是一段里的音一起偏高或偏低，说明心里的"1"变了，要在关键处重新找"1"；<b>音程不准</b>是某个音和前后音的距离不对，要把这两个音单独慢慢练。</p><p><b>长音唱满</b>：声音保持到谱上规定的长度。"只唱了7成"就是只保持了七成时间就停了。</p><p><b>电脑做不到的</b>：太轻、太短的低音可能测不到；不评价音色、气息和感情；反复出现的问题才可靠，个别一个音可能是测量误差。</p></details>'
HOWTO_PDF = HOWTO.replace('<details class="howto"><summary>', '<h3>').replace('</summary>', '</h3>').replace('</details>', '')

NOTE = re.compile(r"([0-7])([_']*):([\d.]+)")
DIGITS = {"_": "低", "__": "倍低", "'": "高", "''": "倍高"}


def score_lines(path):
    """谱子文件 → ["第1小节：5654 3432", ...]（低音写"低5"，按拍分组）"""
    out, n = [], 0
    for line in open(path, encoding="utf-8"):
        line = line.split("#")[0].strip()
        if not line or re.match(r"^[a-z_]+\s*:", line):
            continue
        n += 1
        groups, cur, t = [], "", 0.0
        for d, mark, dur in NOTE.findall(line):
            name, dur = DIGITS.get(mark, "") + d, float(dur)
            t += dur
            if dur >= 1:                                       # 一拍或更长的音单独成组：1·、1 -
                if cur:
                    groups.append(cur)
                    cur = ""
                groups.append(name + "·" if dur % 1 else name + " -" * (int(dur) - 1))
                continue
            cur += name
            if abs(t - round(t)) < 1e-6:                       # 一拍满了，空一格
                groups.append(cur)
                cur = ""
        if cur:
            groups.append(cur)
        rep = "（反复开始）" if "|:" in line else ""
        rep += "（反复结束，回到反复开始再唱一遍）" if ":|" in line else ""
        out.append(f"第{n}小节：{' '.join(groups)}{rep}")
    return out


def read(path):
    return open(path, encoding="utf-8").read() if os.path.exists(path) else ""


def clean_report(path):
    text = read(path)
    return re.sub(r"## 图\n.*", "", text, flags=re.S).strip() or "（没有）"


def section(text, start, end=None):
    """报告里从标题 start 到下一个 ## 标题之间的文字"""
    i = text.find(start)
    if i < 0:
        return ""
    j = text.find("\n## ", i + len(start))
    return text[i:j if j > 0 else None]


def table_rows(text):
    """markdown 表格的数据行（去掉表头和分隔线）→ [[格子, ...], ...]"""
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in text.splitlines() if ln.strip().startswith("|")]
    return [r for r in rows[1:] if not re.fullmatch(r"[-: ]+", "".join(r))]


DEGREE = {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9, "7": 11}
NAME_OF = {v: k for k, v in DEGREE.items()}


def _label_rel(label):
    """报告里的唱名（"低6""高1""#4""低#5""b7"）→ 相对于"1"的半音数。
    11-04 以前只认"升""降"两个字，notes.csv 里写的是 #、b：谱上带升降号的音，"唱成了"差一个半音"""
    oct_ = -label.count("低") - 2 * label.count("倍低") + label.count("高") + 2 * label.count("倍高")
    acc = 1 if any(c in label for c in "升#♯") else -1 if any(c in label for c in "降b♭") else 0
    d = label.strip("低高倍升降#b♯♭")[-1:]
    if d not in DEGREE:
        return None
    return DEGREE[d] + acc + 12 * oct_


OCT_NAME = {-2: "倍低", -1: "低", 0: "", 1: "高", 2: "倍高"}


def _rel_name(rel, up):
    """半音数 → 像唱成了哪个音（11-04 你定的：可以说升降，写谱上的符号）。按最近的半音：在音阶上的照唱名说，例如 低6、4、高1；
    不在音阶上的，唱高了（up）说"升"下面那个音、唱低了说"降"上面那个音，例如 1 高了一个半音是 ♯1，5 低了一个半音是 ♭5，低♭7。
    10-26 起只说最近的音阶音：2 高了 1.2 说成"唱成了 3"，其实离 3 还差 0.8（红音里约三分之一说的不是唱的那个音）。
    正好在两个半音中间时取音阶上的；两个都在音阶上（3 和 4、7 和高 1）取低的"""
    lo, hi = math.floor(rel), math.ceil(rel)
    r = lo if rel - lo < hi - rel else hi if hi - rel < rel - lo else lo if lo % 12 in NAME_OF else hi
    o, k = divmod(r, 12)
    pre = OCT_NAME[o] if -2 <= o <= 2 else "低" * -o if o < 0 else "高" * o
    if k in NAME_OF:
        return pre + NAME_OF[k]
    return pre + ("♯" + NAME_OF[k - 1] if up else "♭" + NAME_OF[k + 1])


def lyric_lookup(score_file):
    """谱子里的歌词 → 函数 (小节号, 第几遍, 第几个有音高的音) → 字（没有歌词返回 ""）"""
    try:
        import jianpu
        bars = jianpu.parse(score_file) if score_file and os.path.exists(score_file) else []
    except Exception:  # noqa: BLE001
        bars = []
    if not any(b.get("lyrics") for b in bars):
        return lambda bar, ps, k: ""

    def look(bar, ps, k):
        if not (1 <= bar <= len(bars)):
            return ""
        b = bars[bar - 1]
        lyr = b.get("lyrics") or []
        if not lyr:
            return ""
        line = lyr[min(max(ps, 1) - 1, len(lyr) - 1)]
        pitched = [i for i, n in enumerate(b["notes"]) if n[1] != "0"]
        if not (1 <= k <= len(pitched)):
            return ""
        i = pitched[k - 1]
        w = line[i] if i < len(line) else ""
        while w == "-" and i > 0:                            # 拖腔：用前面那个字
            i -= 1
            w = line[i] if i < len(line) else ""
        return w.strip("，。！？、；：,.!?…")
    return look


def slight_notes(job_dir):
    """偏了一点的音（谱上黄色：扣掉附近整体偏移后 0.55 到 1.10 个半音，note_grade 的 off）：["第4小节第1个音：谱上 1，低了一点（0.80 个半音）", ...]。
    10-26：以前只给模型"明显唱错的音"（1.2 以上），这些音模型只能从报告里的数字自己判断，把低 0.8 说成"低了不少（接近一个全音）"。
    10-28 起和谱子上的黄色、"唱准"扣分一个标准（原来 0.7–1.2）；测量可疑的小节、太短的音不列"""
    out, idx = [], {}
    for row, g in note_grades(job_dir):
        key = (row.get("小节"), row.get("第几遍"))
        idx[key] = idx.get(key, 0) + 1
        if g == "off":
            dev = _num(row.get("扣掉小节整体偏移后(半音)"))
            ps = f"（第{row['第几遍']}遍）" if row.get("第几遍") not in (None, "", "1") else ""
            out.append(f"第{row['小节']}小节{ps}第{idx[key]}个音：谱上 {row.get('谱子上的音') or ''}，"
                       f"{'高' if dev > 0 else '低'}了一点（{abs(dev):.2f} 个半音）")
    return out


def meter_text(score_file):
    """拍号说成一句话给模型："每小节 3 拍（3/4 拍）"；读不到返回"拍号见简谱"（10-26：3/4 拍的歌，模型写了"占满第四拍"）"""
    try:
        m = re.search(r"^beats_per_bar\s*:\s*([\d.]+)", open(score_file, encoding="utf-8").read(), re.M)
        b = float(m.group(1))
    except (OSError, TypeError, AttributeError, ValueError):
        return "拍号见简谱"
    return f"{b:g}/8 拍（每小节 {b:g} 个八分音符）" if b in (6, 9, 12) else f"每小节 {b:g} 拍（{b:g}/4 拍）"


def wrong_notes(job_dir, score_file=None):
    """明显唱错的音（和谱子差了接近一个音或更多），换算成唱名：["第17小节第6个音：谱上 3，唱成了 4（高了 1.7 个半音）", ...]"""
    return [t for bad, t in note_marks(job_dir, score_file).values() if bad]


def note_marks(job_dir, score_file=None):
    """每个测到了的音：{"第17小节第6个音": (是不是明显唱错, 说明)}，按谱子顺序。没测到的音不在里面
    （"和以前比"要分清"这次唱对了"和"这次没测到"）"""
    p = os.path.join(job_dir, "notes.csv")
    if not os.path.exists(p):
        return {}
    import csv
    out, idx = {}, {}
    with open(p, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    grade = {id(r): g for r, g in note_grades(job_dir, rows)}   # 测量可疑的小节、太短的音当没测到（10-28，见 note_grade）
    for row in rows:
        key = (row.get("小节"), row.get("第几遍"))
        idx[key] = idx.get(key, 0) + 1
        if grade.get(id(row)) in (None, "short", "glitch"):
            continue
        # 扣掉附近（这一小节和前后各一小节）整体偏移后的偏差（和"唱准的音"、谱子上的红色一样）：整段跑调（心里的"1"变了）不算唱错音，
        # 那是音准测量结果里"各段整体偏移"讲的事。10-23 以前用的是相对整首的偏差，跑了调的人开头一大片都被列成唱错
        try:
            dev = float((row.get("扣掉小节整体偏移后(半音)") or row.get("偏差(半音)") or "").replace("+", ""))
        except ValueError:
            continue
        label = (row.get("谱子上的音") or "").replace("#", "♯").replace("b", "♭")   # 升降号和"唱成了 ♯1"一样写符号（11-04）
        rel = _label_rel(label)
        if rel is None:
            continue
        ps = f"（第{row['第几遍']}遍）" if row.get("第几遍") not in (None, "", "1") else ""
        # 位置只说第几小节第几个音，不带歌词（10-26 你定的：用歌词定位没有必要，直接说第几小节最好）
        name = f"第{row['小节']}小节{ps}第{idx[key]}个音"
        if grade[id(row)] != "bad":                              # 明显唱错 = 谱上红色（1.10 以上，note_grade；11-04 起，原来 1.20）
            out[name] = (False, f"{name}：谱上 {label}")
        else:
            out[name] = (True, f"{name}：谱上 {label}，唱成了 {_rel_name(rel + dev, dev > 0)}（{'高' if dev > 0 else '低'}了 {abs(dev):.2f} 个半音）")
    return out


def compare_notes(cur, prev, older):
    """程序把明显唱错的音分好类（模型只负责措辞，不自己比）。cur、prev、older[i] 都是 note_marks 的结果，older 按先后、带次数：
    [(第几次, marks), ...]。返回 {"better": [...], "still": [...], "again": [...], "new": [...]}，每条是给模型看的说明"""
    out = {"better": [], "still": [], "again": [], "new": []}
    bad = lambda m, k: k in m and m[k][0]
    for k, (now_bad, text) in cur.items():
        if not now_bad:
            if bad(prev, k):
                out["better"].append(f"{prev[k][1]}；这一次唱准了")
            continue
        before = [n for n, m in older if bad(m, k)]
        if bad(prev, k):
            out["still"].append(f"{text}；上一次也错了")
        elif k in prev and before:                           # 上一次是对的，更早错过：改好过又犯
            out["again"].append(f"{text}；上一次唱对了，第{before[-1]}次错过")
        elif before:                                         # 上一次没测到，更早错过
            out["still"].append(f"{text}；第{before[-1]}次也错过")
        else:
            out["new"].append(f"{text}；以前每次都没有错")
    return out


def unison_count(job_dir):
    """有伴奏时"和伴奏同音、测不出"的音有几个（notes.csv 的备注列）"""
    p = os.path.join(job_dir, "notes.csv")
    if not os.path.exists(p):
        return 0
    import csv
    with open(p, encoding="utf-8-sig") as fh:
        return sum(1 for row in csv.DictReader(fh) if (row.get("备注") or "") == "伴奏同音")


def accuracy(job_dir):
    """(测到的音数, 唱准的音数)：唱准 = 谱子上没标黄、红的音（note_grade 不是 off / bad，和"唱准"扣分一个标准，10-28；
    以前是扣掉附近整体偏移后 0.7 以内，调突然变了的音不算）"""
    gs = [g for _, g in note_grades(job_dir) if g]
    return len(gs), sum(g not in ("off", "bad") for g in gs)


GREEN = 0.9   # 音准、节奏变绿的线：唱准的音、长短准的音都要九成以上（10-21 你定的；10-20 是 80%，原来 70%）。指标框、历史表、对比都用它


FILL = 0.8    # 长音唱满的线：中位数要唱满八成（判断也按显示出来的百分数，见 passes）


SCORE_OK, SCORE_BAD = 95, 85   # 分数的颜色（10-30 你定的）：超过 95 分绿，85–95 分黄，不到 85 分红。唱准、唱稳、节奏，结果页、历史表都用它


def score_level(v):
    """分数（0–100）→ "ok"（绿）/ "warn"（黄）/ "bad"（红）"""
    return "ok" if v > SCORE_OK else "warn" if v >= SCORE_BAD else "bad"


def score_color(v):
    """历史表、两次对比里分数的字色（和结果页的卡片同一个标准）"""
    return {"ok": "#2b8a3e", "warn": "#e67700", "bad": "#e03131"}[score_level(v)]


def pct(frac):
    """比例 → 页面上显示的百分数（整数）"""
    return round(frac * 100)


def passes(frac):
    """够不够变绿：按**显示出来的**百分数判断（10-22，边界值分析想到的）——原来按没取整的比例判断，
    89.6% 显示成"90%"却因为 0.896 < 0.9 是黄的，又是"数字和颜色对不上"。网页、历史表、指标框都用它"""
    return pct(frac) >= pct(GREEN)


# 音准扣分（10-28 你定的，见 AI_professor/16）：唱准、唱稳各从 100 分往下扣，每扣 1 分都是一条说得出在哪里、能练的问题。
# 以前只有"唱准的音"的比例：学员庚《到主前》第 11–13 小节唱高了约 0.5、第 14 小节一下子掉回来，每个音单看都在 0.7 以内，就是 100%
OFF_NOTE = 0.55       # 唱偏的音：扣掉附近的调以后偏这么多个半音以上（一般人听得出来）。有这样的音的小节，一个小节扣 1 分（第几遍分开算）。
                      # 10-28 你定的 0.550：原来 0.5，偏差只存一位小数，0.45 也显示成 0.5、算偏音（学员甲反复版扣了 22 个小节，16 个正好 0.5）；
                      # 一位小数的老结果，≥ 0.55 正好就是显示 0.6 起，和两位小数一样判
MIN_NOTE_LEN = 0.15   # 短于这么多秒的音不算偏音（也不算进唱名总偏）：太短，听不出高低，测出来的音高也靠不住，扣分没有价值（10-28 你定的）
PT_STEP = 0.25        # 唱名总偏、调突然变了、和伴奏不在一个调：每这么多个半音扣 1 分
BIAS_MIN = 0.25       # 唱名总偏：同一个唱名至少 5 个音，平均偏这么多以上（每个音最多按 1 个半音算）
# 唱稳按文献（11-04 你定的，见 AI_professor/26）：唱准是均值那一半（偏音、总偏），唱稳是散开和跑调。10-28 的"调走了"（最高到最低 1 个半音以内不扣）
# 太宽，85 份里 58 份唱稳 100 分
SPREAD_OK = 0.22      # 散开：同一个谱上的音每次唱得差多少（Pfordresher 2010 的"精确度"，各减本组平均后的合并标准差）。职业歌手约 0.22（Vurma & Ross 2006）
SPREAD_STEP = 0.01    # 以内不扣，每多这么多扣 1 分
SPREAD_N = 5          # 同一个谱上的音至少这么多个才算（3 和高3、4 和 ♯4 分开）；每个音最多按 1 个半音算（和唱名总偏一样，一个测错的音不至于把散开拉得很大）
DRIFT_FREE = 0.3      # 跑调：最后三分之一的小节和开头三分之一比，调差了多少（Mauch 2014 的 D：第三遍和第一遍比）。职业歌手同一段唱两遍约差 0.3（Dalla Bella 2007）
DRIFT_STEP = 0.05     # 以内不扣，每多这么多扣 1 分
DRIFT_P = 0.05        # 各小节的调对小节顺序直线拟合（Mauch 的 DL），斜率的 p 值小于这个才算：整首确实在往一个方向走，不是来回晃
ACC_MIN = 0.3         # 跟伴奏唱：整体和录音里的钢琴差这么多以上才扣（差得最多也只有半个半音：再多就离下一个键更近了）
GLITCH = 1.5          # 测量可疑的小节：整体偏移和前后两小节都差这么多以上，多半是测错了，这一小节不算
ON_PITCH = ("偏音", "总偏", "伴奏")     # 扣"唱准"的几项；"突变"、"跑调"、"散开"扣"唱稳"


def _num(x):
    try:
        return float(str(x).replace("+", ""))
    except ValueError:
        return None


def short_rows(job_dir, rows):
    """notes.csv 里太短（不到 MIN_NOTE_LEN 秒）的音：{id(row), ...}。每个音多长看曲线数据（curve.json）里这个音的起止，
    按同一小节、同一遍、开始时间对上；没有曲线数据就当都不短。
    直接读 curve.json、不现算（历史表、管理员页一页要看很多个结果），按文件修改时间记住每个音的起止"""
    p = os.path.join(job_dir, "curve.json")
    try:
        mt = os.path.getmtime(p)
        if _SPANS.get(p, (None,))[0] != mt:
            with open(p, encoding="utf-8") as fh:
                _SPANS[p] = (mt, [(n[0], n[1], n[3], n[4]) for n in json.load(fh).get("notes") or []])
        cnotes = _SPANS[p][1]
    except (OSError, ValueError, IndexError, TypeError):
        return set()
    return {id(r) for r in rows if _is_short(r, cnotes)}


_SPANS = {}   # curve.json → (修改时间, [(开始秒, 结束秒, 小节, 第几遍), ...])


def _is_short(r, cnotes):
    t, b, p = _num(r.get("开始时间(秒)")), r.get("小节"), r.get("第几遍") or "1"
    if t is None:
        return False
    for t0, t1, nb, npas in cnotes:
        if str(nb) == b and str(npas) == p and abs(t0 - t) < 0.03:
            return t1 - t0 < MIN_NOTE_LEN
    return False


def bar_medians(rows):
    """notes.csv 的行 → (按唱的先后排的 [(小节, 第几遍), ...], 每小节各音偏差的中位数, 测量可疑的小节 {(小节, 第几遍), ...})。
    测量可疑：中位数和前后两小节都差 GLITCH 以上，多半是测错了——扣分、给写总评的模型的"明显唱错 / 偏了一点的音"都不算它
    （10-28：原唱第 25 小节扣分里没算，总评却说"第 25 小节的 5 唱成了高 2"）"""
    order, off = [], {}
    for r in rows:
        a, b = _num(r.get("偏差(半音)")), _num(r.get("扣掉小节整体偏移后(半音)"))
        if a is None or b is None:
            continue
        k = (int(r["小节"]), int(r.get("第几遍") or 1))
        off.setdefault(k, []).append(a)
        if k not in order:
            order.append(k)
    med = [statistics.median(off[k]) for k in order]
    return order, med, {order[i] for i in range(1, len(order) - 1) if abs(med[i] - med[i - 1]) > GLITCH and abs(med[i] - med[i + 1]) > GLITCH}


def _glitch(rows):
    """测量可疑的小节，键和 notes.csv 一样是字符串：{("25", "1"), ...}"""
    return {(str(b), str(p)) for b, p in bar_medians(rows)[2]}


BAD_NOTE = 1.1        # 偏得多（谱子、曲线上红色；给写总评的模型的"明显唱错的音"）：1.10 个半音以上，超过了一个钢琴键（11-04 你定的）。
                      # 10-28 定的是 1.20：偏 1.1–1.2 的音已经超过一个键，却标黄、说"高了一点"，和名词解释里"一个键以内才说一点"对不上；
                      # 0.1 是测量的余量（pYIN 的音高 0.1 个半音一档）。红、黄扣分一样，分数不变；过去 97 份结果里 54 个音由黄变红


def note_grade(x, short=False, glitch=False):
    """一个音准不准（10-28 你定的：谱上标的音就是扣了分的音）。谱子、曲线、PDF 上的颜色，"唱准的音"，"偏了一点 / 明显唱错"名单，
    报告第三节"音程有问题的音"，"唱准"扣分里的"唱偏的音"都按它。x = 扣掉附近整体偏移后的偏差（notes.csv，10-28 起两位小数）。
    None 没测到；"short" 太短（不到 MIN_NOTE_LEN 秒）、"glitch" 测量可疑的小节：不扣分，也不标颜色；
    调突然变了的那几小节（10-28 你定的）：整段一起偏的那一下只扣唱稳、谱上括线标；x 是和这一段自己比的（analyze_singing 不再按旁边的调重判），
    段里真唱错的音照常算（以前按旁边的调重判，三小节一起高了就唱准扣 3 分、唱稳又扣 5 分，同一件事扣两次）；
    "bad" BAD_NOTE 以上（红）；"off" OFF_NOTE 以上（黄）；"ok" 唱准了"""
    if x is None:
        return None
    if short or glitch:
        return "short" if short else "glitch"
    return "bad" if abs(x) >= BAD_NOTE else "off" if abs(x) >= OFF_NOTE else "ok"


def note_grades(job_dir, rows=None):
    """notes.csv 每一行准不准：[(行, note_grade 的等级), ...]，按 notes.csv 的顺序；没有 notes.csv 是 []。rows：已经读好的行"""
    if rows is None:
        import csv
        try:
            with open(os.path.join(job_dir, "notes.csv"), encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
        except OSError:
            return []
    skip, short = _glitch(rows), short_rows(job_dir, rows)
    return [(r, note_grade(_num(r.get("扣掉小节整体偏移后(半音)") or ""), id(r) in short,
                           (r.get("小节"), r.get("第几遍") or "1") in skip)) for r in rows]


def grade_marks(marks, job_dir):
    """谱子上每个音的颜色（10-28）：score_edit.note_marks 的结果里每次测量加 g = note_grade 的等级（jianpu.js、scoreview.js 看它）。
    和 note_marks 一样按 notes.csv 的顺序数"这一小节（这一遍）第几个音" """
    idx = {}
    for r, g in note_grades(job_dir):
        try:
            k = (int(r["小节"]), int(r["第几遍"]))
        except (KeyError, ValueError):
            continue
        i = idx.get(k, 0)
        idx[k] = i + 1
        for m in marks.get(f"{k[0]}-{i}", []):
            if m.get("pass_") == k[1]:
                m["g"] = g
    return marks


def interval_md(job_dir):
    """音准报告第三节"音程有问题的音"的正文（markdown 的行）：10-28 起就是"唱准"扣分里"唱偏的音"、谱上黄 / 红的音（note_grade），
    偏差两位小数。analyze_singing.write_report 写报告时调它（那时这次的 notes.csv、curve.json 已经写好）"""
    rows = note_grades(job_dir)
    L = [f"和前后的音比（把附近——这一小节和前后各一小节——的整体偏移扣掉以后），偏到 {OFF_NOTE:.2f} 个半音以上的音："
         f"就是“唱准”扣分里“唱偏的音”，谱子上标黄（{BAD_NOTE:.2f} 以上标红）。不到 {MIN_NOTE_LEN:g} 秒的音、测量可疑的小节不算；调突然变了时整段一起偏的那一下算在唱稳里，不算这里。"
         "这类错误说明这个音和前后音的距离没唱对（不是整体跑调）。\n"]
    bad = [(r, _num(r.get("扣掉小节整体偏移后(半音)"))) for r, g in rows if g in ("off", "bad")]
    if bad:
        L.append("| 时间 | 小节 | 第几遍 | 谱子上的音 | 偏差（半音） | 唱的频率 |")
        L.append("|---|---|---|---|---|---|")
        for r, x in bad:
            t, hz = _num(r.get("开始时间(秒)")), _num(r.get("实唱(Hz)"))
            L.append(f"| {'—' if t is None else f'{t:.1f}s'} | {r.get('小节')} | {r.get('第几遍') or 1} | {r.get('谱子上的音') or ''} | "
                     f"{'偏高' if x > 0 else '偏低'} {abs(x):.2f} | {'—' if hz is None else f'{hz:.0f} Hz'} |")
    else:
        L.append("没有发现明显的音程错误 ✓")
    L.append("")
    miss = sum(1 for r, _ in rows if not (r.get("实唱(Hz)") or "").strip())
    if miss:
        L.append(f"另有 {miss} 个音没有测到（可能唱得太轻、被杂音盖住，或者漏唱了）。\n")
    return L


def pitch_points(job_dir, only_pass=None):
    """音准扣分：{"zhun": 唱准, "wen": 唱稳, "items": [(哪一项, 位置和情况, 扣几分), ...], "skip": [测量可疑、没算的小节]}；
    测到的音不到 10 个返回 None。哪一项："偏音"、"总偏"、"伴奏"扣唱准，"突变"、"跑调"、"散开"扣唱稳。
    only_pass：整首唱了几遍时只算第几遍（"唱了几遍"那一框，10-28：原来还写旧的唱准率 93%，和旁边的 79 分对不上）"""
    import csv
    import math
    try:
        with open(os.path.join(job_dir, "notes.csv"), encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        return None
    if only_pass:
        rows = [r for r in rows if int(r.get("第几遍") or 1) == only_pass]
    got = [(r, _num(r.get("偏差(半音)")), _num(r.get("扣掉小节整体偏移后(半音)"))) for r in rows]
    got = [(r, a, b) for r, a, b in got if a is not None and b is not None]
    if len(got) < 10:
        return None
    key = lambda r: (int(r["小节"]), int(r.get("第几遍") or 1))
    order, med, skip = bar_medians(rows)
    grade = {id(r): g for r, g in note_grades(job_dir, rows)}   # 测量可疑的小节、太短的音不算（10-28，note_grade）
    use = [(r, b) for r, _, b in got if grade.get(id(r)) in ("ok", "off", "bad")]
    twice = len({p for _, p in order}) > 1
    where = lambda k: f"第 {k[0]} 小节" + (f"（第{k[1]}遍）" if twice else "")
    pts = lambda x: int(abs(x) / PT_STEP + 0.5)
    hl = lambda x: "高" if x > 0 else "低"
    items, bars, deg, calc = [], {}, {}, {}
    for r, x in use:
        if note_grade(x) in ("off", "bad"):   # 唱偏的音就是谱上黄、红的音（10-28，note_grade）。后三项给明细里写怎么算的：应唱、实唱 Hz，和全曲的"1"比偏多少（偏差 − 附近几小节整体 = x）
            bars.setdefault(key(r), []).append((r.get("谱子上的音") or "", x, _num(r.get("应唱(Hz)")), _num(r.get("实唱(Hz)")), _num(r.get("偏差(半音)"))))
        d = (r.get("谱子上的音") or "")[-1:]
        if d in "1234567":
            deg.setdefault(d, []).append(max(-1.0, min(1.0, x)))
    for k in sorted(bars, key=order.index):
        t = where(k) + "：" + "、".join(f"{n} 唱{hl(x)}了 {abs(x):.2f} 个半音" for n, x, *_ in bars[k])
        items.append(("偏音", t, 1))
        calc[t] = [(n, x, a, b, dv) for n, x, a, b, dv in bars[k]]
    for d, v in sorted(deg.items()):
        m = sum(v) / len(v)
        if len(v) >= 5 and abs(m) >= BIAS_MIN and pts(m):
            items.append(("总偏", f"{d} 总是唱{hl(m)}，平均{hl(m)} {abs(m):.2f} 个半音", pts(m)))
    acc = [12 * math.log2(s / a) for r in rows for s, a in [(_num(r.get("实唱(Hz)")), _num(r.get("伴奏此刻(Hz)")))] if s and a and s > 0 and a > 0]
    if len(acc) >= 10:
        mu = statistics.median(x - round(x) for x in acc)
        if abs(mu) >= ACC_MIN and pts(mu):
            items.append(("伴奏", f"整首比伴奏{hl(mu)} {abs(mu):.2f} 个半音", pts(mu)))
    for s in re.findall(r"\*\*调突然变了：\*\* (.+?) ⚠️", section(read(os.path.join(job_dir, "report.md")), "## 一")):
        m = re.search(r"一下子(?:比前(?:面|后|两小节))?[高低掉升]了约 ([\d.]+) 个半音", s)
        if only_pass and int(slip_bars(s)[2] or 1) != only_pass:
            continue
        if m and pts(float(m.group(1))):
            items.append(("突变", s.partition("：")[0], pts(float(m.group(1)))))
    gk = [k for k in order if k not in skip]                  # 各小节的调（曲线下面每小节的小柱子），按唱的先后
    v = [m for k, m in zip(order, med) if k not in skip]
    q = len(v) // 3
    drift = statistics.median(v[-q:]) - statistics.median(v[:q]) if q >= 2 else 0.0
    p = int((abs(drift) - DRIFT_FREE) / DRIFT_STEP + 0.5) if abs(drift) > DRIFT_FREE else 0
    pv = _trend_p(v) if p else 1.0
    drift_info = None
    if p and pv < DRIFT_P:
        items.append(("跑调", f"越唱越{hl(drift)}：最后三分之一比开头{hl(drift)}了 {abs(drift):.2f} 个半音", p))
        drift_info = dict(head=(gk[0], gk[q - 1]), tail=(gk[-q], gk[-1]), h=statistics.median(v[:q]), t=statistics.median(v[-q:]),
                          d=drift, p=pv, lose=p, twice=twice)            # 明细里的算式（11-04 你说唱稳每扣 1 分都要说明白）
    pos, cnt = {}, {}                                          # 每个音是这一小节（这一遍）第几个：谱上标 ↑↓ 用，和 grade_marks 一样数
    for r in rows:
        try:
            k = (int(r["小节"]), int(r["第几遍"]))
        except (KeyError, ValueError):
            continue
        pos[id(r)], cnt[k] = cnt.get(k, 0), cnt.get(k, 0) + 1
    grp = {}
    for r, x in use:
        lab = (r.get("谱子上的音") or "").replace("#", "♯").replace("b", "♭")
        if lab and lab[-1] in "1234567":
            grp.setdefault(lab, []).append((x, key(r), grade.get(id(r)), pos.get(id(r))))
    ss = df = 0
    each, place = [], {}                                       # 每个音平常唱多少、散开多少；每一处（同一小节、同一遍的同一个音）离平常差多少
    for lab, g in grp.items():
        if len(g) < SPREAD_N:
            continue
        c = [max(-1.0, min(1.0, x)) for x, *_ in g]
        m = sum(c) / len(c)
        s2 = sum((y - m) ** 2 for y in c)
        ss, df = ss + s2, df + len(c) - 1
        each.append((lab, len(c), m, math.sqrt(s2 / (len(c) - 1)), s2))
        for (x, k, gr, ps), y in zip(g, c):
            place.setdefault((lab, k), []).append((y - m, x, gr, ps, m, len(c)))
    spts = lambda s: int((s - SPREAD_OK) / SPREAD_STEP + 0.5) if s > SPREAD_OK else 0
    sd = math.sqrt(ss / df) if df else 0.0
    p = spts(sd)
    spread = None
    if p:
        # 11-04 你说要把 −5 拆成一条一条、每条说清楚在哪里怎么改：离平常差得最多的地方先算，把它唱到和平常一样（散开里那一项就没了），
        # 散开一路降下来，每降一分，就是刚才那几处的。一般一处 1 分；偏得特别多的一处可能 2 分以上（散开是平方，偏得越多分量越重）
        parts, cur, left, sd0, buf = [], p, ss, sd, []
        for (lab, k), occ in sorted(place.items(), key=lambda kv: -sum(o[0] ** 2 for o in kv[1])):
            left -= sum(o[0] ** 2 for o in occ)
            buf.append((lab, k, occ))
            sd1 = math.sqrt(max(left, 0) / df)
            if spts(sd1) < cur:
                parts.append(dict(lose=cur - spts(sd1), places=buf, sd0=sd0, sd1=sd1))
                buf, cur, sd0 = [], spts(sd1), sd1
            if not cur:
                break
        say = lambda lab, k, occ: (f"{where(k)}的 {lab}" + (f"（{len(occ)} 次）" if len(occ) > 1 else " ")
                                   + f"比平常唱的 {lab} {hl(max(occ, key=lambda o: abs(o[0]))[0])}了 {max(abs(o[0]) for o in occ):.2f} 个半音")
        for pt in parts:
            pt["text"] = "；".join(say(*pl) for pl in pt["places"])
            items.append(("散开", pt["text"], pt["lose"]))
        spread = dict(all=sd, ss=ss, df=df, lose=p, twice=twice, each=sorted(each, key=lambda t: -t[3]), parts=parts)
    lose = lambda on: sum(p for c, _, p in items if (c in ON_PITCH) == on)
    return dict(zhun=max(0, 100 - lose(True)), wen=max(0, 100 - lose(False)), items=items, skip=[where(k) for k in order if k in skip], calc=calc,
                spread=spread, drift=drift_info)


def _note_name(lab):
    """谱上的音，英文页面换成 high 1 / low 6 这样"""
    from i18n import is_en
    if is_en():
        from report_en import note_label
        return note_label(lab)
    return lab


def _bar_name(k, twice):
    """(小节, 第几遍) → "第 12 小节（第2遍）"（英文 bar 12 (time 2)）"""
    from i18n import tr
    return tr(f"第 {k[0]} 小节" + (f"（第{k[1]}遍）" if twice else ""))


_sg = lambda v: f"{v:+.2f}".replace("-", "−")


def spread_head(sp):
    """散开那几条上面先写一次（11-04 你问 0.29 是怎么从各个音算出来的）：每个音平常唱多少、散开多少；合起来的公式和代进去的数；
    比 0.22 多多少、一共扣几分"""
    from i18n import T
    return [T("每个音你平常唱多少、散开多少：{list}", list=T("；").join(
                T("{note}（{n} 次）平常 {m}、散开 {s}", note=_note_name(lb), n=n, m=_sg(m), s=f"{s:.2f}") for lb, n, m, s, _ in sp["each"])),
            T("合起来的散开 = √(每个音每次离平常的差，平方后全部加起来 ÷ 每个音的“次数 − 1”加起来) = √({ss} ÷ {df}) = {s}（次数多的音分量大）",
              ss=f"{sp['ss']:.2f}", df=sp["df"], s=f"{sp['all']:.2f}"),
            T("{s} 比 {ok} 多 {d}，每多 0.01 扣 1 分：一共扣 {p} 分。下面每一条是一处这次唱得和平常不一样的地方，把它唱到和平常一样，就少扣那几分",
              s=f"{sp['all']:.2f}", ok=f"{SPREAD_OK:.2f}", d=f"{sp['all'] - SPREAD_OK:.2f}", p=sp["lose"])]


def spread_part_lines(sp, pt):
    """散开的一条（一处或几处）下面：你平常唱这个音是多少、这里唱了多少（标黄、标红的注明）；改好这里散开降多少、少扣几分"""
    from i18n import T
    one = lambda o: (_sg(o[1]) + (T("（黄）") if o[2] == "off" else T("（红）") if o[2] == "bad" else "")
                     + (T("（按 1 算）") if abs(o[1]) > 1 else ""))
    out = [T("你平常唱 {note} 是 {m}（{n} 次的平均），{where}唱的是 {x}", note=_note_name(lab), m=_sg(occ[0][4]), n=occ[0][5],
             where=_bar_name(k, sp["twice"]), x=T("、").join(one(o) for o in occ)) for lab, k, occ in pt["places"]]
    return out + [T("把这里唱到和平常一样：散开 {a} → {b}，少扣 {p} 分", a=f"{pt['sd0']:.3f}", b=f"{pt['sd1']:.3f}", p=pt["lose"])]


def drift_lines(dr):
    """跑调那一条下面的算式（11-04）：开头三分之一、最后三分之一各是哪几小节、调多少，差多少、扣几分；一直往一个方向走（p 值）"""
    from i18n import T
    span = lambda a, b: T("{a}到{b}", a=_bar_name(a, dr["twice"]), b=_bar_name(b, dr["twice"]))
    return [T("开头三分之一（{a}）的调 {h}，最后三分之一（{b}）的调 {t}（就是曲线下面每小节的小柱子，取中间的数）",
              a=span(*dr["head"]), b=span(*dr["tail"]), h=_sg(dr["h"]), t=_sg(dr["t"])),
            T("差 {d}，比 {ok} 多 {x}，每多 0.05 扣 1 分：扣 {p} 分", d=f"{abs(dr['d']):.2f}", ok=f"{DRIFT_FREE:.2f}",
              x=f"{abs(dr['d']) - DRIFT_FREE:.2f}", p=dr["lose"]),
            T("各小节的调一直在往高走，不是来回晃（直线拟合 p = {pv}，小于 0.05 才算）" if dr["d"] > 0 else
              "各小节的调一直在往低走，不是来回晃（直线拟合 p = {pv}，小于 0.05 才算）", pv=f"{dr['p']:.3f}")]


def why_lines(pp, c, t, p):
    """扣分明细里每一条下面的算式：每扣 1 分都对得上（11-04 你定的）。唱偏的音：每个音怎么算的；散开、跑调：spread_lines、drift_lines；
    调突然变了、唱名总偏、和伴奏不在一个调：step_line"""
    if c == "偏音":
        return [calc_line(*x) for x in pp.get("calc", {}).get(t, [])]
    if c == "散开":
        sp = pp.get("spread") or {}
        return next((spread_part_lines(sp, pt) for pt in sp.get("parts", []) if pt["text"] == t), [])
    if c == "跑调":
        return drift_lines(pp["drift"]) if pp.get("drift") else []
    return [step_line(c, t, p)]


def step_line(c, t, p):
    """调突然变了、唱名总偏、和伴奏不在一个调：每 0.25 个半音扣 1 分的算式（11-04）"""
    from i18n import T
    if c == "突变":                                            # 和 pitch_points 一样，按"一下子"变的那个数扣
        m = re.search(r"一下子(?:比前(?:面|后|两小节))?[高低掉升]了约 ([\d.]+) 个半音", t)
    else:                                                      # "5 总是唱低，平均低 0.30 个半音""整首比伴奏低 0.35 个半音"：最后一个数
        m = re.search(r"([\d.]+) 个半音(?!.*个半音)", t)
    if not m:
        return ""
    return T("{x} 个半音，每 0.25 个半音扣 1 分：扣 {p} 分", x=m.group(1), p=p)


def spread_marks(marks, job_dir):
    """谱上标 ↑↓（11-04 你定的）：散开扣分的每一处，这一次比平常唱这个音高（↑）还是低（↓），marks 里那次测量加 sp = "hi" / "lo"、
    spd = 差多少（点那个音时说明里写）。标了返回 True"""
    pp = shown_points(job_dir)
    sp = pp and pp.get("spread")
    if not sp:
        return False
    for pt in sp["parts"]:
        for _lab, (b, ps), occ in pt["places"]:
            for d, _x, _gr, i, *_ in occ:
                for m in marks.get(f"{b}-{i}", []):
                    if m.get("pass_") == ps:
                        m.update(sp="hi" if d > 0 else "lo", spd=round(abs(d), 2))
    return True


def _trend_p(v):
    """各小节的调对小节顺序做直线拟合，斜率的 p 值（Mauch 2014 的 DL）：小于 DRIFT_P 才算整首真在往一个方向走"""
    from scipy import stats
    if len(v) < 3 or max(v) - min(v) < 1e-9:
        return 1.0
    return float(stats.linregress(range(len(v)), v).pvalue)


def minus(p):
    """扣几分："−2 分"（英文 −2 points）"""
    from i18n import T
    return T("−{n} 分", n=p)


def point_tile(pp):
    """音准扣分的框（10-28 你定的：唱准、唱稳放在同一个"音高"框里，左右两半）：("音高", [(唱准或唱稳, 大字, [说明行], 颜色), ...], [], 颜色)；
    说明行是每一项扣了几分（明细在 points_html 里）。框的底色有一半不够 GREEN 就是橙色，每一半的大字按自己的分数上色"""
    from i18n import T
    lines = {True: [], False: []}
    say = lambda what, p: what + " " + minus(p)                # 扣分都写"−2 分"（10-28 你定的：唱准、唱稳、节奏都用"分"）
    off = [t.split("：")[0] for c, t, _ in pp["items"] if c == "偏音"]
    nums = [re.fullmatch(r"第 (\d+) 小节", w) for w in off]
    if off and len(off) <= 4 and all(nums):   # 几个小节就写出是哪几个（10-28：只写"2 个小节有音唱偏"，看的人以为也是第 11–14 小节的事、扣重了）
        lines[True].append(say(T("第 {bars} 小节有音唱偏", n=len(off), bars=T("、").join(m.group(1) for m in nums)), len(off)))
    elif off:
        lines[True].append(say(T("{n} 个小节有音唱偏", n=len(off)), len(off)))
    for c, t, p in pp["items"]:
        if c == "总偏":
            m = re.match(r"(\d) 总是唱(高|低)", t)
            lines[True].append(say(T("{d} 总是唱高" if m.group(2) == "高" else "{d} 总是唱低", d=m.group(1)), p))
        elif c == "伴奏":
            lines[True].append(say(T("和伴奏不在一个调"), p))
        elif c == "跑调":
            lines[False].append(say(T("越唱越高" if t.startswith("越唱越高") else "越唱越低"), p))
    sp_lose = sum(p for c, _, p in pp["items"] if c == "散开")   # 散开拆成一处一处（11-04），框里还是合成一行
    if sp_lose:
        lines[False].append(say(T("同一个音有时高有时低"), sp_lose))
    for c, t, p in reversed(pp["items"]):                     # 调突然变了：每一处一行，写明第几小节（10-28：只写"调突然变过 1 处"，看不出在哪）
        if c == "突变":
            a, b, k = slip_bars(t)
            lines[False].insert(0, say(T("第 {a} 小节调突然变了" if a == b else "第 {a}–{b} 小节调突然变了", a=a, b=b)
                                       if not k else T("第 {a} 小节（第{k}遍）调突然变了" if a == b else "第 {a}–{b} 小节（第{k}遍）调突然变了",
                                                       a=a, b=b, k=k), p))
    lv = score_level                                           # 超过 95 绿、85–95 黄、不到 85 红（10-30）
    halves = [(T("唱准"), T("{v} 分", v=pp["zhun"]), lines[True] or [T("没有扣分")], lv(pp["zhun"])),
              (T("唱稳"), T("{v} 分", v=pp["wen"]), lines[False] or [T("没有扣分：同一个音每次都唱得差不多，调也很稳")], lv(pp["wen"]))]
    levels = [h[3] for h in halves]
    return (T("音高"), halves, [], "bad" if "bad" in levels else "warn" if "warn" in levels else "ok")


def slip_bars(t):
    """调突然变了那一句 → (从第几小节, 到第几小节, 第几遍或 None)：唱偏的那几小节到一下子变的那一小节。
    "第 11–13 小节唱高了约 0.5 个半音，第 14 小节一下子掉了…" → (11, 14, None)；"第 14 小节起一下子比前面低了…" → (14, 14, None)"""
    head = t.split("一下子")[0]
    nums = [int(x) for pair in re.findall(r"第 (\d+)(?:–(\d+))? 小节", head) for x in pair if x]
    k = re.search(r"（第(\d)遍）", head)
    return (min(nums), max(nums), k and k.group(1)) if nums else (0, 0, None)


def slip_label(t):
    """调突然变了那一句 → 谱子、曲线上括线写的一句话（第几小节由括线表示，不再写；单位"个半音"省掉）：
    "第 11–13 小节唱高了约 0.5 个半音，第 14 小节一下子掉了约 0.7 个半音，掉过了头，之后几小节偏低约 0.3"
    → "整体唱高了约 0.5，第 14 小节一下子掉了约 0.7，掉过了头"；"第 14 小节起一下子比前面低了约 0.7 个半音" → "从这里起一下子比前面低了约 0.7" """
    h = re.sub(r"，之后几小节偏[高低]约 [\d.]+$", "", t.partition("：")[0]).replace(" 个半音", "")
    m = re.match(r"第 [\d–]+ 小节(?:（第\d遍）)?(起)?", h)
    rest = h[m.end():] if m else h
    return ("从这里起" if m and m.group(1) else "整体" if rest.startswith("唱") else "") + rest


def slip_spans(job_dir):
    """报告里每一处"调突然变了" → [(从第几小节, 到第几小节, 第几遍或 None, 一句话), ...]：谱子、曲线上画一条括线，统一说一句
    （10-28 你定的：第 11–13 小节唱高了、第 14 小节掉回来，错的是 11–13 不是 14，括线把 11–14 都括进来；曲线上不再写"420 Hz，比第13小节的 6 低 0.6"）"""
    out = []
    for s in re.findall(r"\*\*调突然变了：\*\* (.+?) ⚠️", section(read(os.path.join(job_dir, "report.md")), "## 一")):
        a, b, k = slip_bars(s)
        if a:
            out.append((a, b, k, slip_label(s)))
    return out


# 唱准、唱稳各是什么（10-28 你定的：卡片上"唱准""唱稳"下面一行小字，"音准怎么扣的分"两部分的标题也用这两句）。
# 唱准就是音程：每个音和前后的音比；唱稳是调：心里的"1"——整段一起高、一起低，每个音和前后的音比还是对的，不算在唱准里。
# 11-04 起唱稳还看同一个音每次唱得一样不一样（散开）
POINT_SAY = {"唱准": "每个音唱对了没有（和前后的音比，偏了多少）", "唱稳": "前后唱得一样不一样（同一个音每次一样吗，心里的“1”变了没有）"}


POINT_KINDS = [   # (哪一项, 怎么扣, 练法)
    # 11-04 你说太长：每条一两句，网页上放在浅蓝框里（和下面具体的错分开）。怎么算的细节在名词解释和 AI_professor 第 16、26 讲
    ("偏音", "唱偏的音：每个音和前后的音比（扣掉附近几小节整体的高低），偏到 0.55 个半音以上（谱上标黄，1.10 以上标红），这个小节扣 1 分；不到 0.15 秒的音不算。",
     "把那个音和它前面的音单独慢唱几遍，用钢琴对照。"),
    ("总偏", "某个唱名总是唱高或唱低：同一个唱名至少 5 个音，平均偏 0.25 个半音以上，每 0.25 个半音扣 1 分。",
     "用钢琴弹“1”和这个音，对照着唱，记住它的位置。"),
    ("伴奏", "和伴奏不在一个调：整首和录音里的钢琴差 0.30 个半音以上，每 0.25 个半音扣 1 分。",
     "开口前先跟着前奏哼出“1”，唱的时候多听钢琴。"),
    ("突变", "调突然变了：每一处按变了多少扣，每 0.25 个半音扣 1 分。",
     "在那一小节前停一下，轻轻唱“3 2 1”重新找准“1”再接着唱。"),
    ("跑调", "越唱越高或越唱越低：最后三分之一和开头三分之一比，调差了多少（一直往一个方向走才算）；0.30 个半音以内不扣，每多 0.05 扣 1 分。",
     "唱的时候常回想开头的“1”；在反复开头、长音之后停一下，轻轻唱“3 2 1”对一下。"),
    ("散开", "同一个音有时高有时低：同一个谱上的音（至少 5 个）每次唱得差多少（标准差；总是偏高、偏低算在唱准里）；0.22 个半音以内不扣，每多 0.01 扣 1 分。和“唱偏的音”不同：那里看一个音偏没偏，这里看同一个音几次之间差多少；偏得多的音两边都算。",
     "用钢琴弹“1”和这个音，多唱几遍，每次都唱到同一个位置。"),
]


def score_doubt(job_dir):
    """谱子可能选错（app.score_doubt 判断，记在 job.json 的 score_doubt；10-28 你定的：这时唱准、唱稳、节奏先不给分）：哪一种，没有是空字符串"""
    try:
        with open(os.path.join(job_dir, "job.json"), encoding="utf-8") as fh:
            return json.load(fh).get("score_doubt") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def shown_points(job_dir):
    """结果页上的音准扣分（10-28：先给两个结果看样子，你看过后所有结果都用）：pitch_points 的结果；
    测到的音不到 10 个是 None，还用原来的"音准"框；谱子可能选错（score_doubt）也是 None，不给分"""
    return None if score_doubt(job_dir) else pitch_points(job_dir)


def calc_line(note, x, want, sung, dev):
    """一个唱偏的音是怎么算出来的（10-28 你说：写进报告，让人明白——也是一种差分，和"比上一小节"那一列一样）：
    "3：应唱 318.5 Hz，实唱 314.9 Hz，和全曲的“1”比 −0.20；附近几小节整体 +0.31；−0.20 − (+0.31) = −0.51"（10-28 起两位小数）"""
    from i18n import T, is_en
    sg = lambda v: f"{v:+.2f}".replace("-", "−")
    if dev is None or want is None or sung is None:
        return ""
    if is_en():
        from report_en import note_label
        note = note_label(note)
    loc = round(round(dev, 2) - round(x, 2), 2)               # 用显示出来的两个数相减，算式才对得上
    dev, x = round(dev, 2), round(x, 2)
    return T("{note}：应唱 {a} Hz，实唱 {b} Hz，和全曲的“1”比 {dev}；附近几小节整体 {loc}；{dev} − ({loc}) = {x}",
             note=note, a=f"{want:.1f}", b=f"{sung:.1f}", dev=sg(dev), loc=sg(loc), x=sg(x))


def points_html(pp, pdf=False):
    """音准扣分明细：每一条在哪里、扣几分，每一项怎么练。网页上收起来（点开看），PDF 直接列出"""
    from i18n import T, tr
    e = html.escape
    body = ""
    for on, name, score in ((True, "唱准", pp["zhun"]), (False, "唱稳", pp["wen"])):
        kinds = [k for k in POINT_KINDS if (k[0] in ON_PITCH) == on]
        got = [(c, t, p) for c, t, p in pp["items"] if (c in ON_PITCH) == on]
        body += (f'<p class="ph"><b>{e(T(name))} {e(T("{v} 分", v=score))}</b>{e(T("："))}{e(T(POINT_SAY[name]))}'
                 + ("" if got else f"　{e(T('没有扣分'))}") + "</p>")
        for c, how, tip in kinds:
            its = [(t, p) for k, t, p in got if k == c]
            if its:                                            # 规则放浅蓝框（11-04 你定的：和下面具体的错分开），名字加粗
                h, rule = (re.split(r"：|: ", T(how), maxsplit=1) + [""])[:2]
                head = spread_head(pp["spread"]) if c == "散开" and pp.get("spread") else []   # 散开：先写一次每个音平常多少、公式、一共扣几分
                body += (f'<div class="pk"><b>{e(h)}</b>{e(T("："))}{e(rule)}<span class="tip">{e(T("练法："))}{e(T(tip))}</span></div>'
                         + (f'<div class="spsum">{"<br>".join(e(x) for x in head)}</div>' if head else "") + '<ul>'
                         + "".join((f'<li>{e(tr(t))}　{e(minus(p))}' if pdf else f'<li>{e(tr(t))}<span class="pp">{e(minus(p))}</span>')   # PDF 里 span 会换行
                                   + "".join(f'{"<br>" if pdf else ""}<span class="pd">{e(x)}</span>' for x in why_lines(pp, c, t, p) if x) + "</li>"
                                   for t, p in its) + "</ul>")
    if pp["skip"]:
        body += (f'<p class="pskip">{e(T("测量可疑、没有算的小节（整个小节和前后都差了一个全音以上，多半是测错了）："))}'
                 f'{e(T("、").join(tr(w) for w in pp["skip"]))}</p>')
    head = T("音准怎么扣的分（每扣 1 分都是一处能练的地方）")
    if pdf:
        return f'<div class="pts"><h3>{e(head)}</h3>{body}</div>'
    # 扣分不多（6 条以内）就直接展开（10-28：收着看不到 −2、−3 各扣在哪，以为扣重了）；原唱那种 20 多条的收着
    return f'<details class="howto pts"{" open" if len(pp["items"]) <= 6 else ""}><summary>{e(head)}</summary>{body}</details>'


def metrics(job_dir):
    """指标 [(名字, 结论, 说明, "ok"/"warn"), ...]（唱准的音、音准、节奏），都直接从测量结果里取，说白话。速度见 speed_line()"""
    pitch, rhythm = read(os.path.join(job_dir, "report.md")), read(os.path.join(job_dir, "rhythm_report.md"))
    out = []
    n, ok = accuracy(job_dir)
    if score_doubt(job_dir):                                 # 谱子可能选错（10-28）：不给分，写总评的模型也不许说分数、比例
        out.append(("提醒", "谱子可能选错", "录音和这份谱子可能对不上（可能选错了谱子、唱的是别的版本），这次不打分；下面的数字仅供参考，不要说分数", "warn"))
    elif n:
        out.append(("唱准的音", f"{pct(ok / n)}%", f"{n} 个音里有 {ok} 个唱准了", "ok" if passes(ok / n) else "warn"))
    uni = unison_count(job_dir)      # 无结论的一项，放到最后、灰色（见 metrics 末尾）
    ps = pass_scores(job_dir)        # 整首唱了几遍（10-27）：每一遍的数字，灰色一项；写总评的模型也看得到
    if ps:
        pps = shown_points(job_dir) and {k: pitch_points(job_dir, k) for k, _, _ in ps}   # 音准扣分（10-28）：每一遍的唱准、唱稳分数
        tune = lambda k, a: ((f"唱准 {pps[k]['zhun']} 分、唱稳 {pps[k]['wen']} 分" if pps[k] else "") if pps else
                             (f"唱准 {pct(a)}%" if a is not None else ""))
        out.append(("唱了几遍", f"{len(ps)} 遍", "；".join(
            f"第 {k} 遍：" + "、".join(x for x in (tune(k, a), (f"长短准 {pct(r)}{' 分' if pps else '%'}" if r is not None else "")) if x)
            for k, a, r in ps), "note"))
    # 音准：各段整体偏移
    segs = []
    for r in table_rows(section(pitch, "## 一")):
        m = re.match(r"([+-]?\d+\.\d+)", r[1]) if len(r) > 1 else None
        if m:
            segs.append((r[0], float(m.group(1))))
    slips = re.findall(r"\*\*调突然变了：\*\* (.+?) ⚠️", section(pitch, "## 一"))   # 10-27 analyze_singing.key_slips
    if segs:
        name, worst = max(segs, key=lambda x: abs(x[1]))
        if abs(worst) <= 0.7 and slips:
            out.append(("音准", "调突然变过", "；".join(slips), "warn"))
        elif abs(worst) <= 0.7:
            out.append(("音准", "没有跑调", "从头到尾调都很稳", "ok"))
        else:
            how = ("高" if worst > 0 else "低") + ("了一点" if abs(worst) <= 1.2 else "了不少")
            out.append(("音准", "有一段唱偏了", f"{name}整体唱{how}", "warn"))
    # 节奏：各种音符的长短比例；长音唱满了没有
    # 只看至少 3 个音的时值：一两个音说明不了长短稳不稳（10-20：49c503e7 整首八分、四分、二分音符都在 0.97–1.03，
    # 只因识谱认错的 1 个"三十二分音符"唱成 1.94，节奏框就成了橙色"长短不太稳"）
    ratios = []
    for r in table_rows(section(rhythm, "## 时值比例")):
        try:
            if int(r[1]) >= 3:
                ratios.append(float(r[2]))
        except (IndexError, ValueError):
            pass
    fills = []
    for r in table_rows(section(rhythm, "## 长音唱满了吗")):
        try:
            fills.append(float(r[-1]))
        except ValueError:
            pass                                               # "测不准"
    if ratios:
        even = all(0.88 <= x <= 1.12 for x in ratios)
        fill = statistics.median(fills) if fills else 1.0
        short = f"平均只唱了{round(fill * 100)}%的长度"         # 以前写"几成"：77% 显示成"8成"，看着像够了 80% 的线
        rok, rn = rhythm_score(job_dir)
        head = f"{rn} 个音里有 {rok} 个长短准（{round(rok / rn * 100)}%）；" if rn else ""
        even = even and (not rn or passes(rok / rn))          # 和"唱准的音"同一条线（GREEN）：够这条线的音长短准，才算长短准确（绿色）
        if even and pct(fill) >= pct(FILL):
            out.append(("节奏", "长短准确", head + ("长音也基本唱满了" if fills else ""), "ok"))
        elif even:
            out.append(("节奏", "长音偏短", head + short, "warn"))
        else:
            out.append(("节奏", "长短不太稳", head + (f"长音{short}" if pct(fill) < pct(FILL) else "有的音唱长了、有的唱短了"), "warn"))
    pp = shown_points(job_dir)      # 音准扣分（10-28）：写总评的模型看唱准、唱稳两个分数和每一条扣分，不再看"唱准的音"的比例（不然写"音准全对"）
    if pp:
        out = [m for m in out if m[0] != "唱准的音"]
        for i, (on, name, v) in enumerate(((True, "唱准", pp["zhun"]), (False, "唱稳", pp["wen"]))):
            its = [f"{t} −{p} 分" for c, t, p in pp["items"] if (c in ON_PITCH) == on]
            out.insert(i, (name, f"{v} 分", ("扣分：" + "；".join(its)) if its else "没有扣分", score_level(v)))
    if uni:
        out.append(("没法评判的音", f"{uni} 个", "钢琴伴奏和你唱的是同一个音，人声分不出来，不算唱错也不算唱对", "note"))
    return out


def speed_line(job_dir):
    """速度：一行小字（大部分人不关心速度，不放进指标块）"""
    rhythm = read(os.path.join(job_dir, "rhythm_report.md"))
    m = re.search(r"整体速度：约 \*\*每分钟 (\d+) 拍\*\*（谱上 (\d+)）", rhythm)
    if m:
        return f"速度：{m.group(1)} 拍/分（谱上 {m.group(2)}）"
    m = re.search(r"速度：约 \*\*每分钟 (\d+) 拍\*\*", read(os.path.join(job_dir, "report.md")))
    return f"速度：{m.group(1)} 拍/分" if m else ""


def parse_json(text):
    text = re.sub(r"(?s)^.*</think>", "", text).strip()          # 万一思考内容混进了回答
    m = re.search(r"\{.*\}", text, re.S)
    data = json.loads(m.group(0) if m else text)
    good = [g for g in data.get("good") or [] if isinstance(g, dict) and g.get("title")][:5]
    improve = [g for g in data.get("improve") or [] if isinstance(g, dict) and g.get("title")][:4]
    if not data.get("verdict") or not (good or improve):
        raise ValueError("总体评价格式不对：" + text[:200])
    return {"verdict": str(data["verdict"]).strip(), "good": good, "improve": improve,
            "next": str(data.get("next") or "").strip(), "v": 5}


def to_markdown(data, mets, job_dir):
    lines = [f"**总体**：{data['verdict']}", ""]
    lines += [f"- {n}：{v}（{t}）" if t else f"- {n}：{v}" for n, v, t, _ in mets]
    lines += [f"- {speed_line(job_dir)}"] if speed_line(job_dir) else []
    lines += ["", "## 唱得好的地方"] + [f"{i}. **{g['title']}**　{g.get('detail', '')}" for i, g in enumerate(data["good"], 1)]
    lines += ["", "## 还可以改进的地方"] + [f"{i}. **{g['title']}**（{g.get('where', '')}）　{g.get('detail', '')}　练法：{g.get('tip', '')}"
                                       for i, g in enumerate(data["improve"], 1)]
    lines += ["", f"**下一步建议**：{data['next']}"] if data.get("next") else []
    return "\n".join(lines) + "\n"


def write_summary(job_dir, score_file, base_url, model, key="local", timeout=180):
    """写 job_dir/summary.json 和 summary.md；成功返回内容，失败抛异常（调用的地方决定怎么办）"""
    score = "\n".join(score_lines(score_file)) if score_file and os.path.exists(score_file) else "（没有）"
    mets = "\n".join(f"{n}：{v}（{t}）" for n, v, t, _ in metrics(job_dir)) or "（没有）"
    wrong = chr(10).join(wrong_notes(job_dir, score_file=score_file)) or "（没有）"
    rwrong = chr(10).join(rhythm_wrong(job_dir, score_file=score_file)) or "（没有）"
    slight = chr(10).join(slight_notes(job_dir)) or "（没有）"
    # 音准报告的第三节（音程有问题的音）不给：和"明显唱错的音""偏了一点的音"两张名单重复，模型会自己从偏差数字推程度、说重（10-26）
    pitch = re.sub(r"## 三、音程有问题的音\n.*?(?=\n## |\Z)", "", clean_report(os.path.join(job_dir, "report.md")), flags=re.S).strip()
    prompt = PROMPT.format(mets=mets, wrong=wrong, slight=slight, rwrong=rwrong, score=score, pitch=pitch, meter=meter_text(score_file),
                           rhythm=clean_report(os.path.join(job_dir, "rhythm_report.md")))
    client = OpenAI(base_url=base_url, api_key=key or "local", timeout=timeout, max_retries=1)
    msgs, pp = [{"role": "user", "content": prompt}], shown_points(job_dir)
    for _ in range(3):                                         # 明显不合要求的（lint_summary），把问题告诉模型、让它改了重写，最多三次，还不行就用最后一次
        r = client.chat.completions.create(
            model=model, messages=msgs, temperature=0.3, max_tokens=2000,
            response_format={"type": "json_object"},
            extra_body={"chat_template_kwargs": {"enable_thinking": False}})
        raw = r.choices[0].message.content or ""
        data = parse_json(raw)
        fix = lint_summary(data, pp)
        if not fix:
            break
        msgs += [{"role": "assistant", "content": raw}, {"role": "user", "content": f"这份点评有地方不合要求：{fix}。请改正后重新输出完整的 JSON。"}]
    with open(os.path.join(job_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(job_dir, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write(to_markdown(data, metrics(job_dir), job_dir))
    return data


def lint_summary(data, pp):
    """总评里明显不合要求的地方，要模型改的话；没有是空字符串（11-04：只在提示里写"不许"，模型照样写"整体调性很稳"（唱稳 74）、"高了约 1.4 个半音"）：
    唱稳 95 分或更低（不是绿色），verdict、good 的标题却说调或音准稳（"注意…""要…"这类建议不算；good 的细节里夸某个音"音高位置很稳"不算）；
    任何地方写了几个半音、全音"""
    text = lambda *xs: " ".join(str(x or "") for x in xs)
    heads = re.split(r"[，。；,.;！!]", text(data.get("verdict"), *[g.get("title") for g in data.get("good") or []]))
    every = text(data.get("verdict"), data.get("next"), *[text(*g.values()) for g in data.get("good") or []],
                 *[text(*i.values()) for i in data.get("improve") or []])
    bad = []
    if pp and pp["wen"] <= SCORE_OK and any(re.search(r"(调性|调子|音准|音高|调)[^、]{0,3}(稳|没跑|没有跑)", c) and not re.search(r"注意|要|练|需", c)
                                           for c in heads):
        bad.append(f"唱稳只有 {pp['wen']} 分，verdict 和 good 里不能说调或音准稳（节奏可以说稳）")
    if re.search(r"半音|全音", every):
        bad.append("不能写“几个半音”“全音”这样的数字，只说“一点”“不少”")
    return "；".join(bad)


def facts(job_dir, score_file=None):
    """一次提交的几项数字（"和以前比"的表格、给大模型的摘要都用它；和"总体"里的方块用同样的算法）"""
    n, ok = accuracy(job_dir)
    mets = {m[0]: m for m in metrics(job_dir)}
    tune, rh = mets.get("音准"), mets.get("节奏")
    sp = re.search(r"(\d+) 拍/分", speed_line(job_dir))
    pp = pitch_points(job_dir)                               # 唱准、唱稳两个分数（10-28）：历史表、和以前比、"可以交给老师了"都看它
    doubt = score_doubt(job_dir)                             # 谱子可能选错：不给分，也不拿来和以前比（10-28）
    if doubt:
        pp, n = None, 0
    return dict(notes=n, ok=ok, pct=round(ok / n * 100) if n else None, zhun=pp and pp["zhun"], wen=pp and pp["wen"], doubt=doubt,
                tune_ok=(tune[3] == "ok") if tune else None, tune=tune[1] if tune else "", tune_detail=tune[2] if tune else "",
                rhythm=rh[1] if rh else "", speed=int(sp.group(1)) if sp else None,
                wrong=wrong_notes(job_dir, score_file=score_file))


def ready(f):
    """够不够交给老师（只是建议）：唱准、唱稳都超过 95 分（和绿色一样，10-30 你定的；原来 90 分），没有明显唱错的音（10-28 起看音准扣分；
    测到的音太少、没有分数的，还按以前：唱准的音九成以上、调很稳）"""
    if f.get("zhun") is not None:
        return f["zhun"] > SCORE_OK and (f.get("wen") or 0) > SCORE_OK and not f.get("wrong")
    return f.get("pct") is not None and f["pct"] >= 90 and f.get("tune_ok") is not False and not f.get("wrong")


PROGRESS_PROMPT = """你是教会诗班的视唱老师。一位学员在练同一首歌，这是第 {n} 次交录音；有的是唱谱（唱哆来咪），有的是唱词（唱歌词），都算练习，一视同仁。
学员先自己练，练到够好了再交给老师。下面是电脑对前 {n} 次（包括这一次）每一次的测量摘要、这一次和上一次的整体情况，
以及程序已经逐个音比好的结果（哪些音改好了、哪些还错、哪些改好过又错、哪些是新错的）。
请像老师当面说那样，写"这一次和前面 {m} 次比怎么样"，只输出一个 JSON 对象：
{{
  "verdict": "一句话，不超过 40 个字，说这一次在这 {n} 次里怎么样，例如：这是 5 次里最好的一次，第 17 小节改对了。",
  "trend": "从第一次到这一次的变化，一两句（唱准的多了没有、调稳了没有、速度怎样）",
  "better": ["这一次比上一次好的地方，每条一句话（没有就空列表）"],
  "still": ["前面就有、这一次还没改好的问题，每条一句话（没有就空列表）"],
  "again": ["以前错过、后来改好了、这一次又犯的，每条一句话（没有就空列表）"],
  "new": ["以前都没有、这一次新出现的问题，每条一句话（没有就空列表）"],
  "advice": "建议，一两句。{ready_rule}"
}}
要求：每条不超过 40 个字，直接写结论，不要把分析、核对、改主意的过程写进 JSON；
better、still、again、new 里讲具体哪个音的条目，只能从下面“程序比好的音”里同名的那一组挑着写：不要换组，不要自己再比，
同一个音只能出现在一组里；那一组是“（没有）”，就不要写具体的音。一组里音很多时，挑最要紧的两三个，或者合起来说（比如“第 5 到第 8 小节好几个音唱高了”）。
位置照抄，包括“（第2遍）”（比如“第14小节（第2遍）第1个音”），只说第几小节、不要用歌词的字来指位置，唱名照抄（比如“低5”）。
速度、长音、调稳不稳这类整体的变化，可以根据整体情况写进 better、still 或 new。
说大白话，不要出现 Hz、半音这些词；只用下面给的事实；用“你”称呼学员；唱词和唱谱要求一样；
你只是帮学员练习，真正的老师是另一个人：说“交给老师”，不要说“交给我”。

==== 每一次 ====
{table}

==== 这一次（{cur_name}）的整体情况 ====
{cur}

==== 上一次（{prev_name}）的整体情况 ====
{prev}

==== 程序比好的音 ====
better（上一次唱错、这一次唱准了）：
{better}
still（这一次还错、以前也错）：
{still}
again（以前错过、上一次唱对了、这一次又错）：
{again}
new（以前每次都没错、这一次错了）：
{new}
"""


def _brief(job_dir):
    """一次的整体情况：几项指标和整体偏了的小节（具体唱错的音由程序在 compare_notes 里比好，单独给）"""
    mets = chr(10).join(f"{n}：{v}（{t}）" for n, v, t, _ in metrics(job_dir)) or "（没有）"
    bars = section(read(os.path.join(job_dir, "report.md")), "## 二")
    rows = [r for r in table_rows(bars) if len(r) >= 4 and re.match(r"[+-]?\d", r[3])]
    offs = "；".join(f"第{r[0]}小节{'（第' + r[1] + '遍）' if r[1] not in ('1', '') else ''} {r[3]}" for r in rows if "⚠" in r[3]) or "各小节整体都没有偏"
    return f"指标：{chr(10)}{mets}{chr(10)}整体偏了的小节（半音数，仅供参考，点评里说成高了一点 / 高了不少）：{offs}"


def _rank_text(dirs, score_file):
    """这一次（dirs 最后一个）在这几次里排第几：唱准的比例、明显唱错的音数。"最好""最差"也由程序定，模型照着说"""
    pcts, wrongs = [], []
    for d in dirs:
        pp = pitch_points(d)                                  # 唱准的分数（10-28）；测到的音太少的还按唱准的比例
        n, ok = accuracy(d)
        pcts.append(pp["zhun"] if pp else round(ok / n * 100) if n else -1)
        wrongs.append(len(wrong_notes(d, score_file=score_file)))
    a = 1 + sum(p > pcts[-1] for p in pcts)                   # 并列算同一名
    b = 1 + sum(w < wrongs[-1] for w in wrongs)
    k = len(dirs)
    if a == 1 and b == 1:
        say = f"可以说“这是 {k} 次里最好的一次”"
    elif a == k and b == k:
        say = f"可以说“这是 {k} 次里最差的一次”"
    else:
        say = "不要说“最好的一次”或“最差的一次”，照实说哪一项好、哪一项差"
    return (f"\n==== 程序排的名次 ====\n这一次唱准的分数在 {k} 次里排第 {a}（越大越好），明显唱错的音数排第 {b} 少。"
            f"verdict 里{say}。\n")


def _group_text(items, cap=8):
    if not items:
        return "（没有）"
    more = f"{chr(10)}……一共 {len(items)} 个，只列了前 {cap} 个" if len(items) > cap else ""
    return chr(10).join(items[:cap]) + more


# 模型偶尔不直接写结论，而是在条目里推理（"不对，看数据……等等……重新找"），整段几百字。这种条目不能给人看
THINKING = re.compile(r"等等|不对[，,。]|看数据|重新找|重新看|看来|注：|（注|严格来说|应该写|让我|我们来|首先，")


def _short(s, limit):
    """合格的一句话：不超过 limit 个字、不带推理用语；不合格返回空字符串"""
    s = str(s or "").strip()
    return s if s and len(s) <= limit and not THINKING.search(s) else ""


def _progress_fields(data):
    """模型的回答 → (清理过的各项, 丢掉了几条)；一句话总结不合格就整份不要"""
    verdict = _short(data.get("verdict"), 60)
    if not verdict:
        raise ValueError("一句话总结不合格")
    dropped = 0
    out = dict(verdict=verdict)
    for k, limit in (("trend", 150), ("advice", 150)):
        out[k] = _short(data.get(k), limit)
        dropped += bool(str(data.get(k) or "").strip()) and not out[k]
    for k in ("better", "still", "again", "new"):
        raw = [str(x).strip() for x in (data.get(k) or []) if str(x).strip()]
        keep = [x for x in raw if _short(x, 80)]
        dropped += len(raw) - len(keep)
        out[k] = keep[:4]
    return out, dropped


def write_progress(out_path, cur_dir, prev_dir, score_file, table, cur_name, prev_name, older_dirs, is_ready, n, base_url, model, key="local", timeout=180):
    """第 n 次交的这一次和前面 n−1 次比（和上一次细比，再看从第一次到这一次）→ out_path（这一次的结果文件夹里，以后不改）。
    older_dirs：上一次之前的每一次 [(第几次, 结果文件夹), ...]，按先后"""
    rule = ("这一次已经够好了（唱准、唱稳都超过 95 分，没有明显唱错的音），建议里要说“可以交给老师了”。" if is_ready else
            "这一次还不够交给老师（要唱准、唱稳都超过 95 分，没有明显唱错的音），建议里说先把哪里练好再交给老师。")
    groups = compare_notes(note_marks(cur_dir, score_file=score_file), note_marks(prev_dir, score_file=score_file),
                           [(k, note_marks(d, score_file=score_file)) for k, d in older_dirs])
    prompt = PROGRESS_PROMPT.format(ready_rule=rule, table=table, cur_name=cur_name, prev_name=prev_name, n=n, m=n - 1,
                                    cur=_brief(cur_dir), prev=_brief(prev_dir), **{k: _group_text(v) for k, v in groups.items()})
    prompt += _rank_text([d for _, d in older_dirs] + [prev_dir, cur_dir], score_file)
    client = OpenAI(base_url=base_url, api_key=key or "local", timeout=timeout, max_retries=1)
    best = None
    for _ in range(2):                                       # 有条目被丢掉（模型把推理过程写进来了）就再写一次，取丢得少的那份
        r = client.chat.completions.create(
            model=model, messages=[{"role": "user", "content": prompt}], temperature=0.3, max_tokens=1500,
            response_format={"type": "json_object"},
            extra_body={"chat_template_kwargs": {"enable_thinking": False}})
        text = re.sub(r"(?s)^.*</think>", "", r.choices[0].message.content or "").strip()
        m = re.search(r"\{.*\}", text, re.S)
        try:
            got = _progress_fields(json.loads(m.group(0) if m else text))
        except ValueError:
            continue
        if best is None or got[1] < best[1]:
            best = got
        if best[1] == 0:
            break
    if best is None:
        raise ValueError("和以前比的点评格式不对：" + text[:200])
    data = dict(best[0], this=os.path.basename(cur_dir), prev=os.path.basename(prev_dir), n=n, ready=bool(is_ready), v=3)
    with open(out_path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(out_path + ".tmp", out_path)
    return data


def load_progress(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load(job_dir):
    try:
        return json.load(open(os.path.join(job_dir, "summary.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None


def tile_cards(job_dir):
    """总体上方的指标框（10-19 起两个主框，和"音准、节奏为主"对应）：[(名字, 大字, [说明行], "ok"/"warn"/"note")]
    音准 = "唱准的音"的分数 + 有没有跑调（以前分成"唱准的音""音准"两个框，大家分不清）；节奏 = "节奏准的音"的分数 + 长短 / 长音的结论。
    数据都来自 metrics()（写总评的模型看的也是它），这里只是换个摆法"""
    if score_doubt(job_dir):                                 # 谱子可能选错：一个框，不给分（10-28 你定的）
        return [("分数", "先不打分", ["谱子可能选错了（见上面的提示），分数不准，先不给"], "warn")]
    mets = {m[0]: m for m in metrics(job_dir)}
    out = []
    acc, tune = mets.get("唱准的音"), mets.get("音准")
    # 颜色只跟大字走（10-21：原来节奏框 90% 因为"长音只唱了 79%"变黄、音准框 89% 是绿，看着矛盾）：大字够 GREEN（90%）就是绿；
    # 别的问题（跑调、长音偏短、长短不稳）写在第二行，前面加"⚠"，网页上用橙色字
    warn = lambda m, t: ("⚠ " + t) if m and m[3] == "warn" else t
    pp = shown_points(job_dir)
    if pp:                                                     # 音准扣分（10-28）：一个"音高"框（唱准 | 唱稳），代替原来的"音准"框
        out.append(point_tile(pp))
    elif acc or tune:
        lv = acc[3] if acc else tune[3]
        tline = (f"{tune[1]}，{tune[2]}" if tune[1] == "没有跑调" else f"{tune[1]}：{tune[2]}") if tune else ""
        out.append(("音准", acc[1] if acc else tune[1], [acc[2] if acc else "", warn(tune, tline) if acc else tune[2]], lv))
    rh = mets.get("节奏")
    if rh:
        m = re.match(r"(\d+) 个音里有 (\d+) 个长短准（(\d+)%）；?(.*)", rh[2])
        if m:
            rest = m.group(4)
            lv = score_level(int(m.group(3))) if pp else "ok" if int(m.group(3)) >= pct(GREEN) else "warn"   # 用"分"时三档颜色（10-30）
            big = f"{m.group(3)} 分" if pp else f"{m.group(3)}%"   # 有音准扣分时三个框都用"分"（10-28 你定的）
            out.append(("节奏", big, [f"{m.group(1)} 个音里有 {m.group(2)} 个长短准", warn(rh, f"{rh[1]}：{rest}" if rest else rh[1])], lv))
        else:
            out.append(("节奏", rh[1], [rh[2]], rh[3]))
    out += [(n, v, t.split("；") if n == "唱了几遍" else [t], lv) for n, v, t, lv in mets.values() if n not in ("唱准的音", "唱准", "唱稳", "音准", "节奏")]
    return out


def render(job_dir, pdf=False):
    """总体评价的 HTML（网页和 PDF 共用内容；PDF 的排版引擎不支持网格布局，指标用表格排）。没有就返回空字符串"""
    data = load(job_dir)
    if not data:
        return ""
    import i18n
    from i18n import T, tr
    pending_en = ""
    if i18n.is_en():                                           # 英文：AI 写的那几句用翻好的 summary_en.json（没有就先用中文，后台去翻，见 ai_en.py）
        import ai_en
        en = ai_en.summary_en(job_dir, data)
        if en:
            data = en
        elif not pdf:                                          # 还没翻好：说一声，免得以为没翻（10-23）
            pending_en = f'<p class="hint">{T("这段点评的英文版正在准备，过一会儿刷新就是英文。")}</p>'
    e = html.escape
    warn_tr = lambda t: ("⚠ " + tr(t[2:])) if t.startswith("⚠ ") else tr(t)   # 指标框里程序拼的句子：英文时按句式翻
    card_tr = lambda n, v, ts, lv: (tr(n), [card_tr(*h) for h in v] if isinstance(v, list) else tr(v), [warn_tr(t) for t in ts], lv)
    cards = [card_tr(*c) for c in tile_cards(job_dir)]
    lines = lambda ts: "".join(f'<div class="tn{" tw" if t.startswith("⚠") else ""}">{e(t)}</div>' for t in ts if t)
    duo = any(isinstance(v, list) for _, v, _, _ in cards)     # 有"音高"框（唱准 | 唱稳，10-28）：它宽一点，节奏框略窄（3 : 2）
    say = {T(k): T(v) for k, v in POINT_SAY.items()}             # 卡片上"唱准""唱稳"下面那一行小字
    if pdf:
        tc = " tlc" if duo else ""                             # 有"音高"框时每个框的名字都居中（10-28 你定的）
        def cell(n, v, ts, lv):
            if isinstance(v, list):                            # PDF 画不好表格套表格（缩成一窄条）：两半直接排成相邻的两格，中间一条绿线
                return "".join(f'<td class="half {hlv}{" half2" if i else ""}"><div class="tl{tc}">{e(n)} · {e(hn)}</div>'
                               + (f'<div class="tn">{e(say[hn])}</div>' if hn in say else "")
                               + f'<div class="tv{" tvw" if hlv == "warn" else " tvb" if hlv == "bad" else " tvo"}">{e(hv)}</div>{lines(hts)}</td>'
                               for i, (hn, hv, hts, hlv) in enumerate(v))
            return f'<td class="{lv}"><div class="tl{tc}">{e(n)}</div><div class="tv">{e(v)}</div>{lines(ts)}</td>'
        tiles = ('<table class="tiles"><tr>' + "".join(cell(*c) for c in cards) + "</tr></table>") if cards else ""
    else:
        sub = {T("节奏"): T("长短准")}                            # 卡片上的小标题（和"唱准""唱稳"对应）
        scale = e(T("不到 85 分红色，85–95 分黄色，超过 95 分绿色"))

        def card_score(hv, hlv):
            """大号分数，下面一条三色刻度条（红 75–85、黄 85–95、绿 95–100，小竖线指着这次的分数），一眼看出离绿色还差多少"""
            m = re.fullmatch(r"(\d+)\s*(\S.*)", hv)
            if not m or hlv == "note":
                return f'<div class="tv">{e(hv)}</div>'
            x = max(0.0, min(100.0, (int(m.group(1)) - 75) / 25 * 100))
            return (f'<div class="tv"><b>{m.group(1)}</b><small>{e(m.group(2))}</small></div>'
                    f'<div class="sg" title="{scale}"><i class="r"></i><i class="y"></i><i class="g"></i><b style="left:{x:.0f}%"></b></div>'
                    f'<div class="sgl"><span style="left:40%">85</span><span style="left:80%">95</span></div>')

        def card_lines(ts):
            """说明行：扣分的一行左边写哪一项、右边红字"−6"（像小账单）；别的照原样"""
            rows = []
            for t in ts:
                if not t:
                    continue
                m = re.fullmatch(r"(.*?)\s*(−\d+\s*\S+)", t)
                rows.append(f'<div class="dl"><span>{e(m.group(1))}</span><em>{e(m.group(2))}</em></div>' if m
                            else f'<div class="tn{" tw" if t.startswith("⚠") else ""}">{e(t)}</div>')
            return f'<div class="dls">{"".join(rows)}</div>' if rows else ""
        def cell(n, v, ts, lv):
            one = duo and not isinstance(v, list)                  # 有音高框时，别的框也是"灰框 + 一张卡片"（10-28：原来音高是灰框里两张卡片、节奏是一整块绿色，不一致）
            if one:
                v, ts = [(sub.get(n, ""), v, ts, lv)], []
            if isinstance(v, list):
                return (f'<div class="tile duo{" one" if one else ""} {lv}"><div class="tl">{e(n)}</div><div class="halves">' + "".join(
                    f'<div class="half {hlv}">' + (f'<div class="tl">{e(hn)}</div>' if hn else "")
                    + (f'<div class="td">{e(say[hn])}</div>' if hn in say else "") + card_score(hv, hlv) + card_lines(hts) + "</div>"
                    for hn, hv, hts, hlv in v) + "</div></div>")
            return f'<div class="tile {lv}"><div class="tl">{e(n)}</div><div class="tv">{e(v)}</div>{lines(ts)}</div>'
        tiles = (f'<div class="tiles{" has-duo" if duo else ""}">' + "".join(cell(*c) for c in cards) + "</div>") if cards else ""
    good = "".join(f'<li><b>{e(g["title"])}</b><span>{e(g.get("detail", ""))}</span></li>' for g in data["good"])
    todo = "".join(f'<li><b>{e(g["title"])}</b>' + (f'<em>{e(g["where"])}</em>' if g.get("where") else "")
                   + f'<span>{e(g.get("detail", ""))}</span>'
                   + (f'<span class="tip">{T("练法：")}{e(g["tip"])}</span>' if g.get("tip") else "") + "</li>"
                   for g in data["improve"])
    sp = tr(speed_line(job_dir))
    tiles += f'<p class="speed">{e(sp)}</p>' if sp else ""
    pp = shown_points(job_dir)
    tiles += points_html(pp, pdf) if pp else ""
    nxt = f'<div class="next"><b>{T("下一步建议")}</b>{e(data["next"])}</div>' if data.get("next") else ""
    return (pending_en + f'<p class="verdict">{e(data["verdict"])}</p>{tiles}'
            + (f'<h3 class="hg">{T("唱得好的地方")}</h3><ul class="good">{good}</ul>' if good else "")
            + (f'<h3 class="hi">{T("还可以改进的地方")}</h3><ol class="todo">{todo}</ol>' if todo else "")
            + nxt)


if __name__ == "__main__":
    import sys
    import time
    t0 = time.time()
    print(json.dumps(write_summary(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], os.environ.get("OCR_API_KEY", "local")),
                     ensure_ascii=False, indent=1))
    print(metrics(sys.argv[1]))
    print(f"--- {time.time() - t0:.1f} 秒")


RHYTHM_TOL = 0.30     # 长短误差在 ±30% 以内算准


def rhythm_pairs(job_dir, win=6):
    return [o for o, _ in _rhythm_pairs(job_dir, win)]


def _rhythm_pairs(job_dir, win=6):
    """每个测得出长短的音：[(小节, 第几遍, 小节里第几个有音高的音（从 1 数）, 谱上的音, 谱上几拍, 实际约几拍, 比例)]。
    实际的长度 = 到下一个音起音的间隔（两个都测到起音的才算；10-26 起跨小节的也算——以前只量同一小节里的，
    小节最后一个音的长短从来不量，《到主前》"人"唱短了、前面多了换气的空拍没测出来）；扣掉附近（前后各 win 个音）的快慢——
    整体唱快、唱慢、慢慢变快都不算错，只看这个音和前后的音比长短对不对。比例 = 实际 ÷ 谱上（1 = 正好）"""
    import csv
    rows, idx = [], {}
    try:
        with open(os.path.join(job_dir, "rhythm_notes.csv"), encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                try:
                    k = (int(r["小节"]), int(r.get("第几遍") or 1))
                    idx[k] = idx.get(k, 0) + 1
                    rows.append((k, idx[k], r.get("谱子上的音") or "", float(r["拍子位置"]),
                                 float(r["起音(秒)"]) if r.get("起音(秒)") not in (None, "") else None, r.get("整首第几遍") or "1"))
                except (KeyError, ValueError):
                    continue
    except OSError:
        return []
    pairs = []                                                 # (第一个音, 谱上拍数, 实际秒数 ÷ 谱上拍数)
    for a, b in zip(rows, rows[1:]):
        if a[4] is None or b[4] is None or b[3] <= a[3] or a[5] != b[5]:   # 拍子位置往回走（反复回去重唱的地方）、跨到整首的下一遍（中间有间奏，10-27）不算
            continue
        exp, act = b[3] - a[3], b[4] - a[4]
        if act > 0:
            pairs.append((a, exp, act / exp))
    if len(pairs) < 4:
        return []
    raw = [p[2] for p in pairs]
    out = []
    for i, (a, exp, v) in enumerate(pairs):
        ratio = v / statistics.median(raw[max(0, i - win):i + win + 1])
        out.append(((a[0][0], a[0][1], a[1], a[2], exp, exp * ratio, ratio), a[5]))   # 后一项：整首第几遍（10-27）
    return out


def passes_of(job_dir):
    """整首唱了几遍：结果里那份谱子头上的 passes（10-27，网站认出来以后写上）；没写就是 1"""
    try:
        with open(os.path.join(job_dir, "score.txt"), encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r"^\s*passes\s*:\s*(\d)", line)
                if m:
                    return int(m.group(1))
    except OSError:
        pass
    return 1


def pass_scores(job_dir):
    """整首唱了几遍时每一遍的数字：[(第几遍, 唱准的比例或 None, 长短准的比例或 None), ...]；只唱了一遍是 []。
    notes.csv 按唱的先后排，整首几遍时每一遍的音数一样多，按位置分；节奏按 rhythm_notes.csv 的"整首第几遍" """
    n = passes_of(job_dir)
    if n < 2:
        return []
    acc = [[0, 0] for _ in range(n)]
    rows = note_grades(job_dir)                              # 唱准 = 谱上没标黄、红的音（10-28，和 accuracy 一样）
    for i, (row, g) in enumerate(rows):
        if g is None:
            continue
        b = acc[i * n // len(rows)]
        b[0] += 1
        b[1] += g not in ("off", "bad")
    rh = [[0, 0] for _ in range(n)]
    for o, blk in _rhythm_pairs(job_dir):
        k = int(blk) - 1 if str(blk).isdigit() and 0 < int(blk) <= n else 0
        rh[k][0] += 1
        rh[k][1] += abs(o[6] - 1) <= RHYTHM_TOL
    return [(k + 1, acc[k][1] / acc[k][0] if acc[k][0] else None, rh[k][1] / rh[k][0] if rh[k][0] else None) for k in range(n)]


def rhythm_score(job_dir, tol=RHYTHM_TOL):
    """节奏准的音：(准的个数, 测到的个数)；测不出来返回 (0, 0)。和"唱准的音"同一个思路，误差在 ±tol 以内算准"""
    pr = rhythm_pairs(job_dir)
    return sum(abs(p[6] - 1) <= tol for p in pr), len(pr)


def _beats(x):
    """拍数说成人话：0.5 → 半拍，1 → 一拍，0.25 → 四分之一拍，其他写约几拍"""
    names = {0.25: "四分之一拍", 0.5: "半拍", 0.75: "四分之三拍", 1: "一拍", 1.5: "一拍半", 2: "两拍", 3: "三拍", 4: "四拍"}
    r = round(x * 4) / 4
    return names.get(r, f"约 {x:.1f} 拍")


def rhythm_wrong(job_dir, score_file=None, tol=RHYTHM_TOL):
    """长短明显不对的音（给写总评的模型看；模型只能说这里列出的位置）：
    ["第11小节第1个音：谱上 6 是半拍，唱成了约 0.8 拍（唱长了）", ...]（位置不带歌词，10-26）"""
    out = []
    for bar, ps, i, label, exp, act, ratio in rhythm_pairs(job_dir):
        if abs(ratio - 1) <= tol:
            continue
        name = f"第{bar}小节" + (f"（第{ps}遍）" if ps > 1 else "") + f"第{i}个音"
        out.append(f"{name}：谱上 {label} 是{_beats(exp)}，唱成了约 {act:.1f} 拍（{'唱长了' if ratio > 1 else '唱短了'}）")
    return out
