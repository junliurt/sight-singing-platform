# -*- coding: utf-8 -*-
"""
英文（拉丁字母）歌词 → 每个音唱的音素（10-23）。歌词照原谱唱：中文唱中文，英文唱英文，混着的混着唱（比如《Hi-Ne-Ni》）。

谱子里一个音一个格子：英文一个音节一格，一个词分成几个音节的，前面几格末尾带 "-"（Hal- le- lu- jah，识谱时就这样写）。
发音：
  1) 整个词在英文发音词典里（DiffSinger 声音包带的 dsdict-en.yaml，CMU 词典那一套），而且元音个数正好等于格子数：
     按元音把词典的音素分给各个格子（hallelujah → hh ae | l ah | l uw | y ah）；
  2) 词典里没有、或者对不上（Hi- Ne 这种外来词、音译词）：每个音节按拼读规则读，元音按拉丁语读法
     （a 啊、e 欸、i 衣、o 哦、u 乌：Hi Ne Ni → hh iy | n eh | n iy，希伯来语 hineni 的读法）；
  单独一个词（一个格子）在词典里就照词典（Hi 读 high）。
音素用 ARPAbet 小写、不带重音（hh、ay），最后换成声音包的名字（en/hh；Keiro、Liam 的 hh 不带前缀），SoulX 写成 en_HH-AY1。
固定读法 FIXED：Hi-Ne-Ni 读 Hey Ne Nee（10-23 负责人说的）。
"""
import glob
import os
import re

VOWELS = {"aa", "ae", "ah", "ao", "aw", "ax", "axr", "ay", "eh", "er", "ey", "ih", "ix", "iy", "ow", "oy", "uh", "uw", "ux"}
# 声音包（或 SoulX）没有的音素换成相近的；还没有就去掉
SIMILAR = {"ax": ["ah"], "ah": ["ax"], "ix": ["ih", "iy"], "ux": ["uw"], "axr": ["er"], "er": ["axr"], "dx": ["t", "d"],
           "dr": ["d", "r"], "tr": ["t", "r"], "_r": ["r"], "hh": ["h"]}
LATIN = re.compile(r"[A-Za-z]")
PUNCT = "，。！？、；：,.!?…\"“”‘()（）"

_cache = {}


def find_dict(voice_dir=None):
    """dsdict-en.yaml 的路径：声音包里的；没有给声音包就找服务器上一个带整本英文词典（CMU）的"""
    if voice_dir:
        hits = sorted(glob.glob(os.path.join(voice_dir, "**", "dsdict-en.yaml"), recursive=True))
        return hits[0] if hits else None
    for r in sorted(glob.glob("/data/svs/voices/*/")) + sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "voices", "*/"))):
        for h in sorted(glob.glob(os.path.join(r, "**", "dsdict-en.yaml"), recursive=True)):
            if "hallelujah" in load_dict(h):
                return h
    return None


def load_dict(path):
    """dsdict-en.yaml → {词: [音素]}（去掉 en/ 前缀）。两种写法都认：多行的（- grapheme: hi / phonemes: / - en/hh）
    和一行的（- {grapheme: hi, phonemes: [en/hh, en/ay]}）。几十万行，读一次存着；这个声音包有的英文音素存在 _phones"""
    if not path:
        return {}
    if path in _cache:
        return _cache[path]
    d, phones, plain, word, phs = {}, set(), set(), None, None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            m = re.match(r"-\s*\{\s*grapheme:\s*\"?([^\",}]+?)\"?\s*,\s*phonemes:\s*\[([^\]]*)\]", s)
            if m:
                ps = [x.strip() for x in m.group(2).split(",") if x.strip()]
                phones.update(x.split("/")[-1] for x in ps if x.startswith("en/"))
                if len(ps) == 1 and ps[0] == m.group(1).strip() and re.fullmatch(r"[a-z]{1,3}", ps[0]):
                    plain.add(ps[0])                         # Keiro、Liam：hh 不带 en/ 前缀（几种语言共用）
                d.setdefault(m.group(1).strip(), [x.split("/")[-1] for x in ps])
                continue
            if s.startswith("- symbol:"):
                sym = s.split(":", 1)[1].strip().strip("\"'")
                if sym.startswith("en/"):
                    phones.add(sym[3:])
                word, phs = None, None
            elif s.startswith("- grapheme:"):
                if word and phs:
                    d.setdefault(word, phs)
                word, phs = s.split(":", 1)[1].strip().strip("\"'"), []
            elif word is not None and phs is not None and s.startswith("- "):
                x = s[2:].strip()
                if x.startswith("en/"):
                    phones.add(x[3:])
                phs.append(x.split("/")[-1])
            elif s.startswith("phonemes:") and "[" in s and word is not None:
                phs = [x.strip().split("/")[-1] for x in s.split("[", 1)[1].rstrip("]}").split(",") if x.strip()]
    if word and phs:
        d.setdefault(word, phs)
    _cache[path] = d
    _phones[path] = {**{x: x for x in plain}, **{x: "en/" + x for x in phones}}    # 音素 → 写进 .ds 的名字
    return d


