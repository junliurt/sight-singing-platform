# -*- coding: utf-8 -*-
"""
看图识谱：把简谱截图交给视觉大模型，转写成本项目的谱子格式（.score.txt）。

两种方法：
  simple  整张图一次交给模型，让模型直接写出 唱名:拍数（最早的做法，留作对照）
  rows    （默认）分四步，准确得多：
          1. 程序用图像处理把图上的字聚成一行一行，拼成一张带编号的图，问模型哪几号是音符行
             （选择题；让模型直接报每行的坐标，行数和位置都会编错）；同时问曲名、调号、拍号、速度；
          2. 把每一行音符裁出来放大，逐行识别；
          3. 模型只"描述看到的样子"（几条下划线、上下几个点、有没有附点和横杠），
             拍数由程序计算，不让模型做算术；每次都附上几行示范（截图 + 标准答案）；
          4. 每行识别几次（默认 3 次），按小节投票，优先选拍数正确、出现次数最多的写法。

支持任何"兼容 OpenAI 接口"的服务商，例如：
  阿里云    base_url=https://dashscope.aliyuncs.com/compatible-mode/v1   模型 qwen3-vl-plus
  智谱      base_url=https://open.bigmodel.cn/api/paas/v4/               模型 glm-4.5v
  自己的 GPU 上用 vLLM 跑的开源模型   base_url=http://127.0.0.1:8000/v1

用法：
  python score_ocr.py 谱子截图.jpg --base-url ... --model ... --key-file 密钥文件 [-o 输出.score.txt]
  （密钥也可以用环境变量 OCR_API_KEY 传入）
"""
import argparse
import base64
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from openai import OpenAI, Timeout
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as ndi

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import analyze_singing as A  # noqa: E402
import marks as M  # noqa: E402

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

FENCE = re.compile(r"```[a-zA-Z]*\s*\n(.*?)```", re.S)

# ---------------------------------------------------------------- 方法一：整张图直接转写

PROMPT = """这是一张简谱的截图。请把**主旋律**一个音一个音地转写成下面的文本格式，只输出一个代码块，代码块外不要写任何文字。

格式：
```
title: 曲名（谱面上的标题，没有就写"未命名"）
key: 调号（如 1=F 就写 F；1=♭B 写 Bb；1=♯F 写 F#）
beats_per_bar: 每小节拍数（拍号 2/4 写 2，3/4 写 3，4/4 写 4，6/8 写 6）
tempo: 速度（如 ♩=90 写 90；没有标就写 0）
第1小节的音 用空格分开
第2小节的音
……
```

规则（务必逐条遵守）：
1. **每一行恰好对应谱面上的一个小节**（两条竖线之间）。从第一行谱的第一个小节开始，按从左到右、从上到下的顺序，不要漏行，不要合并小节。
2. 每个音写成 `唱名:拍数`，例如 `5:0.25`。
   - 唱名 1–7；休止符 0 写成 `0:拍数`。
   - **数字下面有一个点**（低八度）在唱名后加 `_`，如 `5_`；两个点加 `__`。**数字上面有点**（高八度）加 `'`，如 `1'`。
   - 升号写在前面 `#4`，降号写 `b7`（可以和八度一起用，如 `#4_`）。
3. 拍数（以 4 分音符为 1 拍）：
   - 数字下面**没有横线** = 1；**一条横线**（八分音符）= 0.5；**两条横线**（十六分音符）= 0.25；三条 = 0.125。
   - 数字后面的**附点** `·` 表示再加一半：`5·` = 1.5，一条横线加附点 = 0.75。
   - 数字后面每个**增时线** `–`（横杠）再加 1 拍，合并到前面那个音里，例如 `1 – –` 写成 `1:3`。
   - 连音线连接**同一个音**时（延音线），两个音都写，前一个后面加 ~。
   - 三连音：三个音各写 拍数×2/3（如三个八分三连音各写 0.333）。
4. **每一小节所有音的拍数之和必须等于 beats_per_bar**（弱起的第一小节和最后一小节除外）。写完请自己逐行检查一遍。
5. 反复记号：反复开始的小节在行首加 `|:`，反复结束的小节在行尾加 `:|`。如果有 1. 2. 房子（不同结尾）、D.C.、D.S. 等，请**按演唱顺序完全展开**写出来，不要用反复记号。
6. 只转写一个声部（最上面的主旋律）；忽略歌词、和弦、指法、表情记号。
"""

# ---------------------------------------------------------------- 方法二：分行 + 描述 + 投票

HEADER_PROMPT = """这是一张简谱。请只输出一个 JSON（放在代码块里），不要写别的：
```
{"number": "387", "title": "曲名", "key": "F", "beats_per_bar": 2, "tempo": 90}
```
- number：标题左边（常在左上角的方框里）印着的诗歌编号，就是诗歌本里的第几首，例如 387；没有就写 ""。
- title：谱面上的标题，不带编号（没有就写"未命名"）。
- key：调号，1=F 写 "F"，1=♭B 写 "Bb"，1=♯F 写 "F#"。
- beats_per_bar：拍号 2/4 写 2，3/4 写 3，4/4 写 4，6/8 写 6。
- tempo：速度，♩=90 写 90，没有标就写 0。
"""

def numbered_title(number, title):
    """诗歌本里的歌，曲名前面带编号："387 主是我的诗歌"（10-26 你定的）。编号只认 1–4 位数字；
    谱子库认歌时会去掉开头的编号（library.norm_title），带不带编号都是同一首"""
    title = str(title or "").strip() or "未命名"
    number = re.sub(r"\D", "", str(number or ""))
    if not number or len(number) > 4 or title == "未命名" or re.match(rf"{number}\D", title):
        return title
    return f"{int(number)} {title}"


PICK_PROMPT = """这张图是把一张简谱按文字行切开后上下排列的，每一条左边有蓝色编号。
请找出哪些编号是**简谱的音符行**（由数字 0–7 组成的旋律，常带下划线、点、横杠和小节竖线），
不要选歌词行、标题、调号拍号说明、页眉页脚、说明文字。每一条的上下边缘可能带着相邻行的一小部分，按这一条**中间**的内容判断。
只输出一个 JSON（放在代码块里）：
```
{"rows": [{"id": 编号, "bars": 小节数, "part": "声部标记", "sung": true}, ...]}
```
- **每一条音符行都要列出来**，不要漏；bars 是这一条音符行里有几个小节（看竖线）。
- part：这一条音符行**最左边**写的声部标记，照抄，例如 "S."、"A."、"S.A."、"T."、"B."、"T.B."、"piano"、"女高"、"男齐"；
  没有标记就写 ""。如果歌词开头写着"男齐:""女声:"之类，也写进 part。
- sung：这一条音符行下面有没有歌词（有歌词 = true，钢琴、前奏、间奏没有歌词 = false）。
"""

GROUP_PROMPT = """这是一页简谱，每一行文字的左边都标了蓝色编号。只回答两个关于版面的问题，输出一个 JSON（放在代码块里）：
```
{"groups": [[编号, 编号], ...], "paren": [[开始行编号, 结束行编号], ...]}
```
- groups：**多声部的行组**。合唱谱、带和声的谱子会把两行或三行音符上下排在一起、同时进行，左边用一个大括号 {{ 或方括号 [ 把这几行连起来（有时是一条贯穿几行的长竖线），各行的小节线上下对齐。
  每组按从上到下写出这几行的编号。单独一行的旋律不是行组，不要写；歌词行不要写。
- paren：**被一对大括号 ( ) 括起来的音符行**：一个大的 ( 写在某一行开头第一个音的前面，对应的 ) 写在同一行或后面某一行最后一个音的后面，中间的整段都在括号里。
  写出每一对括号的 [开始行编号, 结束行编号]（同一行就写两个一样的编号）。这是钢琴的前奏、间奏或尾奏，不唱。只括住一两个音的小括号不算。
没有就写空列表。
"""

ROW_PROMPT = """这是简谱中的一行（图片上下边缘可能带着相邻行或歌词的一部分，只看中间完整的那一行音符）。
请逐个音描述你看到的样子，只输出一个代码块：
- **每个小节写一行**（小节之间是竖线），按从左到右的顺序。
- 每个音写成一个记号，记号之间用空格分开。记号的写法：
  数字（0–7，0 是休止符；数字前有升号写 #，降号写 b）
  + 数字**下方**每有一个点写一个 _ ，**上方**每有一个点写一个 '
  + 数字**下面**有几条横线就写 /几（没有横线就不写）
  + 数字右边有附点（小圆点 ·）就再写一个 .
- 增时线（数字后面单独的短横 –）单独写成一个 - 。
- 延音线（圆弧连着两个**相同**的数字）在前一个记号后面加 ~ ；连着不同数字的圆弧（圆滑线）不用管。
- 小节前有反复记号 |: 就在那一行最前面写 |: ；小节后有 :| 就在那一行最后写 :| 。
- 歌词、和弦、指法、表情记号都不要写。

要点：横线要按每个数字**单独**数——一条长横线可能同时在好几个数字下面；有两条横线时，第二条往往只在其中几个数字下面。
{part_hint}这首歌每小节 {bpb} 拍（四分音符 = 1 拍；一条横线 = 0.5 拍，两条 = 0.25 拍；附点再加一半；每个 - 再加 1 拍），写完请核对每小节的拍数。{bars_hint}
"""

# 示范：截图 + 标准答案（song 用来在测试时排除同一首歌）
def load_examples():
    """识谱的示范（examples/examples.json，12-24 从这里挪出去，开源版换成自己的示范只换那个文件）。没有文件就不给示范"""
    p = os.path.join(HERE, "examples", "examples.json")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as fh:
        return [e for e in json.load(fh).get("examples", []) if os.path.exists(os.path.join(HERE, e["image"]))]


EXAMPLES = load_examples()