_phones = {}


def tables(voice_dir=None):
    """(英文发音词典, 这个声音包有的英文音素)。声音包自己的词典是整本的就用它的，不是（Keiro、Liam 的只列了音素）就用整本的那份。
    voice_dir=None：只要词典（SoulX，音素另外对）"""
    own = find_dict(voice_dir) if voice_dir else None
    words = load_dict(own) if own else {}
    phones = _phones.get(own, {}) if own else {}
    if "hallelujah" not in words:
        words = load_dict(find_dict())
    return words, phones


def fit(phs, phones):
    """音素换成声音包有的、写进 .ds 的名字（phones：{音素: 名字}，en/hh 或 hh）：没有的换相近的（SIMILAR），再没有就去掉；
    phones 空（不知道有哪些）就都加 en/"""
    if not phones:
        return ["en/" + p for p in phs]
    out = []
    for p in phs:
        if p in phones:
            out.append(phones[p])
        elif p in ("dr", "tr"):
            out += [phones[x] for x in SIMILAR[p] if x in phones]
        else:
            out += next(([phones[x]] for x in SIMILAR.get(p, []) if x in phones), [])
    return out


# 拼读规则（词典里没有的音节）：先长后短
_CONS = [("sch", ["s", "k"]), ("tch", ["ch"]), ("ch", ["ch"]), ("sh", ["sh"]), ("th", ["th"]), ("ph", ["f"]), ("ng", ["ng"]),
         ("ck", ["k"]), ("qu", ["k", "w"]), ("wh", ["w"]), ("gh", ["g"]), ("kh", ["hh"]),
         ("b", ["b"]), ("c", ["k"]), ("d", ["d"]), ("f", ["f"]), ("g", ["g"]), ("h", ["hh"]), ("j", ["jh"]), ("k", ["k"]),
         ("l", ["l"]), ("m", ["m"]), ("n", ["n"]), ("p", ["p"]), ("q", ["k"]), ("r", ["r"]), ("s", ["s"]), ("t", ["t"]),
         ("v", ["v"]), ("w", ["w"]), ("x", ["k", "s"]), ("z", ["z"])]
_VOW = [("ai", ["ay"]), ("ay", ["ey"]), ("ei", ["ey"]), ("ey", ["ey"]), ("ee", ["iy"]), ("ea", ["iy"]), ("ie", ["iy"]),
        ("oo", ["uw"]), ("ou", ["aw"]), ("au", ["aw"]), ("oa", ["ow"]), ("oi", ["oy"]), ("oy", ["oy"]),
        ("a", ["aa"]), ("e", ["eh"]), ("i", ["iy"]), ("o", ["ow"]), ("u", ["uw"]), ("y", ["iy"])]


def rules(syl):
    """一个音节按拼读规则 → 音素（拉丁语式的元音）。"y" 在开头当辅音"""
    s = re.sub(r"[^a-z]", "", syl.lower())
    out, i = [], 0
    while i < len(s):
        if s[i] == "y" and i == 0 and len(s) > 1:
            out.append("y"); i += 1
            continue
        for k, v in _VOW + _CONS:
            if s.startswith(k, i):
                out += v; i += len(k)
                break
        else:
            i += 1
    if not any(p in VOWELS for p in out):
        out.append("ah")                                  # 没有元音的（"m"、"hm"）：带一个轻的元音，才唱得出来
    return out


def split_by_vowels(phs, n):
    """一个词的音素按元音分成 n 份（元音个数要等于 n）：两个元音之间的辅音，只有一个就给后面，几个就第一个给前面、其余给后面"""
    vi = [i for i, p in enumerate(phs) if p in VOWELS]
    if len(vi) != n:
        return None
    cuts = [0]
    for a, b in zip(vi, vi[1:]):
        cons = b - a - 1
        cuts.append(a + 1 + (1 if cons > 1 else 0))
    cuts.append(len(phs))
    return [phs[cuts[k]:cuts[k + 1]] for k in range(n)]


def clean(cell):
    return cell.strip(PUNCT).strip()


def is_latin(cell):
    return bool(cell) and bool(LATIN.search(cell)) and not re.search(r"[一-鿿]", cell)


def pron(cells, d, phones=()):
    """cells：按唱的顺序每个音的歌词格子（"" 没有字、"-" 拖腔、中文字、英文音节）→ 同样长的列表：英文格子是音素列表，其余是 None"""
    out = [None] * len(cells)
    i = 0
    while i < len(cells):
        c = cells[i] or ""
        if not is_latin(c):
            i += 1
            continue
        idx = [i]                                         # 这个词的几个格子：前面的都以 "-" 结尾
        while clean(cells[idx[-1]] or "").endswith("-"):
            j = idx[-1] + 1
            while j < len(cells) and cells[j] in ("", "-"):   # 中间夹着拖腔的音
                j += 1
            if j >= len(cells) or not is_latin(cells[j] or ""):
                break
            idx.append(j)
        parts = [clean(cells[k]).strip("-").strip(PUNCT) for k in idx]
        word = re.sub(r"[^a-z']", "", "".join(parts).lower())
        if len(parts) == 1:
            phs = [d.get(word) or d.get(word.strip("'")) or rules(parts[0])]
        else:
            phs = split_by_vowels(d.get(word) or [], len(parts)) or [rules(p) for p in parts]
        for k, p in zip(idx, phs):
            out[k] = p
        i = idx[-1] + 1
    fixed(cells, out)
    for k, p in enumerate(out):
        if p is not None:
            p = fit(p, phones)
            out[k] = p if any(x.split("/")[-1] in VOWELS for x in p) else None   # 没剩下元音（声音包唱不了）：这个音照旧唱唱名
    return out


# 固定读法（诗歌里常见、词典和拼读规则都读不对的）：连着的几个音节 → 各自的音素。中间夹着拖腔、没字的音不算
FIXED = {("hi", "ne", "ni"): [["hh", "ey"], ["n", "eh"], ["n", "iy"]],      # Hi-Ne-Ni（希伯来语 hineni，"我在这里"）：Hey Ne Nee
         ("hi", "ne"): [["hh", "ey"], ["n", "eh"]]}


def fixed(cells, out):
    sung = [k for k, c in enumerate(cells) if c and c != "-"]
    key = [re.sub(r"[^a-z]", "", (cells[k] or "").lower()) for k in sung]
    q = 0
    while q < len(sung):
        for seq, phs in sorted(FIXED.items(), key=lambda x: -len(x[0])):
            if tuple(key[q:q + len(seq)]) == seq:
                for n, p in enumerate(phs):
                    out[sung[q + n]] = list(p)
                q += len(seq) - 1
                break
        q += 1


def is_en(phs):
    """这个字的音素是不是英文的（pron 给的）：有 en/ 开头的"""
    return any(p.startswith("en/") for p in phs)


def vowel_index(phs):
    return next((i for i, p in enumerate(phs) if p.split("/")[-1].split("_")[-1].lower().rstrip("012") in VOWELS), 0)


_SOULX = None


def soulx_phones():
    """SoulX 的英文音素（phone_set.json 里 en_ 开头的，去掉重音数字，小写）"""
    global _SOULX
    if _SOULX is None:
        import json
        _SOULX = {}
        for p in glob.glob("/data/svs/soulx/soulxsinger/utils/phoneme/phone_set.json"):
            _SOULX = {x[3:].rstrip("012").lower(): x[3:].rstrip("012").lower() for x in json.load(open(p, encoding="utf-8")) if str(x).startswith("en_")}
    return _SOULX


def soulx(phs):
    """音素（pron 已经按 soulx_phones 换过：ax → ah）→ SoulX 的写法：en_HH-AY1（第一个元音重读，别的元音不重读）"""
    out, first = [], True
    for p in phs:
        if p in VOWELS:
            out.append(p.upper() + ("1" if first else "0")); first = False
        else:
            out.append(p.upper())
    return "en_" + "-".join(out)