def encode_image(im, max_side=2000, min_width=0):
    """图片（路径或 PIL 图）→ JPEG 的 base64。太大就缩小，太窄就放大（顺便去掉照片里的定位等信息）"""
    if isinstance(im, str):
        im = Image.open(im)
    im = im.convert("RGB")
    w, h = im.size
    s = 1.0
    if min_width and w < min_width:
        s = min_width / w
    if max(w, h) * s > max_side:
        s = max_side / max(w, h)
    if abs(s - 1) > 0.01:
        im = im.resize((int(w * s), int(h * s)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def stroke_width(im):
    """笔画有多粗（像素）：每一行里连续墨迹段长度的中位数（数字的竖笔、横笔都算在内）"""
    a = np.asarray(im.convert("L"))
    ink = a < 160
    runs = []
    for row in ink[::3]:
        d = np.diff(np.r_[0, row.astype(np.int8), 0])
        s_, e_ = np.where(d == 1)[0], np.where(d == -1)[0]
        runs.extend((e_ - s_).tolist())
    runs = [r for r in runs if r <= 40]                      # 长横线（小节线、延音线不算）
    return float(np.median(runs)) if runs else 0.0


def enhance(crop, min_width=2400):
    """给模型看之前把一行谱子放大、加深（10-23）：扫描的谱子线细、淡时，下划线（八分 / 十六分）和高低音点在 1400 宽的图上只有两三个像素，
    模型常常看漏、看错（《Hi-Ne-Ni》你手工改了约 20 处）。放大到 2400 宽；笔画细的（不到字高的 1/8）再拉开黑白对比。
    试过把墨迹加粗一圈（MinFilter）：时值对得多了，但高低音点错得多了；只放大不加粗最好（《Hi-Ne-Ni》音高+时值 68% → 82%，音高 93% → 97%）"""
    from PIL import ImageOps
    im = crop.convert("RGB")
    w, h = im.size
    s = max(1.0, min_width / w)
    if s > 1.01:
        im = im.resize((int(w * s), int(h * s)), Image.LANCZOS)
    sw = stroke_width(im)
    ch = h * s / 2.5                                          # 一行裁下来大约是 2.5 个字高
    if 0 < sw < ch / 8:
        im = ImageOps.autocontrast(im, cutoff=1)
    return im


def strip_answer(text):
    """去掉思考过程，取出最后一个代码块的内容"""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    m = FENCE.findall(text)
    return (m[-1] if m else text).strip()


def extract_score(text):
    """从模型回答里取出谱子文本（去掉思考过程、代码块标记）"""
    lines = [l.rstrip() for l in strip_answer(text).splitlines()]
    return "\n".join(l for l in lines if l.strip()) + "\n"


def check_score(score_text):
    """检查格式和每小节拍数。返回 (问题列表, 小节数)"""
    problems = []
    with tempfile.NamedTemporaryFile("w", suffix=".score.txt", delete=False, encoding="utf-8") as f:
        f.write(score_text)
        p = f.name
    try:
        title, bpb, expanded = A.parse_score(p)
    except Exception as e:
        os.remove(p)
        return [f"格式错误：{e}"], 0
    os.remove(p)
    seen = set()
    body = [b for b in expanded if not (b[0] in seen or seen.add(b[0]))]
    for i, (no, pas, notes) in enumerate(body):
        tot = sum(n[2] for n in notes)
        if abs(tot - bpb) > 0.02 and i not in (0, len(body) - 1):
            problems.append(f"第{no}小节拍数之和是 {tot:g}，应该是 {bpb:g}")
    return problems, len(body)


# ---------------------------------------------------------------- 记号 → 唱名:拍数

TOK = re.compile(r"^([#b]?)([0-7])(.*)$")


def parse_token(tok):
    """'7_/2.' → ('7_', 0.375, 是否延音到下一个)。认不出返回 None"""
    m = TOK.match(tok)
    if not m:
        return None
    acc, d, rest = m.groups()
    lows, highs = rest.count("_"), rest.count("'")
    if lows and highs:   # "7_'"：上下都有点不可能，上面的是模型把贴着数字的弧线看成了点（11-02《感谢诗》尾声）
        highs = 0
    lines = re.search(r"/(\d)", rest)
    n = int(lines.group(1)) if lines else 0
    dots = rest.replace("/" + lines.group(1), "").count(".") if lines else rest.count(".")
    beats = 0.5 ** n * (1.5 if dots == 1 else 1.75 if dots >= 2 else 1)
    lab = acc + d + ("" if d == "0" else "_" * lows + "'" * highs)
    return lab, beats, "~" in rest, ("(" if "(" in rest else "") + (")" if ")" in rest else "")


NOTE_TOK = re.compile(r"[#b]?[0-7][_'./\d~()]*|-+|\|:?|:\||[_'.~]+|/\d|[()]")   # 圆滑线用 ( ) 标在记号后面


def looks_like_notes(line):
    """这一行像不像谱子：至少有一个音，并且 80% 以上的记号都是音符、横杠、小节线"""
    toks = line.replace("|", " | ").replace(": |", ":|").replace("| :", "|:").split()
    if not toks:
        return False
    good = sum(bool(NOTE_TOK.fullmatch(t)) or t in ("(", ")") for t in toks)
    return good >= 0.8 * len(toks) and any(re.match(r"[#b]?[0-7]", t) for t in toks)


def normalize_row(text):
    """模型回答 → 小节列表，每个小节是记号列表（反复记号保留为 '|:' ':|'）"""
    text = strip_answer(text)
    text = (text.replace("·", ".").replace("–", "-").replace("—", "-").replace("－", "-")
            .replace("‘", "'").replace("’", "'").replace("＿", "_"))
    bars = []
    for line in text.splitlines():
        line = line.strip()
        if not line or ":" in line.replace("|:", "").replace(":|", "") or "：" in line or "声部" in line:
            continue  # 跳过 "第1小节：""声部：S." 之类的说明
        if not looks_like_notes(line):
            continue  # 跳过文字说明（有的模型会把"思考过程"写进回答里）
        # |: 是新小节的开头，:| 是小节的结尾，| 是普通小节线
        line = line.replace("|:", "\x03 \x01 ").replace(":|", " \x02 \x03").replace("|", "\x03")
        for part in line.split("\x03"):
            toks = []
            for t in part.replace("\x01", "|:").replace("\x02", ":|").split():
                # 模型有时把点、横线数写成单独的记号（"5 _"、"3 /2"），并到前一个音上
                if toks and re.fullmatch(r"(?=.)[_'.~]*(/\d)?[_'.~]*", t) and TOK.match(toks[-1]):
                    toks[-1] += t
                else:
                    toks.append(t)
            if any(t not in ("|:", ":|") for t in toks):
                bars.append(toks)
    return bars


def bar_to_notes(toks):
    """一个小节的记号 → [(唱名, 拍数)], 反复开始, 反复结束, 认不出的记号"""
    notes, bad, tie, pending = [], [], False, ""
    start, end = "|:" in toks, ":|" in toks
    for t in toks:
        if t in ("|:", ":|"):
            continue
        if t in ("(", ")"):                                   # 单独写的圆滑线记号：( 挂到下一个音，) 挂到上一个音
            if t == "(":
                pending += "("
            elif notes:
                notes[-1][2] += ")"
            continue
        if re.fullmatch(r"-+", t):
            if notes:
                notes[-1][1] += len(t)
            else:
                bad.append(t)
            continue
        p = parse_token(t)
        if p is None:
            bad.append(t)
            continue
        lab, beats, nxt_tie, slur = p
        notes.append([lab, beats, pending + slur + ("~" if nxt_tie else "")])   # ~：延音线连到下一个音（谱上照样是两个音）
        pending = ""
    return notes, start, end, bad


def bar_line(notes, start, end):
    s = " ".join(f"{n[0]}:{round(n[1], 4):g}{n[2] if len(n) > 2 else ''}" for n in notes)
    return ("|: " if start else "") + s + (" :|" if end else "")


def bar_ok(notes, bpb):
    return abs(sum(n[1] for n in notes) - bpb) < 0.02


# ---------------------------------------------------------------- 调用模型

def thinking_body(base_url, on):
    """不同服务商"打开/关闭思考模式"的参数写法不一样"""
    if "aliyuncs" in base_url or "dashscope" in base_url:
        return {"enable_thinking": on}
    if "bigmodel" in base_url:
        return {"thinking": {"type": "enabled" if on else "disabled"}}
    return {"chat_template_kwargs": {"enable_thinking": on}}  # 自己用 vLLM 部署的 Qwen


class Caller:
    def __init__(self, base_url, model, api_key, timeout=180, extra=None, max_tokens=4096, temperature=0.1,
                 think_max_tokens=None):
        # 连接超时设短、多重试几次：服务器出网偶尔丢包、DNS 偶尔解析失败，别让一次请求卡住几分钟
        self.client = OpenAI(api_key=api_key, base_url=base_url, max_retries=4,
                             timeout=Timeout(timeout, connect=15.0))
        self.base_url = base_url
        self.model, self.extra, self.max_tokens, self.temperature = model, extra or {}, max_tokens, temperature
        self.think_max_tokens = think_max_tokens or max_tokens  # 思考模式要写很长的推理，回答上限要大一些
        self.usage = dict(calls=0, input=0, output=0)  # 累计用量，用来估算费用
        self.lock = threading.Lock()

    def __call__(self, messages, temperature=None, think=None):
        """think：True/False 打开/关闭思考模式；None 用模型默认"""
        kw = dict(self.extra)
        if think is not None:
            kw["extra_body"] = {**kw.get("extra_body", {}), **thinking_body(self.base_url, think)}
        r = self.client.chat.completions.create(
            model=self.model, messages=messages, max_tokens=self.think_max_tokens if think else self.max_tokens,
            temperature=self.temperature if temperature is None else temperature, **kw)
        u = getattr(r, "usage", None)
        with self.lock:
            self.usage["calls"] += 1
            if u:
                self.usage["input"] += u.prompt_tokens or 0
                self.usage["output"] += u.completion_tokens or 0
        return r.choices[0].message.content or ""


def user_msg(image_url, text):
    return {"role": "user", "content": [{"type": "image_url", "image_url": {"url": image_url}},
                                        {"type": "text", "text": text}]}


def read_json(raw):
    """取出回答里的 JSON：先看最后一个代码块，不行就在整段回答里从后往前找能解析的 {...}"""
    m = re.search(r"\{.*\}", strip_answer(raw), re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except ValueError:
            pass
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S)
    found = []  # (结束位置, 开始位置, 对象)，取结束得最晚的最外层那个
    for st in [i for i, c in enumerate(text) if c == "{"]:
        depth = 0
        for k in range(st, len(text)):
            depth += {"{": 1, "}": -1}.get(text[k], 0)
            if depth == 0:
                try:
                    found.append((k, -st, json.loads(text[st:k + 1])))
                except ValueError:
                    pass
                break
    if found:
        return max(found, key=lambda f: (f[0], f[1]))[2]
    raise ValueError("回答里没有 JSON：" + (raw or "")[-200:])


# ---------- 找文字行（图像处理，不靠模型报坐标：试过让模型直接给每行的位置，行数和位置都会编错）

def ink_mask(im):
    """和背景色明显不同的像素（背景色 = 出现最多的颜色，所以黄底、红字也能处理）"""
    a = np.asarray(im.convert("RGB")).astype(int)
    q = (a // 16).reshape(-1, 3)
    vals, cnt = np.unique(q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2], return_counts=True)
    v = vals[cnt.argmax()]
    bg = np.array([v // 256, (v // 16) % 16, v % 16]) * 16 + 8
    return np.abs(a - bg).max(2) > 80


def find_lines(im):
    """把图上的字按中心高度聚成一行一行。返回 ([dict(top, bottom)], 字高)"""
    m = ink_mask(im)
    lab, n = ndi.label(m)
    box = np.array([(s[0].start, s[0].stop, s[1].start, s[1].stop) for s in ndi.find_objects(lab)])
    if not len(box):
        return [], 0
    hs, ws = box[:, 1] - box[:, 0], box[:, 3] - box[:, 2]
    big = hs[hs > 4]
    ch = float(np.median(big[big >= np.percentile(big, 50)])) if len(big) else 20.0  # 字的大致高度
    # 只用"字"来定行：去掉点、下划线、圆弧、小节竖线、边框
    main = (hs >= 0.5 * ch) & (hs <= 1.6 * ch) & (ws <= 2.5 * ch)
    cy = (box[:, 0] + box[:, 1]) / 2
    idx = np.where(main)[0]
    idx = idx[np.argsort(cy[idx])]
    groups = []
    for i in idx:
        if groups and cy[i] - np.mean(cy[groups[-1]]) < 0.45 * ch:
            groups[-1].append(i)
        else:
            groups.append([i])
    lines = [dict(top=float(np.percentile(box[g, 0], 10)), bottom=float(np.percentile(box[g, 1], 90)))
             for g in groups]
    # 上下重叠的合并（例如"（副歌）"这种小字和旁边的音符被分成了两行）
    merged = []
    for L in lines:
        if merged:
            P = merged[-1]
            ov = P["bottom"] - L["top"]
            if ov > 0.3 * min(P["bottom"] - P["top"], L["bottom"] - L["top"]):
                P["top"], P["bottom"] = min(P["top"], L["top"]), max(P["bottom"], L["bottom"])
                continue
        merged.append(dict(L))
    return merged, ch


def crop_line(im, L, ch, up=0.6, down=1.0):
    """裁出一行，上面多留 up 个字高、下面多留 down 个字高，免得切掉高音点、下划线和低音点"""
    w, h = im.size
    return im.crop((0, int(max(0, L["top"] - up * ch)), w, int(min(h, L["bottom"] + down * ch))))


def label_font(size=40):
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            pass
    return ImageFont.load_default()


def labeled_page(im, lines):
    """整页图，左边加一条白边，每一行文字标上和拼图一样的蓝色编号（问版面：行组、括号）"""
    lw = 90
    out = Image.new("RGB", (im.width + lw, im.height), "white")
    out.paste(im, (lw, 0))
    d = ImageDraw.Draw(out)
    font = label_font(40)
    for i, L in enumerate(lines):
        d.text((8, (L["top"] + L["bottom"]) / 2 - 22), str(i + 1), fill="blue", font=font)
    return out


def page_layout(raw, n_lines):
    """版面回答 → ([行组（每组是行号列表）], {括号里的行号})，行号从 0 开始；回答不合规就当没有"""
    try:
        j = read_json(raw) if raw else {}
    except Exception:  # noqa: BLE001
        j = {}
    ok = lambda x: isinstance(x, (int, float)) and 1 <= int(x) <= n_lines
    groups, paren = [], set()
    for g in (j.get("groups") or []) if isinstance(j, dict) else []:
        if isinstance(g, list):
            ids = sorted({int(x) - 1 for x in g if ok(x)})
            if len(ids) >= 2:
                groups.append(ids)
    for x in (j.get("paren") or []) if isinstance(j, dict) else []:
        if isinstance(x, list) and len(x) == 2 and ok(x[0]) and ok(x[1]):   # [开始行, 结束行]：中间的行都在括号里
            paren |= set(range(int(min(x)) - 1, int(max(x))))
        elif ok(x):
            paren.add(int(x) - 1)
    return groups, paren


def composite(crops):
    """把各行竖着拼起来，左边标蓝色编号"""
    w = max(c.size[0] for c in crops)
    lw, gap = 90, 14
    out = Image.new("RGB", (w + lw, sum(c.size[1] for c in crops) + gap * (len(crops) + 1)), "white")
    d = ImageDraw.Draw(out)
    font = label_font(40)
    y = gap
    for i, c in enumerate(crops):
        out.paste(c, (lw, y))
        d.text((10, y + c.size[1] / 2 - 22), str(i + 1), fill="blue", font=font)
        y += c.size[1]
        d.line((0, y + gap / 2, w + lw, y + gap / 2), fill="gray", width=2)
        y += gap
    return out


def get_layout(call, im, think=None, call2=None):
    """第 1 步：曲名、调号、拍号、速度（整张图）+ 哪几行是音符行（拼图选择题），两个请求同时发"""
    lines, ch = find_lines(im)
    if not lines:
        raise RuntimeError("图上没有找到文字")
    crops = [crop_line(im, L, ch) for L in lines]
    with ThreadPoolExecutor(3) as ex:
        # 曲名、调号、拍号、速度总在谱子最上面：只裁上面一部分放大给模型看（整张大图缩小后，"1=E"这样的小字看不清）
        head = im.crop((0, 0, im.width, int(im.height * 0.35))) if im.height > 1.2 * im.width else im
        # 标题/调号由主模型认（网站的主模型是 Qwen3.8；实测 Gemma 会把"盼望不熄"的"1=E"认成 B）
        f1 = ex.submit(call, [user_msg(encode_image(head, min_width=1400), HEADER_PROMPT)], think=think)
        f2 = ex.submit(call, [user_msg(encode_image(composite(crops), max_side=2400), PICK_PROMPT)], think=think)
        # 版面（多声部行组、括号里的前奏）要看整页才知道，单独问一次
        f3 = ex.submit(call, [user_msg(encode_image(labeled_page(im, lines)), GROUP_PROMPT)], think=think) if len(lines) >= 2 else None
        raw1, raw2 = f1.result(), f2.result()
        raw3 = f3.result() if f3 else ""
    info = read_json(raw1)
    info["title"] = numbered_title(info.get("number"), info.get("title"))
    groups, paren = page_layout(raw3, len(lines))
    # 用图像测量复核：音符行中间一定有小节线；歌词行、标题行没有（最多只有页面左右的边框线）
    mask = M.ink_mask(np.asarray(im))
    stats = []
    for j, L in enumerate(lines):
        st = {}
        M.measure_row(mask, L["top"], L["bottom"], lines[j - 1]["bottom"] if j else 0,
                      lines[j + 1]["top"] if j + 1 < len(lines) else im.size[1], ch, stats=st)
        stats.append(st)
    is_music = lambda j: stats[j].get("digits", 0) >= 1 and stats[j].get("inner_barlines", 0) >= 1
    # 模型选了、数字又多的行，量不到小节线也算音符行（10-23《Hi-Ne-Ni》：扫描的小节线很细、只比数字高一点，
    # 第 4 行上面又有弧线和和弦字母，一条小节线也没量到，整行被扔掉，它的歌词挂到上一行成了"第二段"，还被当成反复）。
    # 歌词行、标题行数字少；模型也很少把它们选成音符行
    model_music = lambda j: is_music(j) or stats[j].get("digits", 0) >= 10
    picked, dropped = {}, []  # 文字行编号 → dict(bars, part, sung)；模型选了但复核没过的（写进识谱记录）
    for r in read_json(raw2).get("rows", []):
        try:
            i = int(r.get("id", 0)) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(lines) and model_music(i) and i not in picked:
            picked[i] = dict(bars=int(r.get("bars") or 0), part=str(r.get("part") or "").strip(),
                             sung=bool(r.get("sung", True)))
        elif 0 <= i < len(lines) and i not in picked:
            dropped.append((i + 1, stats[i].get("digits", 0), stats[i].get("inner_barlines", 0)))
    for j in range(len(lines)):  # 模型漏选、但测量上明显是音符行的，补上
        if j not in picked and stats[j].get("digits", 0) >= 4 and stats[j].get("inner_barlines", 0) >= 2:
            picked[j] = dict(bars=0, part="", sung=True)
    # 两条"音符行"挨得太近（中间不到半个字高）时只留一条：真正的两行音符之间总隔着歌词或空白。
    # 例如标题"愿神怜悯"的"忄"旁一竖像小节线，标题行又紧挨着第一行音符，裁出来的图里带着半行音符。
    # 只去掉明显弱的那条（合唱谱里 S. 和 A. 两行也挨得很近，两条都是真的音符行，都要留）
    strength = lambda j: stats[j].get("inner_barlines", 0) * 100 + stats[j].get("digits", 0)
    for j in sorted(picked):
        k = j + 1
        if j in picked and k in picked and lines[k]["top"] - lines[j]["bottom"] < 0.5 * ch:
            weak, strong = (j, k) if strength(j) < strength(k) else (k, j)
            if stats[weak].get("inner_barlines", 0) < stats[strong].get("inner_barlines", 0) or                     stats[weak].get("digits", 0) < 0.5 * stats[strong].get("digits", 0):
                picked.pop(weak)
    # 图上量得到的行组（左边把几行音符连起来的方括号、竖线）为准；模型的回答只补量不到的（11-02《感谢诗》尾声三行一组，
    # 模型只说了上面两行，第三行被当成单独一段旋律接在最后）
    geo = bracket_groups(mask, lines, picked, ch)
    span = lambda g: (min(g), max(g))
    groups = geo + [g for g in groups if not any(span(g)[0] <= span(x)[1] and span(x)[0] <= span(g)[1] for x in geo)]
    # 多声部行组只数音符行（模型可能把夹在中间的歌词行也写进组里）
    members = {}
    for gi, g in enumerate(_voice_groups(groups, picked)):
        for k, i in enumerate(g):
            members[i] = (k + 1, len(g), gi)                 # 第几行、组里几行、第几组（合唱谱按组排声部，11-03）
    # 复核"行组"：没有歌词的练习谱（如"练习曲一"）一行行音符挨得很近，模型会当成多声部行组，
    # 结果问用户"你唱哪一行"，人就卡在那一步。真的行组里几行挨得比组和组之间近；
    # 所以整页音符行之间一行歌词都没有、而且行距几乎一样（最大不到最小的 1.3 倍）时，不算行组
    # 10-25 推广到每行音符下面都有一行歌词的谱（《到主前》：8 行旋律、每行下面一行歌词，排得整整齐齐，模型当成 4 组两声部，每组只留了第一行，
    # 丢了一半的谱、歌词也全没了）：相邻两行音符之间夹的文字行数都一样、行距也几乎一样 → 一行接一行的旋律，不是行组。
    # 真的合唱谱组内挨得近、组和组之间隔着歌词或空白，排列不会这么均匀（盼望不熄：组内 0 行、组间 1–3 行）
    music = sorted(picked)
    if members and len(music) >= 3 and not geo:
        between = {b - a - 1 for a, b in zip(music, music[1:])}
        gaps = [lines[b]["top"] - lines[a]["bottom"] for a, b in zip(music, music[1:])]
        pitch = [lines[b]["top"] - lines[a]["top"] for a, b in zip(music, music[1:])]   # 行与行的间距（上沿到上沿，不受下加点、下划线影响）
        if (between == {0} and min(gaps) > 0 and max(gaps) < 1.3 * min(gaps)) or                 (len(between) == 1 and 0 not in between and min(pitch) > 0 and max(pitch) < 1.5 * min(pitch)):
            members = {}
    rows = [dict(index=i, crop=crops[i], voice=members.get(i, (1, 1))[0], nvoices=members.get(i, (1, 1))[1],
                 group=members[i][2] if i in members else None, paren=i in paren, top=lines[i]["top"], bottom=lines[i]["bottom"], **v)
            for i, v in picked.items()]
    rows.sort(key=lambda r: r["index"])
    info["rows"], info["lines"], info["ch"], info["dropped"] = rows, lines, ch, dropped
    return info, raw1 + "\n\n-----\n\n" + raw2 + ("\n\n（版面）\n" + raw3 if raw3 else "")


def bracket_groups(mask, lines, picked, ch):
    """图上量行组：左边一条细高的竖线或方括号（合唱谱把同时唱的几行连在一起）竖着盖住了哪几行音符（行中心在它的上下范围里）。
    至少盖住两行音符才算；比页面一半还高的是边框，不算。同一组的方括号和竖线各量到一次，只留大的。返回 [[行号, ...], ...]"""
    H, W = mask.shape
    out = []
    for c in M.components(mask)[0]:
        if c["x0"] < 0.2 * W and 3 * ch <= c["h"] < 0.45 * H and c["w"] <= 2 * ch:
            g = sorted(i for i in picked if c["y0"] <= (lines[i]["top"] + lines[i]["bottom"]) / 2 <= c["y1"])
            if len(g) >= 2 and g not in out:
                out.append(g)
    return [g for g in out if not any(set(g) < set(h) for h in out)]


def _voice_groups(groups, picked):
    """版面回答里的行组 → 只含音符行的组（至少两行才算一组）。
    组按"从第一个编号到最后一个编号"之间的音符行算：模型给的编号常差一行（11-02《感谢诗》：两声部的组答成 [21, 24]，
    24 是下面那个声部的歌词行，真正的音符行是 23；以前只认写出来的编号，组里只剩一行，两个声部就被当成两段旋律前后接着唱）"""
    out = []
    for g in groups:
        g = sorted(i for i in picked if min(g) <= i <= max(g))
        if len(g) >= 2:
            out.append(g)
    return out


def example_messages(exclude=()):
    msgs = []
    for ex in EXAMPLES:
        if ex["song"] in exclude:
            continue
        path = os.path.join(HERE, ex["image"])
        msgs.append(user_msg(encode_image(path, min_width=1400),
                             ROW_PROMPT.format(bpb=ex["bpb"], bars_hint=f"这一行有 {ex['bars']} 个小节。", part_hint="")))
        msgs.append({"role": "assistant", "content": "```\n" + ex["answer"] + "\n```"})
    return msgs


PART_HINT = ("这是合唱谱。如果这一行音符的**最左边**写着声部标记（如 S.、A.、S.A.、T.、B.、T.B.、piano、女高、男齐），"
             "请在代码块的**第一行**写「声部：标记」（照抄）；没有标记就不写这一行。\n")


def row_part(raw):
    """从回答里取出"声部：S."这样的标记"""
    m = re.search(r"声部\s*[:：]\s*([^\n`]*)", strip_answer(raw) or "")
    return m.group(1).strip() if m else ""


def beats_of_line(line):
    """小节的文本（"1':0.5 7:0.25 … :|"）→ 拍数"""
    return sum(float(t.split(":")[1].rstrip("~()")) for t in line.split() if ":" in t and t not in ("|:", ":|"))


def beat_hint(bars, bpb):
    """拍数不对的小节 → 再认一遍时加的提示（10-23）：告诉模型上一次哪几小节几拍、应该几拍，让它重数横线、附点、增时线"""
    bad = [(k + 1, beats_of_line(b["line"])) for k, b in enumerate(bars) if not b["ok"]]
    if not bad:
        return ""
    return ("上一次认出的" + "、".join(f"第 {k} 小节是 {n:g} 拍" for k, n in bad) + f"（应为 {bpb:g} 拍），"
            "请逐个数字重数它下面的横线（一条 /1、两条 /2）、右边的附点和后面的增时线，再核对拍数。")


def read_row(call, crop, bpb, n_bars, shots, temperature, think=None, ask_part=False, extra=""):
    hint = (f"这一行大约有 {n_bars} 个小节。" if n_bars else "") + extra
    prompt = ROW_PROMPT.format(bpb=bpb, bars_hint=hint, part_hint=PART_HINT if ask_part else "")
    raw = call(shots + [user_msg(encode_image(enhance(crop), min_width=1400), prompt)], temperature=temperature, think=think)
    bars, tok_bars = [], []
    for toks in normalize_row(raw):
        notes, s, e, bad = bar_to_notes(toks)
        if notes:
            bars.append(dict(line=bar_line(notes, s, e), ok=bar_ok(notes, bpb), bad=bad, toks=toks))
            tok_bars.append(toks)
    return bars, raw, tok_bars


def idents_of(tok_bars):
    """模型的回答 → 每个小节的 [(数字, 八度)]，例如 [('5', -1), ('#4', 0)]"""
    out = []
    for toks in tok_bars:
        cur = []
        for t in toks:
            m = TOK.match(t)
            if m:
                acc, d, rest = m.groups()
                oct_ = -rest.count("_") if "_" in rest else rest.count("'")   # 上下都有点时按下面的算（parse_token）
                cur.append((acc + d, oct_, ("(" if "(" in rest else "") + (")" if ")" in rest else "")))
        out.append(cur)
    return out


def merge_row(meas, cands, bpb):
    """
    测量结果（小节线、横线、点……）+ 模型认出的数字 → 这一行的小节。
    只用"数字个数和测量一致"的那几次回答；每个位置的数字按多数决定。对不上就返回 None（改用模型自己的结果）。
    """
    n_meas = sum(len(b["notes"]) for b in meas)
    ok_c = [c for c in cands if n_meas and sum(len(b) for b in c) == n_meas]
    if not ok_c:
        return None
    flat = [[x for b in c for x in b] for c in ok_c]
    idents = [Counter(f[j][0] for f in flat).most_common(1)[0][0] for j in range(n_meas)]
    notes = [n for b in meas for n in b["notes"]]
    octs, slurs = [], []
    for j in range(n_meas):
        val, cnt = Counter(f[j][1] for f in flat).most_common(1)[0]
        octs.append(val if cnt * 2 > len(flat) else 0)
        sv, sc = Counter(f[j][2] if len(f[j]) > 2 else "" for f in flat).most_common(1)[0]
        slurs.append(sv if sc * 2 > len(flat) else "")
    # 两种小节划分：测量到的小节线 / 模型的小节划分（取最常见的一种），哪种拍数对的小节多用哪种
    parts = [[len(b["notes"]) for b in meas]]
    model_part = list(Counter(tuple(len(b) for b in c) for c in ok_c).most_common(1)[0][0])
    if model_part != parts[0]:
        parts.append(model_part)
    best = None
    for pi, part in enumerate(parts):
        bars, j = [], 0
        for k, size in enumerate(part):
            mb = dict(notes=notes[j:j + size], start=False, end=False)
            if pi == 0:
                mb["start"], mb["end"] = meas[k]["start"], meas[k]["end"]
            toks = M.tokens_for(mb, idents[j:j + size], octs[j:j + size])
            ns, s_, e_, bad = bar_to_notes(toks)
            if len(ns) == size and any(slurs[j:j + size]):   # 圆滑线记号按模型多数投票带上
                q, new = 0, []
                for t in toks:
                    if TOK.match(t):
                        new.append(t + slurs[j + q])
                        q += 1
                    else:
                        new.append(t)
                toks = new
                for q, n in enumerate(ns):
                    n[2] = slurs[j + q]
            bars.append(dict(line=bar_line(ns, s_, e_), ok=bar_ok(ns, bpb), bad=bad, toks=toks))
            j += size
        score = sum(b["ok"] for b in bars)
        if best is None or score > best[0]:
            best = (score, bars)
    return best[1]


def vote(cands, n_bars):
    """同一行的几次识别结果 → 一个结果。先定小节数，再逐小节投票（拍数正确的优先）"""
    cands = [c for c in cands if c]
    if not cands:
        return []
    counts = Counter(len(c) for c in cands)
    # 小节数：优先选和版面识别一致、并且出现过的；否则选出现最多的
    n = n_bars if n_bars in counts else counts.most_common(1)[0][0]
    same = [c for c in cands if len(c) == n]
    out = []
    for i in range(n):
        opts = [c[i] for c in same]
        good = [o["line"] for o in opts if o["ok"]]
        pick = Counter(good or [o["line"] for o in opts]).most_common(1)[0][0]
        out.append(next(o for o in opts if o["line"] == pick))
    return out


PART_NAMES = {"S": "女高音", "A": "女低音", "T": "男高音", "B": "男低音",
              "V1": "第一声部（上面一行，一般是主旋律）", "V2": "第二声部（下面一行，一般是和声）", "V3": "第三声部（最下面一行）"}   # 11-03：以前叫"第一行""第二行"，你说不专业
VOICE_PART = re.compile(r"V[1-9]$")   # 没有 S.A.T.B. 标记的多声部谱：按行组里第几行选


def part_set(label):
    """声部标记 → 包含哪些声部，例如 "S.A." → {"S", "A"}，"男齐" → {"T", "B"}，"piano" → {"piano"}"""
    l = re.sub(r"[\s.．:：、，,()（）]", "", str(label or "")).upper()
    if not l:
        return set()
    if "PIANO" in l or "PNO" in l or "钢琴" in l:
        return {"piano"}
    out = set()
    if "男齐" in l or "男声" in l:
        out |= {"T", "B"}
    if "女齐" in l or "女声" in l:
        out |= {"S", "A"}
    if "齐唱" in l or "合唱" in l:
        out |= {"S", "A", "T", "B"}
    for k, v in (("女高", "S"), ("女低", "A"), ("男高", "T"), ("男低", "B"),
                 ("SOPRANO", "S"), ("ALTO", "A"), ("TENOR", "T"), ("BASS", "B")):
        if k in l:
            out.add(v)
            l = l.replace(k, "")  # 英文全称里的字母（如 ALTO 里的 T）不再单独算
    if not out:
        out = {c for c in re.sub(r"SOP|TEN|BAR", lambda m: m.group(0)[0], l) if c in "SATB"}
    return out


class NeedPart(RuntimeError):
    """合唱谱但没有选声部：先问用户唱哪个声部（全部声部都认一遍又慢、结果也没法和一个人的录音对照）"""

    def __init__(self, parts):
        super().__init__("这是合唱谱，请选择声部：" + "、".join(PART_NAMES.get(p, p) for p in parts))
        self.parts = parts


def vocal_parts(rows):
    """这一页有哪些声部可选：有 S.A.T.B. 标记的按标记（不算钢琴）；没有标记但有上下几行一组的，按行组里第几行（V1、V2…）"""
    found = set().union(*(part_set(r.get("part")) for r in rows)) - {"piano"} if rows else set()
    if found:
        return sorted(found, key="SATB".index)
    n = max((r.get("nvoices", 1) for r in rows), default=1)
    return [f"V{i}" for i in range(1, n + 1)] if n >= 2 else []


def pick_part(rows, part):
    """合唱谱只留所选声部的音符行。part 为空：全部保留（一般的单声部谱）"""
    if not part:
        return rows
    if not any(part_set(r.get("part")) for r in rows):
        return rows  # 整页都没有声部标记：当成单声部谱
    # 有声部标记的谱子里，人声的每一行都标了声部；没标的基本是钢琴、前奏、间奏，不要
    # （模型判断"有没有歌词"不可靠，常把钢琴行也说成有歌词，所以不用它）
    return [r for r in rows if part in part_set(r.get("part"))]


def select_rows(rows, part):
    """要读哪些行：括号里的前奏 / 间奏 / 尾奏也读（谱子里保留、标成"不唱"，小节号才和纸谱一致）；
    多声部行组按所选的第几行留一行（单独一行的段落都留）；S.A.T.B. 标记的谱按标记留（pick_part）"""
    kept = rows
    if part and VOICE_PART.match(part):
        k = int(part[1:])
        return [r for r in kept if r.get("nvoices", 1) == 1 or r.get("voice", 1) == min(k, r.get("nvoices", 1))]
    return pick_part(kept, part)


def satb_plan(rows, part, lyric_raw, ch=0):
    """标着 S.A.T.B. 的合唱谱，所选声部 part 一组一组排（11-03《盼望不熄》）。以前只留标着这个声部的行：
    男声不唱的段落（谱上只印了女声两行）整段没有，"男齐："写在歌词前、左边没标记的那一行也被扔了，男声谱 63 小节、女声 67 小节，
    小节号和原谱、伴奏都对不上。现在每一组（同时进行的几行，单独一行也算一组）都占位置：
      有这个声部的行 → "sing"；别的声部在唱、这个声部不在 → "rest"（同样多小节的休止，标成不唱）；
      钢琴前奏、间奏、尾奏（没有歌词、没有声部标记）→ "mute"（照谱留着，标成不唱）；没标声部、有歌词的单独一行是大家一起唱 → "sing"。
    一组几行都没读出标记（模型这次没看清）、但有歌词的：照同一页上行数一样、读出了标记的最近一组补上。
    返回 [(行序号, 方式)]，按谱面先后"""
    vocal = lambda i: bool(lyric_raw.get(i)) and rows[i].get("sung", True) is not False and "piano" not in part_set(rows[i].get("part"))
    labels = lambda ids: [part_set(rows[i].get("part")) for i in ids]
    groups = {}
    for i, r in enumerate(rows):
        if r.get("group") is not None:
            groups.setdefault(r["group"], []).append(i)
    done = {g: ids for g, ids in groups.items() if all(labels(ids)) and not any("piano" in s for s in labels(ids))}
    for g, ids in groups.items():                            # 有几行没读出标记的组（全没读出的要有歌词，钢琴没有）：照最近的、对得上的一组补
        ls = labels(ids)
        if g in done or any("piano" in s for s in ls) or not (any(ls) or any(vocal(i) for i in ids)):
            continue
        near = sorted((abs(rows[o[0]]["index"] - rows[ids[0]]["index"]), o) for o in done.values()
                      if len(o) == len(ids) and all(not s or s == labels([k])[0] for s, k in zip(ls, o)))
        if near:
            for i, o in zip(ids, near[0][1]):
                if not labels([i])[0]:
                    rows[i]["part"], rows[i]["part_guess"] = rows[o].get("part"), True
    plan, seen = [], set()
    for i, r in enumerate(rows):
        if i in seen:
            continue
        ids = groups[r["group"]] if r.get("group") is not None else [i]
        seen.update(ids)
        mine = [k for k in ids if part in labels([k])[0]]
        if mine:
            plan.append((mine[0], "sing"))
        elif any(s - {"piano"} for s in labels(ids)):
            plan.append((ids[0], "rest"))
        elif len(ids) == 1 and vocal(i):
            plan.append((i, "sing"))
        else:
            plan.append((ids[0], "rest" if any(vocal(k) for k in ids) else "mute"))
    # 钢琴谱上方叠着的和弦音（"6 4 3"一个个摞在右手的音上面）会被当成单独一行：紧贴着下面一组钢琴谱（不到 1.2 个字高）的
    # 单独一行钢琴不另占小节（《盼望不熄》第 1 页前奏 8 小节认成了 12 小节）；间奏、尾奏和上下的谱隔得远，不受影响
    gap = lambda a, b: rows[b].get("top", 0) - rows[a].get("bottom", 0)
    return [(i, m) for k, (i, m) in enumerate(plan)
            if not (m == "mute" and rows[i].get("group") is None and k + 1 < len(plan) and plan[k + 1][1] == "mute"
                    and ch and gap(i, plan[k + 1][0]) < 1.2 * ch)]


def has_sung_notes(lines):
    """谱子的行里有没有要唱的音（不唱的小节 "( … )"、歌词行 "# 词1: …"、休止都不算）"""
    return any(not l.startswith(("(", "# ")) and re.search(r"(^|\s)[#b]?[1-7][_']*:", l) for l in lines)


def rest_bar(bpb):
    """一整小节的休止（合唱谱里这个声部不唱的小节）：(谱子写法, 核对页写法)"""
    n = int(bpb)
    line = ["0:1"] * n + ([f"0:{bpb - n:g}"] if bpb - n > 1e-6 else [])
    return " ".join(line), " ".join(["0"] * len(line))


LYRIC_PROMPT = """这是简谱中的一行音符，下面是它的歌词（可能有一行，也可能有两行：第一段、第二段）。
请把这一行下面的歌词从左到右逐字写出来（整行写在一起，不用分小节），只输出一个代码块，每行歌词占一行：
词1: 清 晨 阳 光 照 耀 山 和 水, 小 鸟 欢 唱 歌 声 亮
词2: 夜 晚 星 星 闪 烁 照 大 地, 月 亮 静 静 挂 天 上
规则：字和字之间用空格分开；标点跟在前一个字后面；歌词前面的"1.""2."编号不要写；只写这一行音符下面的歌词，不要写上一行或下一行的。
英文（拉丁字母）歌词照原样写，不要翻译：一个音节唱一个音，音节之间用空格分开，一个单词分成几个音节的用 - 连起来，
例如 "Hi Ne Ni" 或 "Hal-le-lu-jah"；大小写照原谱。
"""


def copies_example(toks):
    """读出的一行歌词是不是照抄了 LYRIC_PROMPT 里的例句（前 6 个字一样）：下面没有歌词的行，模型有时把例句写上（11-02《感谢诗》前奏）"""
    norm = lambda ts: [re.sub(r"\W", "", t) for t in ts if t not in ("-", "_")]
    w = norm(toks)
    return len(w) >= 6 and any(w[:6] == norm(lyric_tokens(m.group(1)))[:6] for m in re.finditer(r"词\d: (.+)", LYRIC_PROMPT))


def latin_syllables(word):
    """一个拉丁字母的单词 → 音节（一个音唱一个）：按 - 分（Hal-le-lu-jah），再按大小写分（原谱印成 "HiNe"、模型读成 "HINe"：Hi- Ne / HI- Ne）"""
    out = []
    for part in word.split("-"):
        out += re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", part).split()
    return [x + "-" for x in out[:-1]] + out[-1:]           # 同一个词的前几个音节末尾带 "-"（Hal- le- lu- jah），唱的时候知道它们是一个词


def lyric_tokens(text):
    """一行歌词 → 每个音的字（10-23）：汉字一个字一个；拉丁字母连着的算一个单词、再按音节分（latin_syllables，以前一个字母算一个字，
    "HiNe Ni" 拆成 H i N e N i，唱的时候也唱不出来）；数字一个一个；标点并进前一个字；单独的 - 是拖腔、_ 是这个音没有字"""
    toks = []
    for t in text.split():
        for m in re.finditer(r"[A-Za-z][A-Za-z'’\-]*|.", t):
            c = m.group(0)
            if len(c) > 1 or c.isascii() and c.isalpha():
                syl = latin_syllables(c.strip("-"))
                toks += syl
                if c.endswith("-") and not syl:
                    toks.append("-")
            elif c in "，。！？、；：,.!?…—～~\"'“”‘’":
                if toks:
                    toks[-1] += c
            elif c in "-_":
                toks.append(c)
            elif c.isalnum() or ord(c) > 0x2E80:
                toks.append(c)
    return toks


PART_WORDS = ("男齐", "女齐", "齐唱", "合唱", "男声", "女声")   # 写在歌词开头的声部："男齐：主的心意……"


def read_lyrics(call, crop):
    """一行的歌词 → ({第几行歌词(从0起): [字, 字, ...]}（标点并进前一个字）, 歌词开头写的声部)；认不出返回 ({}, "")。
    模型有时不写"词1:"、字之间也不一定有空格：代码块里每个非空行算一行歌词，按字拆开。
    歌词开头的"男齐：""女齐："之类（11-03《盼望不熄》第 46–48 小节）是声部标记，不是要唱的字：拿掉，单独返回"""
    raw = call([user_msg(encode_image(enhance(crop), min_width=1400), LYRIC_PROMPT)], temperature=0.1, think=False)
    out, label = {}, ""
    for line in strip_answer(raw).splitlines():
        text = re.sub(r"^\s*词\s*\d\s*[:：]\s*", "", line.strip())
        text = re.sub(r"^\s*\d\s*[.、]\s*", "", text).replace("（无）", "").strip()
        m = re.match(r"^(%s)\s*[:：]\s*" % "|".join(" ?".join(w) for w in PART_WORDS), text)   # 模型可能写成"男 齐:"
        if m:
            label = label or m.group(1).replace(" ", "")
            text = text[m.end():]
        if not text:
            continue
        toks = lyric_tokens(text)
        if toks and len(out) < 4:
            out[len(out)] = toks
    return out, label


def distribute_lyrics(toks, bars_labs):
    """整行的字 → 按小节、按音分：bars_labs 是每个小节各音的唱名列表。
    每个能唱字的音（不是休止、不是延音线连过来的音、不是圆滑线里第二个以后的音）依次拿一个字；字多了并到最后一个音，字少了空着。
    圆滑线（"2:0.5( 1:0.5)"）下的几个音唱一个字（11-02《感谢诗》"4⌒3 2⌒1 7 5"唱"哈利路亚"，以前一个音一个字，后面的字全错位）"""
    words = [t for t in toks if t not in ("-", "_")]
    out, w = [], 0
    for labs in bars_labs:
        cells = [""] * len(labs)
        in_slur = False
        for i, lab in enumerate(labs):
            if lab.startswith("0:"):
                continue
            if in_slur or (i and "~" in labs[i - 1]):
                cells[i] = "-"
                in_slur = in_slur and ")" not in lab
                continue
            if w < len(words):
                cells[i] = words[w]
                w += 1
            in_slur = "(" in lab and ")" not in lab
        out.append(cells)
    if w < len(words) and out:                               # 多出来的字并到最后一个有字的音
        last = out[-1]
        k = max((i for i, c in enumerate(last) if c and c != "-"), default=len(last) - 1)
        if k >= 0:
            last[k] += "".join(words[w:])
    return out


def lyric_bands(mask, all_lines, note_rows, j, ch, n_notes=0):
    """第 j 行音符下面的歌词行：[dict(top, bottom)]，从上到下。规则和 lyric_lines_per_bar 一样，只有一处不同：
    紧贴下一行音符的那一行，字数有这一行音符的一半以上就还算歌词（排得很紧的谱，第二段歌词就贴着下一行音符；
    和弦标记一个小节只有一两个）"""
    after = [k for k in note_rows if k > j]
    nxt_row = after[0] if after else None
    next_top = all_lines[nxt_row]["top"] if nxt_row is not None else mask.shape[0]
    prev_bottom, out = all_lines[j]["bottom"], []
    for k in range(j + 1, nxt_row if nxt_row is not None else len(all_lines)):
        L = all_lines[k]
        if L["top"] - prev_bottom > 1.6 * ch:
            break
        if next_top - L["bottom"] < 0.7 * ch and len(char_centers(mask, L)) < 0.5 * max(1, n_notes):
            break
        prev_bottom = L["bottom"]
        out.append(L)
    return out


def char_centers(mask, band):
    """一行歌词里每个字的横向中心（从左到右）。按墨迹块找：高的、或者像"一"那样扁但宽度像一个字的块是字的一部分；
    又扁又宽的（下一行音符上方的弧线伸进来）、又小的（逗号、句号）不算；左右挨着、合起来不比一个字宽的块并成一个字（川、儿）；
    最后太窄的（段落编号"1."的 1）也不算"""
    top, bottom = int(band["top"]), int(band["bottom"]) + 1
    h = bottom - top
    lab, n = ndi.label(mask[top:bottom])
    parts = []
    for s in ndi.find_objects(lab):
        hh, ww = s[0].stop - s[0].start, s[1].stop - s[1].start
        if ww <= max(2, 0.1 * h):                          # 竖细线：页面边框、小节线
            continue
        tall = hh >= 0.45 * h and ww <= 1.3 * h
        flat = 0.55 * h <= ww <= 1.2 * h and hh < 0.45 * h and s[0].start > 0 and s[0].stop < h   # 扁的"一"在行中间；贴着上下边的是相邻行伸进来的弧线、点
        if tall or flat:
            parts.append([s[1].start, s[1].stop])
    parts.sort()
    chars = []
    for a, e in parts:
        if chars and max(e, chars[-1][1]) - chars[-1][0] <= 1.15 * h:
            chars[-1][1] = max(chars[-1][1], e)
        else:
            chars.append([a, e])
    return [(a + e) / 2 for a, e in chars if e - a >= 0.45 * h]


def lyrics_by_position(mask, bands, raw_lines, bars_x, bars_labs, ch):
    """按图上的位置把歌词分到音上：字印在哪个音的正下方，就是哪个音的字（10-20：《主是我的诗歌》第 1 小节 1⌒2 合唱"诗"，
    按顺序一个音一个字分，"歌"跑到了 2 上、后面的字全错一位）。
    bands：这一行下面的歌词行；raw_lines：{第几行歌词: [字, ...]}（模型读的文字）；bars_x / bars_labs：每个小节各音的横坐标、唱名。
    每一行歌词：图上找到的字数要和模型读出的字数一样，而且没有两个字落在同一个音下面，才按位置分（_place_by_chars）；
    数不对时再看"正下方有字的音"是不是正好和字一样多（_place_by_ink，11-02）；都不行这一行不返回（照旧按顺序分）。
    返回 {第几行歌词: [[每个小节各音的字]]}；有字的音后面、到休止符之前没有字的音写 "-"（拖腔，接着唱前一个字）"""
    flat = [(b, q, x, lab) for b, (xs, labs) in enumerate(zip(bars_x, bars_labs)) for q, (x, lab) in enumerate(zip(xs, labs))]
    sing = [f for f in flat if not f[3].startswith("0:")]
    if not sing or not bands:
        return {}
    same = len(raw_lines) == len(bands)
    out, nxt = {}, 0
    for li, toks in sorted(raw_lines.items()):
        words = [t for t in toks if t not in ("-", "_")]
        if not words:
            continue
        # 第几行歌词在图上哪一行：段数和图上的行数一样就一一对应；不一样时（11-02《感谢诗》：下一行音符上方的和弦名
        # "Em C D Bm7…"一个小节好几个，也被量成了一行"歌词"），按顺序找字数对得上的那一行
        cand = [li] if same else list(range(nxt, len(bands)))
        cells = None
        for place in (_place_by_chars, _place_by_ink):    # 先按每个字的位置；字印得重叠、粘连，数不对时，看每个音正下方有没有字
            for bi in cand:
                if bi < len(bands):
                    cells = place(mask, bands[bi], words, sing, bars_labs, ch)
                    if cells:
                        nxt = bi + 1
                        break
            if cells:
                break
        if not cells:
            continue
        held = False
        for b, q, x, lab in flat:
            if lab.startswith("0:"):
                held = False
            elif cells[b][q]:
                held = True
            elif held:
                cells[b][q] = "-"
        out[li] = cells
    return out


def _place_by_chars(mask, band, words, sing, bars_labs, ch):
    """图上这一行找到的字数和读出的字数一样、每个字正上方都有一个音（不重复）：字在哪个音下面就给哪个音。否则 None"""
    cx = char_centers(mask, band)
    if len(cx) != len(words):
        return None
    cells = [[""] * len(labs) for labs in bars_labs]
    used = set()
    for w, c in zip(words, cx):
        b, q, x, _ = min(sing, key=lambda f: abs(f[2] - c))
        if (b, q) in used or abs(x - c) > 1.2 * ch:
            return None
        used.add((b, q))
        cells[b][q] = w
    return cells


def _place_by_ink(mask, band, words, sing, bars_labs, ch):
    """字数数不清时（11-02《感谢诗》"以祂慈爱手""我们是祂"几个字叠印成一团）：看每个要唱的音正下方
    （左右各 0.3 个字高）这一行有没有字——大半的列有墨迹就算有字。有字的音正好和读出的字一样多，就依次一个音一个字；否则 None"""
    top, bottom = int(band["top"]), int(band["bottom"]) + 1
    hw = max(2, int(0.3 * ch))
    inked = []
    for f in sing:
        seg = mask[top:bottom, max(0, int(f[2]) - hw):int(f[2]) + hw + 1]
        if seg.size and seg.any(0).mean() >= 0.5:
            inked.append(f)
    if len(inked) != len(words):
        return None
    cells = [[""] * len(labs) for labs in bars_labs]
    for w, (b, q, _, _) in zip(words, inked):
        cells[b][q] = w
    return cells


def slurs_from_lyrics(cells_by_line, labs):
    """一个小节里：有字的音后面跟着拖腔（每一行歌词都是 "-"）的音 → 这几个音是一口气唱一个字，补上圆滑线（同一个音就是延音线）。
    返回 [(起, 止)]（这个小节里第几个音）"""
    if not cells_by_line:
        return []
    n = len(labs)
    pairs, q = [], 0
    while q < n:
        if all(c[q] and c[q] != "-" for c in cells_by_line):
            e = q
            while e + 1 < n and all(c[e + 1] == "-" for c in cells_by_line) and not labs[e + 1].startswith("0:"):
                e += 1
            if e > q:
                pairs.append((q, e))
            q = e + 1
        else:
            q += 1
    return pairs


def lyric_tail(mask, all_lines, note_rows, j, bar, ch, rests=()):
    """反复段最后一个小节：最后一行歌词没盖到的结尾几个音（只在最后一遍唱的"二房"）有几个。
    看每个音正下方 ±0.6 字宽的范围里，各行歌词有没有墨迹"""
    xs = [n["x"] for n in bar["notes"]]
    if len(xs) < 2:
        return 0
    after = [k for k in note_rows if k > j]
    nxt_row = after[0] if after else None
    next_top = all_lines[nxt_row]["top"] if nxt_row is not None else mask.shape[0]
    prev_bottom, lyric_rows = all_lines[j]["bottom"], []
    for k in range(j + 1, nxt_row if nxt_row is not None else len(all_lines)):
        L = all_lines[k]
        if L["top"] - prev_bottom > 1.6 * ch or next_top - L["bottom"] < 0.7 * ch:
            break
        prev_bottom = L["bottom"]
        lyric_rows.append(L)
    if len(lyric_rows) < 2:
        return 0
    last = lyric_rows[-1]
    has = []
    for x in xs:
        seg = mask[int(last["top"]):int(last["bottom"]) + 1, max(0, int(x - 0.6 * ch)):int(x + 0.6 * ch)]
        has.append(bool(seg.size) and seg.mean() > 0.01)
    tail = 0                                           # 休止符下面本来就没有歌词：算作两遍都唱的（换气），到它为止
    while tail < len(xs) - 1 and not has[len(xs) - 1 - tail] and (len(xs) - 1 - tail) not in rests:
        tail += 1
    return tail if any(has) else 0


def lyric_lines_per_bar(mask, all_lines, note_rows, j, bars, ch, width):
    """第 j 行音符下面每个小节有几行歌词。歌词行 = 这一行音符下面、到下一行音符之间的文字行（紧贴下一行音符上方的那一行多半是和弦标记，不算）。
    bars：这一行测量出的小节（每个有 notes，各音有 x），用相邻小节的音的中点分小节；
    某一行文字在某小节的横向范围里有墨迹就算这个小节有这行歌词。"""
    if not bars:
        return []
    spans = []
    for k, b in enumerate(bars):
        xs = [n["x"] for n in b["notes"]]
        if not xs:
            spans.append(None)
            continue
        prev = max((n["x"] for n in bars[k - 1]["notes"]), default=None) if k else None
        nxt = min((n["x"] for n in bars[k + 1]["notes"]), default=None) if k + 1 < len(bars) else None
        lo = (prev + min(xs)) / 2 if prev is not None else max(0, min(xs) - 1.5 * ch)
        hi = (nxt + max(xs)) / 2 if nxt is not None else min(width, max(xs) + 1.5 * ch)
        spans.append((int(lo), int(hi)))
    counts = [0] * len(bars)
    after = [k for k in note_rows if k > j]
    nxt_row = after[0] if after else None
    next_top = all_lines[nxt_row]["top"] if nxt_row is not None else mask.shape[0]
    prev_bottom = all_lines[j]["bottom"]
    for k in range(j + 1, nxt_row if nxt_row is not None else len(all_lines)):
        L = all_lines[k]
        if L["top"] - prev_bottom > 1.6 * ch:            # 隔太远，不是这一行的歌词
            break
        if next_top - L["bottom"] < 0.7 * ch:            # 紧贴下一行音符：和弦标记 / 小节号
            break
        prev_bottom = L["bottom"]
        for b, sp in enumerate(spans):
            if sp is None:
                continue
            seg = mask[int(L["top"]):int(L["bottom"]) + 1, sp[0]:sp[1]]
            if seg.size and seg.mean() > 0.01:
                counts[b] += 1
    return counts


def add_slurs(line, toks, labs, pairs):
    """测量到的弧线 → 相邻的同一个音是延音线：音后加 ~（核对页写法里记号后也加 ~），谱上保留两个音并画弧线；
    不同的音是圆滑线：起点音后加 (、终点音后加 )。返回新的 line 和 toks"""
    parts = line.split(" ")
    note_pos = [q for q, t in enumerate(parts) if ":" in t and t not in ("|:", ":|")]
    tok_pos = [q for q, t in enumerate(toks) if TOK.match(t)]
    ties, slurs = [], []
    for a, e in pairs:
        if not (0 <= a < e < len(labs)):
            continue
        if all(labs[q] == labs[a] for q in range(a, e + 1)):
            ties.append((a, e))
        else:
            slurs.append((a, e))
    for a, e in slurs:
        if a < len(note_pos) and e < len(note_pos):
            if "(" not in parts[note_pos[a]]:
                parts[note_pos[a]] += "("
            if ")" not in parts[note_pos[e]]:
                parts[note_pos[e]] += ")"
        if a < len(tok_pos) and e < len(tok_pos):
            if "(" not in toks[tok_pos[a]]:
                toks[tok_pos[a]] += "("
            if ")" not in toks[tok_pos[e]]:
                toks[tok_pos[e]] += ")"
    for a, e in ties:                                        # 延音线：a..e-1 每个音后加 ~（谱上照样是几个音，画弧线连起来）
        for q in range(a, e):
            if q < len(note_pos) and "~" not in parts[note_pos[q]]:
                parts[note_pos[q]] += "~"
            if q < len(tok_pos) and "~" not in toks[tok_pos[q]]:
                toks[tok_pos[q]] += "~"
    return " ".join(parts), toks


def drop_arc_highs(line, toks, mbar):
    """圆滑线、延音线两头的音：模型说有高音点、图上没量到（mbar 是这个小节的测量，音数要对得上），是把贴着数字的弧线一端看成了点，去掉。
    11-02《感谢诗》："1⌒2" 认成 "1 2'"、"3·⌒2" 认成 "3. 2'"、"1⌒7 1 2" 认成 "1' 7 1 2"。返回新的 line 和 toks"""
    parts = line.split(" ")
    note_pos = [q for q, t in enumerate(parts) if ":" in t and t not in ("|:", ":|")]
    tok_pos = [q for q, t in enumerate(toks) if TOK.match(t)]
    if len(note_pos) != len(mbar["notes"]):
        return line, toks
    for q, p in enumerate(note_pos):
        lab, rest = parts[p].split(":", 1)
        ends = any(s in rest for s in "()~") or (q and "~" in parts[note_pos[q - 1]])
        if "'" in lab and ends and not mbar["notes"][q]["high"]:
            parts[p] = lab.replace("'", "") + ":" + rest
            if q < len(tok_pos):
                m = TOK.match(toks[tok_pos[q]])
                toks[tok_pos[q]] = m.group(1) + m.group(2) + m.group(3).replace("'", "")
    return " ".join(parts), toks


def carry_tie_accidentals(chosen, mbars):
    """跨小节的延音线（量到的弧线连着上一小节最后一个音和这一小节第一个音、数字一样）：后一个音沿用前一个音的升降号。
    11-02《感谢诗》尾声 "#1 - - - | 1 - - -" 是一个音拖两小节（录音里也一直唱的 #1），以前后一小节认成了还原的 1"""
    for k in range(len(chosen) - 1):
        if not (k < len(mbars) and mbars[k].get("tie_next")):
            continue
        a = [t for t in chosen[k]["line"].split() if ":" in t and t not in ("|:", ":|")]
        parts = chosen[k + 1]["line"].split(" ")
        q = next((q for q, t in enumerate(parts) if ":" in t and t not in ("|:", ":|")), None)
        if not a or q is None:
            continue
        la, lb = a[-1].split(":")[0], parts[q].split(":")[0]
        if la[0] in "#b" and lb[0] not in "#b" and la[1:] == lb:
            parts[q] = la[0] + parts[q]
            chosen[k + 1]["line"] = " ".join(parts)
            toks = list(chosen[k + 1].get("toks") or [])
            t = next((t for t in range(len(toks)) if TOK.match(toks[t])), None)
            if t is not None and toks[t][0] not in "#b":
                toks[t] = la[0] + toks[t]
                chosen[k + 1]["toks"] = toks


def mark_repeats(lines, visual, lyric_n, mute, tails=None):
    """连续几个小节都有两行（或更多）歌词 → 这一段唱两遍：第一个小节前加 |: ，最后一个后加 :| 。返回标了的 [(起, 止)]（1 起的小节号）"""
    runs, start = [], None
    for i, n in enumerate(lyric_n + [0]):
        two = i < len(lyric_n) and n >= 2 and not mute[i]
        if two and start is None:
            start = i
        elif not two and start is not None:
            if i - start >= 2:
                runs.append((start, i - 1))
            start = None
    # 多段歌词的赞美诗（10-26 你定的）：几段词从头到尾都在（每段词配整首旋律），是一段一段唱，不是反复。以前也给整首加 |: :|，
    # 《我心快乐》（三段词）进了谱子库就成了唱两遍、32 小节。从头到尾的（头尾各容一个小节没读出两行：弱起、末小节常漏读）不标
    # 主歌几段词 + 共用副歌（11-01 你定的：识谱回归里《愿神怜悯》主歌 8 小节三段词、副歌 8 小节一行词，加了反复就成了
    # "主歌、主歌、副歌"，59%）：从开头就有几行词、后面一行词的副歌一直到尾，也是一段一段唱（每段主歌都接副歌），不标。
    # 图上真的画了反复记号的不受影响（量到的 |: :| 在别处保留）；中间一段两行词的照旧标
    sung = [i for i, m in enumerate(mute) if not m]
    if sung:
        runs = [(a, b) for a, b in runs
                if not (a <= sung[0] + 1 and (b >= sung[-1] - 1 or all(lyric_n[i] < 2 for i in sung if i > b)))]
    for a, b in runs:
        if not lines[a].startswith("|:"):
            lines[a] = "|: " + lines[a]
            visual[a] = "|: " + visual[a]
        tail = (tails or {}).get(b, 0)
        if tail and ":|" not in lines[b]:                       # 二房：:| 放在最后 tail 个音前面
            parts = lines[b].split(" ")
            parts.insert(len(parts) - tail, ":|")
            lines[b] = " ".join(parts)
            vparts = visual[b].split(" ")
            cnt, pos = 0, len(vparts)
            for q in range(len(vparts) - 1, -1, -1):
                if TOK.match(vparts[q]):
                    cnt += 1
                    if cnt == tail:
                        pos = q
                        break
            vparts.insert(pos, ":|")
            visual[b] = " ".join(vparts)
        elif not lines[b].endswith(":|"):
            lines[b] = lines[b] + " :|"
            visual[b] = visual[b] + " :|"
    return [(a + 1, b + 1) for a, b in runs]


def recognize_rows(image_path, call, votes=3, exclude=(), workers=6, log=None, fast=True, part=None, header=None,
                   bar_offset=0, call2=None, ask_part=False):
    """
    fast=True（默认）：先关闭思考模式把所有行快速识别一遍（几秒钟）；
    只有"模型认出的数字个数和测量对不上"或"几次识别不一致"的行，再打开思考模式重新识别。
    fast=False：全部用模型默认的模式。
    """
    im = image_path if isinstance(image_path, Image.Image) else Image.open(image_path).convert("RGB")
    t0 = time.time()
    if log:
        log("@layout")
    info, layout_raw = get_layout(call, im, think=False if fast else None, call2=call2)
    if log and info.get("dropped"):                 # 不再悄悄扔掉模型选的行（10-23）
        log("复核没过、没识别的行：" + "，".join(f"第{n}行（数字 {d} 个、小节线 {b} 条）" for n, d, b in info["dropped"]))
    if header:  # 多页谱子的第 2 页以后：没有标题、调号、拍号，沿用第 1 页的（模型在这些页上会乱猜）
        info.update(title=header["title"], key=header["key"], beats_per_bar=header["beats_per_bar"], tempo=header["tempo"])
    if ask_part and not part and len(vocal_parts(info["rows"])) >= 2:
        raise NeedPart(vocal_parts(info["rows"]))  # 看出是合唱谱（一般在第 1 页）：先问声部，免得全部声部都认一遍
    meter = float(info.get("beats_per_bar") or 4)
    bpb = A.bar_beats(meter)                       # 每小节几拍：9/8 写 9，是 4.5 拍（12-15）
    rows = info["rows"]  # 选了声部时先全部读一遍（逐行看时声部标记认得更准），再按标记筛选
    if not rows:
        raise RuntimeError("没有找到音符行" + (f"（{PART_NAMES.get(part, part)}）" if part else ""))
    crops = [r["crop"] for r in rows]
    shots = example_messages(exclude)
    mask = M.ink_mask(np.asarray(im))
    faint = M.ink_mask(np.asarray(im), 40)  # 找又细又淡的下划线用
    all_lines, ch = info["lines"], info["ch"]
    meas = []  # 每一行的测量结果（小节线、横线、点……）
    for r in rows:
        j = r["index"]
        L = all_lines[j]
        meas.append(M.measure_row(mask, L["top"], L["bottom"], all_lines[j - 1]["bottom"] if j else 0,
                                  all_lines[j + 1]["top"] if j + 1 < len(all_lines) else im.size[1], ch, faint=faint))

    def run(row_ids, think, caller=None, hints=None):
        jobs = [(i, k) for i in row_ids for k in range(votes)]
        out = {}
        with ThreadPoolExecutor(max(1, min(workers, len(jobs)))) as ex:
            futs = {(i, k): ex.submit(read_row, caller or call, crops[i], bpb, rows[i]["bars"], shots,
                                      0.1 if k == 0 else 0.5, think, satb, (hints or {}).get(i, "")) for i, k in jobs}
            for key, f in futs.items():
                try:
                    out[key] = f.result()
                except Exception as e:  # 某一次调用失败，用其余几次
                    out[key] = ([], f"出错：{e}", [])
        return out

    def thin_meas(i):
        """细、淡扫描专用的测量（marks.measure_row_thin）：小节线按列投影找，下划线逐行数，不靠连通块"""
        j = rows[i]["index"]
        L = all_lines[j]
        return M.measure_row_thin(mask, faint, L["top"], L["bottom"], all_lines[j - 1]["bottom"] if j else 0,
                                  all_lines[j + 1]["top"] if j + 1 < len(all_lines) else im.size[1], ch)

    def decide(i, res):
        """返回 (这一行的小节, 是否和测量合并成功, 是否有把握：几次回答的数字完全一致且和测量对得上)"""
        idents = [idents_of(res[(i, k)][2]) for k in range(votes)]
        merged = merge_row(meas[i], idents, bpb)
        # 10-23：细淡扫描上普通测量常漏小节线（1 像素宽、断断续续），小节数和模型说的对不上就合并不了，时值只能用模型的（下划线常看错）。
        # 这时换细线测量再试：它量出的小节数和模型一致、又能和数字合并上，就用它（《Hi-Ne-Ni》33 小节 175 个音的时值全对）。
        # 普通测量和模型一致的行（干净的打印谱）不走这里
        if merged is None and rows[i]["bars"] and len(meas[i]) != rows[i]["bars"]:
            thin = thin_meas(i)
            if thin and len(thin) == rows[i]["bars"]:
                m2 = merge_row(thin, idents, bpb)
                if m2 is not None:
                    if log:
                        log(f"第{rows[i]['index'] + 1}行：普通测量 {len(meas[i])} 小节和模型的 {rows[i]['bars']} 对不上，改用细线测量（{len(thin)} 小节）")
                    meas[i] = thin
                    merged = m2
        voted = vote([res[(i, k)][0] for k in range(votes)], rows[i]["bars"])
        n_meas = sum(len(b["notes"]) for b in meas[i])
        flats = [[x[0] for b in c for x in b] for c in idents if n_meas and sum(len(b) for b in c) == n_meas]
        if merged is not None and sum(b["ok"] for b in merged) >= sum(b["ok"] for b in voted):
            # 10-23 试过"拍数不对也算没把握、再认一遍"：细淡扫描上没提高（错的下划线常常互相抵消，拍数照样对；真不对的重认也看不清），
            # 音高反而被重认的结果带偏了一点（97 → 95），所以不按拍数触发；拍数提示只在因别的原因重认时附上（beat_hint）
            return merged, True, len(flats) == votes and all(f == flats[0] for f in flats)
        return voted, False, False

    def bad_beats(i, bars):
        """拍数不对的小节（10-23：以前几次回答数字一致就算有把握，横线数错了也不再认；这张谱 25 个错有 20 个是时值）。
        整首第一小节（弱起）和最后一小节（可能不满）不算"""
        first, last = keep[0] if keep else i, keep[-1] if keep else i
        return [k for k, b in enumerate(bars) if not b["ok"] and not (k == 0 and i == first) and not (k == len(bars) - 1 and i == last)]

    satb = bool(part) and not VOICE_PART.match(part)   # S.A.T.B. 谱：逐行读时让模型抄最左边的声部标记
    if log and (any(r.get("paren") for r in rows) or any(r.get("nvoices", 1) > 1 for r in rows)):
        log("版面：" + "，".join(f"第{r['index'] + 1}行" + ("（括号里）" if r.get("paren") else "")
                               + (f"=行组第{r['voice']}/{r['nvoices']}行" if r.get("nvoices", 1) > 1 else "") for r in rows
                               if r.get("paren") or r.get("nvoices", 1) > 1))
    if log:
        log("@rows")
    results = run(range(len(rows)), False if fast else None)
    # 歌词：有歌词的行另发一个请求（裁的图要包含下面的歌词行）
    lyric_raw, lyric_label = {}, {}                   # 每行的歌词；歌词开头写的声部（"男齐："）
    note_rows_all = sorted(r["index"] for r in rows)
    page_sung = any(r.get("sung", True) for r in rows)
    with ThreadPoolExecutor(max(1, min(workers, len(rows)))) as ex:
        futs = {}
        for i, r in enumerate(rows):
            j = r["index"]
            # 选行时模型说"下面没有歌词"的单独一行（前奏、间奏），而别的行有歌词：不读歌词。
            # 11-02《感谢诗》：前奏下面是下一行的和弦名，量成了"歌词行"，模型照抄了 LYRIC_PROMPT 里的例句"清晨阳光照耀山和水"
            if r.get("sung") is False and r.get("nvoices", 1) == 1 and page_sung:
                continue
            cnts = lyric_lines_per_bar(mask, all_lines, note_rows_all, j, meas[i], ch, im.size[0])
            if not cnts or max(cnts) == 0:
                continue
            after = [k for k in note_rows_all if k > j]
            nxt_top = all_lines[after[0]]["top"] if after else im.size[1]
            y1 = int(min(im.size[1], nxt_top - 0.2 * ch, all_lines[j]["bottom"] + (1.4 + 1.3 * max(cnts)) * ch))
            # 上边不越过上一行文字：排得紧的谱，上一行音符的第二段歌词就贴在这一行音符上面，裁进来会被当成这一行的第一段（10-20）
            y0 = max(0, all_lines[j]["top"] - 0.6 * ch, all_lines[j - 1]["bottom"] + 1 if j else 0)
            crop = im.crop((0, int(y0), im.size[0], y1))
            futs[i] = ex.submit(read_lyrics, call, crop)
        for i, f in futs.items():
            try:
                lyric_raw[i], lab = f.result()
                if lab:
                    lyric_label[i] = lab
            except Exception as e:  # noqa: BLE001
                lyric_raw[i] = {}
                if log:
                    log(f"第{rows[i]['index'] + 1}行歌词没读成：{e}")
    # 第一段之后记下实际识别了哪几行（文字行编号，从 0 开始），replay.py 用它对齐后面的回答
    raws = [layout_raw, "ROWS: " + json.dumps([r["index"] for r in rows])] +         [results[(i, k)][1] for i in range(len(rows)) for k in range(votes)]
    if satb:
        for i, r in enumerate(rows):  # 每行的声部标记：几次回答投票，都没写就用选行时模型说的
            labels = [row_part(results[(i, k)][1]) for k in range(votes)]
            labels = [l for l in labels if l]
            if labels:
                r["part"] = Counter(labels).most_common(1)[0][0]
        for i, lab in lyric_label.items():            # 左边没标记、歌词开头写着"男齐："的行（11-03）
            if not part_set(rows[i].get("part")):
                rows[i]["part"] = lab
        if log:
            log("声部标记：" + "，".join(f"第{r['index'] + 1}行={r['part'] or '无'}" for r in rows))
    # 标着 S.A.T.B. 的合唱谱：一组一组排，这个声部不唱的组补休止、钢琴的照谱留着，都标成不唱（satb_plan，11-03）
    plan = satb_plan(rows, part, lyric_raw, ch) if satb and any(part_set(r.get("part")) - {"piano"} for r in rows) else None
    if plan is not None:
        keep = [i for i, m in plan if m != "rest"]
        if log:
            name = {"sing": "唱", "rest": "休止", "mute": "钢琴"}
            log("一组一组排：" + "，".join(f"第{rows[i]['index'] + 1}行={name[m]}" for i, m in plan)
                + ("；补了标记：" + "、".join(f"第{r['index'] + 1}行={r['part']}" for r in rows if r.get("part_guess")) if any(r.get("part_guess") for r in rows) else ""))
    else:
        kept = {id(r) for r in select_rows(rows, part)}
        keep = [i for i, r in enumerate(rows) if id(r) in kept]
        if len(keep) < len(rows) and log:
            log("留下的行：" + "、".join(f"第{rows[i]['index'] + 1}行" for i in keep))
        if not keep:
            raise RuntimeError(f"没有找到{PART_NAMES.get(part, part)}的音符行" if part else "没有找到要唱的音符行")
    decisions = {i: decide(i, results) for i in keep}
    piano = {i for i, m in (plan or []) if m == "mute"}     # 合唱谱里钢琴的行不唱：没把握也不再认
    redo = [i for i, d in decisions.items() if not d[2] and i not in piano] if fast else []
    if log and redo:
        bb = [i + 1 for i in redo if bad_beats(i, decisions[i][0])]
        if bb:
            log(f"拍数不对、要再认的行：{bb}")
    def better(i, d2):
        """用新结果吗：它能和测量对上、而且拍数对的小节不比原来少；或者原来也对不上，而它至少认出了东西、拍数对的小节不比原来少"""
        ok1, ok2 = sum(b["ok"] for b in decisions[i][0]), sum(b["ok"] for b in d2[0]) if d2[0] else -1
        return (d2[1] and (not decisions[i][1] or ok2 >= ok1)) or (not decisions[i][1] and d2[0] and ok2 >= ok1)
    hints_of = lambda ids: {i: beat_hint(decisions[i][0], bpb) for i in ids}

    if redo and call2 is not None:
        # 没把握的行先请第二个模型（快速模式）认一遍：两个模型互相印证，比让主模型"思考"快得多
        if log:
            log("@review")
            log(f"{len(redo)} 行没把握，请第二个模型复核：{[i + 1 for i in redo]}")
        again = run(redo, False, caller=call2, hints=hints_of(redo))
        still = []
        for i in redo:
            raws += [f"（第{i + 1}行，第二个模型）\n" + again[(i, k)][1] for k in range(votes)]
            d2 = decide(i, again)
            if better(i, d2):
                decisions[i] = d2
            if not (d2[1] and d2[2]):  # 第二个模型也没把握，再用思考模式
                still.append(i)
        redo = still
    if redo:
        if log:
            log("@think")
            log(f"{len(redo)} 行没把握，打开思考模式重新识别：{[i + 1 for i in redo]}")
        again = run(redo, True, hints=hints_of(redo))  # 注：run 里的 ask_part 跟着 part 走
        for i in redo:
            raws += [f"（第{i + 1}行，思考模式）\n" + again[(i, k)][1] for k in range(votes)]
            d2 = decide(i, again)
            if better(i, d2):
                decisions[i] = d2
    lines, problems, visual = [], [], []
    lyric_n, mute_flags, vis_idx, tails = [], [], [], {}   # 每个小节：歌词行数、是否不唱、在 visual 里的位置、二房几个音
    note_rows = sorted(r["index"] for r in rows)       # 所有音符行（包括没选的声部行），它们不是歌词

    def n_bars_of(i):
        """这一组有几个小节（这个声部不唱、补休止时用）：测量、选行时模型说的、几次识别投出来的，取出现最多的"""
        ns = [n for n in (len(meas[i]), rows[i]["bars"], len(vote([results[(i, k)][0] for k in range(votes)], rows[i]["bars"]))) if n]
        return Counter(ns).most_common(1)[0][0] if ns else 1

    rest_line, rest_vis = rest_bar(bpb)
    for i, mode in (plan if plan is not None else [(i, "sing") for i in keep]):
        r = rows[i]
        if mode == "rest":                             # 合唱谱这一组没有这个声部：同样多小节的休止，标成不唱
            nb = n_bars_of(i)
            for _ in range(nb):
                lines.append(f"( {rest_line} )")
                visual.append(f"( {rest_vis} )")
                lyric_n.append(0)
                mute_flags.append(True)
                vis_idx.append(len(visual) - 1)
            visual.append("")
            if log:
                log(f"第{i + 1}行那一组没有这个声部：补 {nb} 小节休止")
            continue
        chosen, merged_ok, _ = decisions[i]
        counts = lyric_lines_per_bar(mask, all_lines, note_rows, r["index"], meas[i], ch, im.size[0])
        if len(counts) != len(chosen):                 # 测量的小节数和最后采用的不一样：整行按最多的那个数
            counts = [max(counts) if counts else 0] * len(chosen)
        row_first = len(lyric_n)                       # 这一行第一个小节的序号（lines 里夹着歌词行，不能用 len(lines)）
        if merged_ok and len(meas[i]) == len(chosen):  # 测量成功时：弧线 → 圆滑线；每个小节结尾"第二行歌词没盖到"的音数（二房）
            for k, mb in enumerate(meas[i]):
                # 反复记号要图上量得到才算（10-23）：模型爱自己加 |: :|（《Hi-Ne-Ni》原谱一个也没有，它加了 6 个，一展开音数翻倍）；
                # 测量和数字对得上时，小节线旁没量到那两个点的就去掉
                for mark, flag in (("|:", "start"), (":|", "end")):
                    if mark in chosen[k]["line"].split() and not mb.get(flag):
                        chosen[k]["line"] = " ".join(t for t in chosen[k]["line"].split() if t != mark)
                        chosen[k]["toks"] = [t for t in (chosen[k].get("toks") or []) if t != mark]
                        if log:
                            log(f"第{i + 1}行第{k + 1}小节：模型写了 {mark}，图上没量到反复记号的点，去掉")
                labs = [t for t in chosen[k]["line"].split() if ":" in t and t not in ("|:", ":|")]
                if mb.get("arcs") and len(mb["notes"]) == len(labs):
                    names = [t.split(":")[0] for t in labs]
                    chosen[k]["line"], chosen[k]["toks"] = add_slurs(chosen[k]["line"], list(chosen[k].get("toks") or []), names, mb["arcs"])
                if counts[k] >= 2 and len(mb["notes"]) == len(labs):
                    rests = {q for q, t in enumerate(labs) if t.startswith("0:")}
                    t = lyric_tail(mask, all_lines, note_rows, r["index"], mb, ch, rests)
                    if t:
                        tails[row_first + k] = t
        # 提示里用小节号（和核对页上的编号一致），不用程序内部的"第几行"
        first = bar_offset + len(lyric_n) + 1
        span = f"第{first}–{first + len(chosen) - 1}小节" if len(chosen) > 1 else f"第{first}小节"
        if not merged_ok and mode != "mute":           # 钢琴的行不唱，认得不准也不提
            problems.append(f"{span}：图像测量和模型对不上，用的是模型的结果，请重点核对")
        if r["bars"] and len(chosen) != r["bars"] and not merged_ok and mode != "mute":  # 测量成功时小节线以测量为准
            problems.append(f"{span}：这一行谱上看是 {r['bars']} 个小节，识别出 {len(chosen)} 个")
        row_labs = [[t for t in b["line"].split() if ":" in t and t not in ("|:", ":|")] for b in chosen]
        # 图上量到的括号（前奏、间奏、尾奏）：整个在括号里的小节不唱，也不配歌词（配歌词时当成休止）。
        # 11-02《感谢诗》第 21–25 小节只有前三小节在括号里，以前歌词按顺序从第 21 小节配起，"不唱"也被挪到了后三小节
        pmute = M.paren_bars(meas[i]) if len(meas[i]) == len(chosen) else [False] * len(chosen)
        if mode == "mute":                             # 合唱谱里钢琴的一组（satb_plan）：整行不唱
            pmute = [True] * len(chosen)
        if log and any(pmute):
            log(f"第{i + 1}行：图上量到括号，第{'、'.join(str(bar_offset + len(lyric_n) + k + 1) for k, p in enumerate(pmute) if p)}小节不唱")
        lyr_labs = [["0:1"] * len(lb) if p else lb for lb, p in zip(row_labs, pmute)]
        row_lyrics = {li: distribute_lyrics(toks_l, lyr_labs) for li, toks_l in lyric_raw.get(i, {}).items()} if mode != "mute" else {}
        # 图上测量的音和识别的音一一对得上时：歌词按图上的位置分（字在哪个音正下方）；这一行每段歌词都按位置分成了，
        # 再按"有字的音后面没有字的音"补圆滑线（识谱常漏掉小弧线）。对不上的照旧按顺序分
        # 图上这一行下面的字数还不到模型读出字数的三成：模型编的（没有歌词的练习谱，下面画的是打拍子的箭头，
        # 模型照抄了提示里的例句、或者把音符当成了歌词），这一行不要歌词
        if row_lyrics:
            bands0 = lyric_bands(mask, all_lines, note_rows, r["index"], ch, sum(len(lb) for lb in row_labs))
            n_img = sum(len(char_centers(mask, b)) for b in bands0)
            n_txt = max(len([t for t in toks_l if t not in ("-", "_")]) for toks_l in lyric_raw[i].values())
            if n_img < 0.3 * n_txt:
                if log:
                    log(f"第{i + 1}行歌词：图上只有 {n_img} 个字、模型读出 {n_txt} 个，当作没有歌词")
                row_lyrics = {}
        # 按位置分只要测量的音和采用的音一个小节一个小节数得上（11-02 起不再要求"和模型合并成功"：《感谢诗》副歌第二声部
        # 合并不上，歌词只能按顺序一个音一个字，圆滑线下的字全错位）
        pos = {}
        if row_lyrics and len(meas[i]) == len(chosen) and \
                all(len(mb["notes"]) == len(lb) for mb, lb in zip(meas[i], row_labs)):
            bands = lyric_bands(mask, all_lines, note_rows, r["index"], ch, sum(len(lb) for lb in row_labs))
            pos = lyrics_by_position(mask, bands, lyric_raw[i], [[n["x"] for n in mb["notes"]] for mb in meas[i]], lyr_labs, ch)
            row_lyrics.update(pos)
            if pos and len(pos) == len(row_lyrics):
                for k, b in enumerate(chosen):
                    pairs = slurs_from_lyrics([pos[li][k] for li in sorted(pos)], row_labs[k])
                    if pairs:
                        b["line"], b["toks"] = add_slurs(b["line"], list(b.get("toks") or []),
                                                         [t.split(":")[0] for t in row_labs[k]], pairs)
            if log:
                log(f"第{i + 1}行歌词：{len(pos)}/{len(row_lyrics)} 段按图上位置分")
        for li in [li for li in row_lyrics if li not in pos and copies_example(lyric_raw[i][li])]:
            del row_lyrics[li]                         # 照抄了提示里的例句、图上又对不上位置：是编的
            if log:
                log(f"第{i + 1}行歌词第{li + 1}段和提示里的例句一样、图上对不上位置，不要")
        sung_k = [k for k in range(len(chosen)) if any(k < len(c) and any(x and x != "-" for x in c[k]) for c in row_lyrics.values())]
        first_sung = sung_k[0] if sung_k else len(chosen)
        if len(meas[i]) == len(chosen):                # 弧线两头的假高音点、跨小节延音线的升降号（11-02）
            carry_tie_accidentals(chosen, meas[i])
            for k, b in enumerate(chosen):
                b["line"], b["toks"] = drop_arc_highs(b["line"], list(b.get("toks") or []), meas[i][k])
        for b in chosen:
            no = bar_offset + len(lyric_n) + 1
            k_bar = len(lyric_n) - row_first
            if not b["ok"] and mode != "mute":
                problems.append(f"第{no}小节拍数不对：{b['line']}")
            if b["bad"] and mode != "mute":
                problems.append(f"第{no}小节有认不出的记号：{' '.join(b['bad'])}")
            # 这一小节有几段歌词：图上量到的行数和真写出来的段数取小的（10-23）。以前只看图上量到的，细淡扫描把和弦名、下一行的字也量成"第二段"，
            # mark_repeats 就给《Hi-Ne-Ni》加了 3 对反复记号（模型没写，是我们自己加的）；只看写出来的也不行，合唱谱会把别的声部的词读成第二段
            written = sum(1 for li in row_lyrics if k_bar < len(row_lyrics[li]) and any(c and c != "-" for c in row_lyrics[li][k_bar]))
            # 括号里的前奏 / 间奏 / 尾奏：留着但标成"不唱"。图上量到括号的按量到的（pmute）；没量到、模型说这一行在括号里的，
            # 括号是按整行认的，) 写在一行中间时，同一行后面要唱的小节也被标成不唱——底下写着歌词的小节一定是唱的，不标
            # （10-28：反复版第 18 小节"让我回到那起"）；有歌词的小节后面的也不标（11-02《感谢诗》尾声最后一小节是延音，没有字）
            mute = pmute[k_bar] or (bool(r.get("paren")) and not written and k_bar < first_sung)
            if mute:
                lines.append(f"( {b['line']} )")
                visual.append("( " + " ".join(b.get("toks") or []) + " )")
            else:
                lines.append(b["line"])
                visual.append(" ".join(b.get("toks") or []))
            lyric_n.append(min(counts[k_bar] if k_bar < len(counts) else 0, written))
            mute_flags.append(mute)
            vis_idx.append(len(visual) - 1)
            for li in sorted(row_lyrics):                      # 歌词：谱子里 "# 词1: …"，核对页里 "// 词1: …"
                cells = row_lyrics[li][k_bar] if k_bar < len(row_lyrics[li]) else []
                if any(c and c != "-" for c in cells):
                    lines.append(f"# 词{li + 1}: " + " ".join(c or "_" for c in cells))
                    visual.append(f"// 词{li + 1}: " + " ".join(c or "_" for c in cells))
        visual.append("")  # 谱面上的一行之后空一行，方便对照截图
        if log:
            log(f"第{i + 1}行：{len(chosen)} 个小节")
    # 两行歌词的段落 = 唱两遍：自动标反复（不对可以在"改正谱子错误"里改）
    bar_idx = [q for q, l in enumerate(lines) if not l.startswith("# 词")]
    bar_lines_only = [lines[q] for q in bar_idx]
    runs = mark_repeats(bar_lines_only, visual_bars := [visual[k] for k in vis_idx], lyric_n, mute_flags, tails)
    for q, l in zip(bar_idx, bar_lines_only):
        lines[q] = l
    for k, v in zip(vis_idx, visual_bars):
        visual[k] = v
    for a, b in runs:
        problems.append(f"第{bar_offset + a}–{bar_offset + b}小节下面有两行歌词，按唱两遍处理（已标反复记号）")
        if log:
            log(f"第{bar_offset + a}–{bar_offset + b}小节有两行歌词：标成反复（唱两遍）")
    # 第一小节和最后一小节可能是弱起/不完整，不算问题
    if not bar_offset:  # 整首歌的第一小节可能是弱起，不算问题（最后一小节在 recognize_document 里处理）
        problems = [p for p in problems if not p.startswith("第1小节拍数不对")]
    key = str(info.get("key") or "C").replace("♭", "b").replace("♯", "#")
    if len(key) == 2 and key[0] in "#b":  # "bB" → "Bb"
        key = key[1].upper() + key[0]
    header = dict(title=str(info.get("title") or "未命名"), key=key, beats_per_bar=meter, tempo=info.get("tempo") or 0)
    head = [f"title: {header['title']}", f"key: {key}", f"beats_per_bar: {meter:g}", f"tempo: {header['tempo']}", ""]
    score = "\n".join(head + lines) + "\n"
    return dict(score=score, problems=problems, seconds=time.time() - t0, raw="\n\n-----\n\n".join(raws),
                rows=len(rows), rethink=len(redo), usage=dict(getattr(call, "usage", None) or {}),
                visual="\n".join(visual).strip() + "\n", header=header)


def visual_to_score(title, key, bpb, tempo, visual):
    """
    核对页上"看到的样子"的写法 → 谱子文件。
    visual：每行一个小节，记号如 5_/2（下面一个点、两条横线的 5）、1'.（上面一个点、带附点的 1）、-（横杠）、|: :|（反复）。
    返回 (谱子文本, 问题列表, 每小节 [(小节号, 拍数, 是否对)])
    """
    meter, bpb = bpb, A.bar_beats(bpb)
    lines, problems, beats = [], [], []
    rows_all = [l.strip() for l in (visual or "").splitlines() if l.strip()]
    bars = [l for l in rows_all if not l.startswith("//")]  # // 开头是说明
    lyric_of = {}                                            # 小节序号 → ["# 词1: …", ...]
    bi = 0
    for l in rows_all:
        if l.startswith("//"):
            m = re.match(r"//\s*词\s*(\d)\s*[:：]\s*(.*)", l)
            if m and bi:
                lyric_of.setdefault(bi, []).append(f"# 词{m.group(1)}: {m.group(2).strip()}")
        else:
            bi += 1
    for i, raw in enumerate(bars, 1):
        mute = raw.strip().startswith("(") and raw.strip().endswith(")")      # ( … )：不唱的小节
        if mute:
            raw = raw.strip()[1:-1]
        tail_raw = ""
        if " :| " in raw.strip() + " " and not raw.strip().endswith(":|"):      # 小节中间的 :| ：后面的音只在最后一遍唱
            raw, tail_raw = raw.split(" :| ", 1)
            raw = raw + " :|"
        got = normalize_row(raw)
        if not got:
            problems.append(f"第{i}小节没有认出任何音：{raw.strip()}")
            continue
        if len(got) > 1:
            problems.append(f"第{i}小节里有竖线 |，一行只写一个小节")
        toks = [t for g in got for t in g]
        notes, st, en, bad = bar_to_notes(toks)
        end2 = 0
        if tail_raw:
            tail_notes, _, _, bad2 = bar_to_notes([t for g in normalize_row(tail_raw) for t in g])
            notes, bad, end2 = notes + tail_notes, bad + bad2, len(tail_notes)
        if bad:
            problems.append(f"第{i}小节有看不懂的写法：{' '.join(bad)}")
        tot = sum(n[1] for n in notes)
        ok = bar_ok(notes, bpb)
        beats.append((i, tot, ok))
        if not ok and i not in (1, len(bars)):  # 第一小节、最后一小节可能是弱起/不完整
            problems.append(f"第{i}小节一共 {tot:g} 拍，应该是 {bpb:g} 拍")
        if notes:
            line = bar_line(notes, st, en and not end2)
            if end2:
                parts = line.split(" ")
                parts.insert(len(parts) - end2, ":|")
                line = " ".join(parts)
            lines.append(f"( {line} )" if mute else line)
            lines += lyric_of.get(i, [])
    safe = lambda v: re.sub(r"[\r\n#]", " ", str(v)).strip()
    head = [f"title: {safe(title) or '未命名'}", f"key: {safe(key) or 'C'}", f"beats_per_bar: {meter:g}",
            f"tempo: {safe(tempo) or 0}", ""]
    score = "\n".join(head + lines) + "\n"
    if lines:
        more, _ = check_score(score)
        problems += [m for m in more if m.startswith("格式错误")]
    else:
        problems.append("没有任何小节")
    return score, problems, beats


def recognize_simple(image_path, call, retries=1):
    messages = [user_msg(encode_image(image_path), PROMPT)]
    t0 = time.time()
    raw, score, problems = "", "", ["没有结果"]
    for attempt in range(retries + 1):
        raw = call(messages)
        score = extract_score(raw)
        problems, _ = check_score(score)
        if not problems or attempt == retries:
            break
        # 把发现的问题告诉模型，让它对照图片再改一次
        messages += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": "检查发现以下问题，请对照图片重新核对这些小节，然后输出完整的修正版（同样只输出一个代码块）：\n"
                      + "\n".join(problems[:20])}]
    return dict(score=score, problems=problems, seconds=time.time() - t0, raw=raw)


def load_pages(path, dpi=200, max_side=4000):
    """图片 → [图片]；PDF → 每页一张图。整页只是一张图片的 PDF（截图、扫描件做成的），直接取出原图（最清楚）"""
    if not str(path).lower().endswith(".pdf"):
        return [Image.open(path).convert("RGB")]
    try:
        import pymupdf as fitz  # PyMuPDF 新版的名字
    except ImportError:
        import fitz
    doc = fitz.open(path)
    pages = []
    for p in doc:
        imgs = p.get_images(full=True)
        im = None
        if len(imgs) == 1 and not p.get_text().strip():
            try:
                x = doc.extract_image(imgs[0][0])
                im = Image.open(io.BytesIO(x["image"])).convert("RGB")
            except Exception:
                im = None
        if im is None:
            pix = p.get_pixmap(dpi=dpi)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        if max(im.size) > max_side:
            k = max_side / max(im.size)
            im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
        pages.append(im)
    return pages


def recognize_document(path, call, part=None, log=None, **kw):
    """多页（PDF）逐页识别再接起来；曲名、调号、拍号、速度取第一页的"""
    pages = load_pages(path)
    t0 = time.time()
    out = dict(score="", problems=[], raw=[], visual=[], lines=[], rows=0, rethink=0, header=None)
    for n, im in enumerate(pages, 1):
        if log:
            log(f"@page {n}/{len(pages)}")
        try:
            res = recognize_rows(im, call, log=log, part=part, header=out["header"],   # 前几页有几小节：歌词行不算（11-03 以前算了，第 2 页起提示里的小节号偏大）
                                 bar_offset=sum(1 for l in out["lines"] if not l.startswith("# 词")), **kw)
        except NeedPart:
            raise
        except RuntimeError as e:  # 这一页没有（所选声部的）音符行，跳过
            out["problems"].append(f"第{n}页：{e}") if len(pages) > 1 else None
            if len(pages) == 1:
                raise
            continue
        if out["header"] is None:
            out["header"] = res["header"]
        if len(pages) > 1:
            out["visual"].append(f"// 第{n}页")
            out["problems"] += [f"第{n}页：{p}" for p in res["problems"]]
        else:
            out["problems"] += res["problems"]
        out["visual"].append(res["visual"].strip())
        out["lines"] += [l for l in res["score"].split("\n\n", 1)[1].splitlines() if l.strip()]
        out["raw"].append(f"===== 第{n}页 =====\n\n" + res["raw"])
        out["rows"] += res["rows"]
        out["rethink"] += res.get("rethink") or 0
    if out["header"] is None:
        raise RuntimeError("没有找到音符行" + (f"（{PART_NAMES.get(part, part)}）" if part else ""))
    if part and not has_sung_notes(out["lines"]):   # 合唱谱一组一组排以后全是休止、钢琴：谱上没有这个声部（11-03）
        raise RuntimeError(f"没有找到{PART_NAMES.get(part, part)}的音符行")
    last = sum(1 for l in out["lines"] if not l.startswith("# 词"))  # 最后一小节可能不完整（和弱起凑成一整小节），不算问题（歌词行不算小节）
    out["problems"] = [p for p in out["problems"] if not re.search(rf"第{last}小节拍数不对", p)]
    h = out["header"]
    head = [f"title: {h['title']}", f"key: {h['key']}", f"beats_per_bar: {h['beats_per_bar']:g}", f"tempo: {h['tempo']}", ""]
    return dict(score="\n".join(head + out["lines"]) + "\n", problems=out["problems"], seconds=time.time() - t0,
                raw="\n\n-----\n\n".join(out["raw"]), rows=out["rows"], rethink=out["rethink"],
                usage=dict(getattr(call, "usage", None) or {}), visual="\n\n".join(out["visual"]) + "\n",
                header=h, pages=len(pages))


def page_lines(im):
    """网站编辑器"从原谱插入一行"用（10-23）：一页上的每一行文字 [dict(top, bottom, music)]（像素），music = 量得到小节线（八成是音符行）"""
    lines, ch = find_lines(im)
    mask = M.ink_mask(np.asarray(im))
    out = []
    for j, L in enumerate(lines):
        st = {}
        M.measure_row(mask, L["top"], L["bottom"], lines[j - 1]["bottom"] if j else 0,
                      lines[j + 1]["top"] if j + 1 < len(lines) else im.size[1], ch, stats=st)
        out.append(dict(top=int(L["top"]), bottom=int(L["bottom"]), music=st.get("inner_barlines", 0) >= 1, digits=st.get("digits", 0)))
    return out, ch


def recognize_region(im, base_url, model, api_key, header, second=None, votes=3, timeout=300, max_tokens=4096,
                     think_max_tokens=None, workers=6, log=None, fast=True):
    """网站编辑器"从原谱插入一行"（10-23）：只认原谱上裁出来的一块（一两行谱和下面的歌词），曲名、调号、拍号、速度沿用整首的 header
    （dict(title, key, beats_per_bar, tempo)）。返回谱子文本（和 recognize 的 score 一样的格式）。
    fast=False：全程用模型的思考模式（慢几倍，快速模式认出的拍数不对时网站再用它认一遍）"""
    call = Caller(base_url, model, api_key, timeout=timeout, max_tokens=max_tokens, think_max_tokens=think_max_tokens)
    call2 = Caller(second[0], second[1], second[2], timeout=timeout, max_tokens=max_tokens,
                   think_max_tokens=think_max_tokens) if second else None
    res = recognize_rows(im, call, votes=votes, log=log, header=header, workers=workers, fast=fast, call2=call2)
    h = header
    head = [f"title: {h['title']}", f"key: {h['key']}", f"beats_per_bar: {h['beats_per_bar']:g}", f"tempo: {h['tempo']}", ""]
    lines = [l for l in res["score"].split("\n\n", 1)[1].splitlines() if l.strip()]
    return "\n".join(head + lines) + "\n"


def recognize(image_path, base_url, model, api_key, method="rows", votes=3, exclude=(), retries=1,
              timeout=180, extra=None, max_tokens=4096, log=None, workers=6, fast=True, think_max_tokens=None,
              part=None, second=None, ask_part=False):
    """识别一张简谱截图或 PDF。返回 dict(score=谱子文本, problems=问题列表, seconds=耗时, raw=模型原始回答)
    second：第二个模型 (base_url, model, api_key)，用来认标题/调号、复核主模型没把握的行；不给就只用一个模型
    ask_part：没选声部、第 1 页却是合唱谱时抛出 NeedPart（网站用它先问声部）"""
    call = Caller(base_url, model, api_key, timeout=timeout, extra=extra, max_tokens=max_tokens,
                  think_max_tokens=think_max_tokens)
    call2 = Caller(second[0], second[1], second[2], timeout=timeout, max_tokens=max_tokens,
                   think_max_tokens=think_max_tokens) if second else None
    if method == "simple":
        return recognize_simple(image_path, call, retries=retries)
    res = recognize_document(image_path, call, part=part, votes=votes, exclude=exclude, log=log, workers=workers,
                             fast=fast, call2=call2, ask_part=ask_part)
    if call2 is not None:
        res["usage2"] = dict(call2.usage)
    return res


def main():
    ap = argparse.ArgumentParser(description="看图识谱：简谱截图 → .score.txt")
    ap.add_argument("image")
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--key-file", help="存放密钥的文件（也可以用环境变量 OCR_API_KEY）")
    ap.add_argument("--method", choices=("rows", "simple"), default="rows", help="识别方法，默认 rows（分行）")
    ap.add_argument("--votes", type=int, default=3, help="每行识别几次再投票（默认 3）")
    ap.add_argument("--max-tokens", type=int, default=4096, help="每次回答最多多少 token（智谱 glm-4v-flash 只能 1024）")
    ap.add_argument("-o", "--out", help="输出文件")
    args = ap.parse_args()
    key = os.environ.get("OCR_API_KEY") or (open(args.key_file).read().strip() if args.key_file else "")
    if not key:
        sys.exit("需要密钥：--key-file 或环境变量 OCR_API_KEY")
    res = recognize(args.image, args.base_url, args.model, key, method=args.method, votes=args.votes,
                    max_tokens=args.max_tokens, log=lambda s: print(s, file=sys.stderr))
    print(res["score"])
    print(f"# 用时 {res['seconds']:.0f} 秒；问题：{res['problems'] or '无'}", file=sys.stderr)
    if args.out:
        open(args.out, "w", encoding="utf-8").write(res["score"])


if __name__ == "__main__":
    main()
