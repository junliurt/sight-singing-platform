# -*- coding: utf-8 -*-
"""
大家上传的谱子：
  1. 识谱结果缓存：完全相同的谱子文件（按文件内容的指纹）再上传，直接用上次的识谱结果，不用再识谱；
  2. 自动谱库：识谱成功的谱子加进谱库，首页的"选择谱库曲子"里就能选；
     同一首歌又有人上传（不同的截图、照片），把几次识谱结果逐小节投票取多数，传的人越多越准。
     10-26 起：哪一首按旋律认（曲名识错也归到同一首，同名不同曲另存"另一版"）；有人核对过（编辑器里改过并保存）的版本为准，
     识谱结果改不动它；投票一张图片一票（10-27 以前一人一票）；歌词逐段挑，后来的只补空缺（见 vote、with_lyrics、match）。
数据放在 DATA/library/ 下（不在程序目录里，更新程序不会丢）：
  cache/<指纹>_<声部>_<版本>.json   识谱结果（版本 = CACHE_VER，规则变了旧缓存就不用了）
  songs/<编号>.json             一首歌：每次上传的识谱结果 + 投票后的结果
  songs/<编号>.score.txt        投票后的谱子（分析程序用）
"""
import hashlib
import json
import os
import re
import threading
import time
from collections import Counter

PART_NAMES = {"S": "女高音", "A": "女低音", "T": "男高音", "B": "男低音", "V1": "第一声部", "V2": "第二声部", "V3": "第三声部"}
OLD_PART_NAMES = {"V1": "第一行", "V2": "第二行", "V3": "第三行"}   # 11-03 以前的叫法：以前存下的歌名里还有
_lock = threading.Lock()


def _dir(data, *sub):
    d = os.path.join(data, "library", *sub)
    os.makedirs(d, exist_ok=True)
    return d


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:32]


# ---------------------------------------------------------------- 1. 识谱结果缓存
CACHE_VER = "v12"   # 识谱程序的结果格式/规则变了就改这个：旧缓存自动作废（v7：延音线保留两个音、音后加 ~，圆滑线标 ( )，2026-10-15；v9：歌词按图上位置分到音上、按歌词补圆滑线、编出来的歌词不要，2026-10-20；v10：模型选了、数字又多的行量不到小节线也不扔，2026-10-23《Hi-Ne-Ni》漏了一整行；v11：括号、行组按图上量的，歌词配圆滑线，2026-11-02《感谢诗》；v12：合唱谱各声部一组一组排、不唱的组补休止，2026-11-03《盼望不熄》）


def cache_get(data, digest, part):
    if not digest:
        return None
    try:
        return json.load(open(os.path.join(_dir(data, "cache"), f"{digest}_{part or 'all'}_{CACHE_VER}.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None


def cache_put(data, digest, part, result):
    if not digest:
        return
    with open(os.path.join(_dir(data, "cache"), f"{digest}_{part or 'all'}_{CACHE_VER}.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False)


# ---------------------------------------------------------------- 2. 自动谱库
def norm_title(title):
    """比较曲名用：去掉空格、标点、括号里的说明，以及开头的诗歌本编号（"387 主是我的诗歌"和"主是我的诗歌"是同一首，10-26）"""
    t = re.sub(r"[（(][^）)]*[）)]", "", title or "")
    t = re.sub(r"^\s*\d{1,4}(?=\s*\D)\s*[.、．]?\s*", "", t)
    return re.sub(r"[\s\W_]+", "", t).lower()


def name_key(title):
    """比较"是不是同一个名字"用：和 norm_title 一样去掉编号、空格、标点，但括号里的说明留着——
    "主，我邀请你（反复版）"和"主，我邀请你"是两首（10-27：库里有了反复版，原来那首又显示成"主，我邀请你（第一行）"）"""
    t = re.sub(r"^\s*\d{1,4}(?=\s*\D)\s*[.、．]?\s*", "", title or "")
    return re.sub(r"[\s\W_]+", "", t).lower()


def song_id(title, part, variant=0):
    """歌的编号：曲名（去掉标点、括号里的说明）+ 声部；同名不同曲的"另一版"（variant ≥ 1，10-26）另算编号"""
    return hashlib.sha1(f"{norm_title(title)}|{part or ''}{f'|v{variant}' if variant else ''}".encode("utf-8")).hexdigest()[:12]


def variant_title(title, variant):
    """同名不同曲：第 1 个"另一版"叫"曲名（另一版）"，再有就"（另一版 2）"……"""
    return title if not variant else f"{title}（另一版{'' if variant == 1 else ' ' + str(variant)}）"


def bars_of(visual):
    """核对页格式的小节（去掉空行和 // 说明行）"""
    return [l.strip() for l in (visual or "").splitlines() if l.strip() and not l.strip().startswith("//")]


def lyrics_of(visual):
    """核对页格式里跟在小节后面的歌词行（"// 词1: …"）→ {小节序号(从0起): [行, ...]}"""
    out, i = {}, -1
    for l in (visual or "").splitlines():
        l = l.strip()
        if not l:
            continue
        if l.startswith("//"):
            if l.startswith("// 词") and i >= 0:
                out.setdefault(str(i), []).append(l)
        else:
            i += 1
    return out


def _verse(line):
    """歌词行"// 词2: …" → 第几段（"2"）"""
    m = re.match(r"//\s*词(\d+)", line)
    return m.group(1) if m else line


def with_lyrics(bars, versions):
    """投票出来的小节 + 各版的歌词 → 核对页格式全文。歌词只配给和那一版一模一样的小节；
    10-26 起逐小节、逐段挑：已核对的版本优先（新的在前），其次按上传先后（早的在前）——后来的识谱结果只能补空缺，不能盖掉已有的
    （以前整份用最近一版的歌词：学员庚那次识错了第 1–5 小节的第 2、3 段，就把谱子库《我心快乐》原来对的歌词换掉了）"""
    rank = lambda v: 0 if v.get("verified") == "admin" else 1        # 管理员确认的歌词最先（10-27）
    order = sorted((v for v in reversed(versions) if v.get("verified")), key=rank) + [v for v in versions if not v.get("verified")]
    lines = []
    for i, b in enumerate(bars):
        lines.append(b)
        got = {}
        for v in order:
            vb = v.get("bars") or []
            if i < len(vb) and vb[i] == b:
                for line in (v.get("lyrics") or {}).get(str(i), []):
                    got.setdefault(_verse(line), line)
        lines += [got[k] for k in sorted(got, key=lambda k: (not k.isdigit(), int(k) if k.isdigit() else 0, k))]
    return "\n".join(lines)


def vote(versions):
    """几次识谱结果 → (小节列表, 调, 每小节拍数, 速度)。
    有人核对过（编辑器里改过并保存、管理员改过：verified）就用最后核对的那一版，识谱结果改不动它（10-26）；
    管理员确认过的（verified == "admin"，10-27）压过别人的核对；
    没有核对过的才投票：一张图片一票（10-27 你定的；10-26 是一人一票）——同一张图（图片指纹一样）只算最后一版，不同的照片各算一票、
    不管是不是同一个人拍的（识谱错在哪跟着图片走：拍歪、反光、印得淡）；小节数以多数为准；小节数相同的那几次逐小节取多数（票数一样时用较早上传的）"""
    checked = checked_versions(versions)
    if checked:
        v = checked[-1]
        return v["bars"], v["key"], v["beats_per_bar"], v["tempo"]
    last = {}
    for v in versions:                                       # 没记图片指纹的（谱子库的谱子改的、以前的）各算一张
        last[v.get("image") or v.get("source")] = v
    versions = sorted(last.values(), key=lambda v: v.get("time") or 0)
    n = Counter(len(v["bars"]) for v in versions).most_common(1)[0][0]
    same = [v for v in versions if len(v["bars"]) == n]
    bars = [Counter(v["bars"][i] for v in same).most_common(1)[0][0] for i in range(n)]
    pick = lambda k: Counter(v[k] for v in versions).most_common(1)[0][0]
    return bars, pick("key"), pick("beats_per_bar"), pick("tempo")


# 旋律相似度（10-26）：按旋律认是不是同一首歌，不只看曲名
SAME_SONG = 0.85     # 到这个就是同一首歌（曲名识错了也算）
SAME_TITLE_OK = 0.5  # 曲名一样、旋律到这个也算同一首（识谱有错）；不到就是另一个版本（编曲、版本不同），另存一首，不混在一起投票


def melody(bars, to_score):
    """小节（核对页格式）→ 旋律：一串音（升降 + 唱名 + 高低八度；不管时值、小节线、反复，休止不算）"""
    text = to_score("x", "C", 4, 0, "\n".join(bars))
    return re.findall(r"(?:^|\s)([#b]?[1-7]['_]*):", text, re.M)


def similarity(a, b):
    """两段旋律有多像：0–1（difflib 的最长公共片段比例；少几个音、多几个音、个别音认错都只扣一点）"""
    import difflib
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def _load_songs(data, part):
    d = _dir(data, "songs")
    out = []
    for f in os.listdir(d):
        if f.endswith(".json"):
            try:
                s = json.load(open(os.path.join(d, f), encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (s.get("part") or "") == (part or "") and s.get("bars"):
                out.append(s)
    return out


def match(data, title, part, visual, to_score):
    """这份识谱结果是谱子库里的哪一首：(编号, 那首歌（没有就 None）, 旋律相似度, 曲名)。
    旋律到 SAME_SONG 的就是那一首，不管曲名；否则曲名一样、旋律到 SAME_TITLE_OK 的算同一首；
    曲名一样、旋律差得多的，是另一个版本："曲名（另一版）"（还有就"（另一版 2）"……）；都没有就是新歌"""
    mel = melody(bars_of(visual), to_score)
    songs = _load_songs(data, part)
    best = max(((similarity(mel, melody(s["bars"], to_score)), s) for s in songs), key=lambda x: x[0], default=(0.0, None))
    if best[1] is not None and best[0] >= SAME_SONG:
        return best[1]["id"], best[1], best[0], best[1]["title"]
    for v in range(100):
        sid = song_id(title, part, v)
        song = next((s for s in songs if s["id"] == sid), None)
        if song is None:
            return sid, None, 0.0, variant_title(title.strip(), v)
        sim = similarity(mel, melody(song["bars"], to_score))
        if sim >= SAME_TITLE_OK:
            return sid, song, sim, song["title"]
    raise RuntimeError("同名的版本太多")


def checked_versions(versions):
    """核对过的版本（按先后）：有管理员确认的只算管理员确认的（10-27）"""
    return [v for v in versions if v.get("verified") == "admin"] or [v for v in versions if v.get("verified")]


def verified_visual(song):
    """谱子库这首歌核对过的那一版（核对页格式，带歌词）；没有核对过的返回 None"""
    checked = checked_versions(song.get("versions", []))
    return with_lyrics(checked[-1]["bars"], song["versions"]) if checked else None


def add_version(data, title, part, key, bpb, tempo, visual, source, to_score, person=None, verified=False, image=None):
    """把一次识谱结果（或一次改谱）加进谱库；to_score(title, key, bpb, tempo, visual) → 谱子文本。返回歌的编号（曲名不明就不加，返回 None）。
    person：上传的人；image：谱子图片的指纹（一张图片一票，10-27）；verified：人核对过的（编辑器里改过并保存），谱子库以它为准；"admin"：管理员确认的（10-27），压过别人的核对。
    哪一首按旋律认（match）：曲名识错也能归到同一首；同名不同曲的另存一首"""
    for k, label in [*PART_NAMES.items(), *OLD_PART_NAMES.items()]:   # 谱子库给谱子文件的歌名后面加了声部（"主，我邀请你（第一声部）"），编辑器保存时又带回来：
        if title.endswith(f"（{label}）") and not part:      # 去掉、记成声部（10-27：不然另建一首"主，我邀请你（第一行）"）
            title, part = title[:-len(label) - 2], k
            break
    if not norm_title(title) or norm_title(title) == "未命名" or not bars_of(visual):
        return None
    d = _dir(data, "songs")
    with _lock:
        sid, song, _, name = match(data, title, part, visual, to_score)
        if song is None:
            song = dict(id=sid, title=name, part=part or "", versions=[], created=time.time())
        elif verified and len(bars_of(visual)) < 0.9 * len(song.get("bars") or []):
            verified = False                                 # 改谱时删得只剩一部分（比如只留自己唱的几小节）：不当整首核对过的

        version = dict(bars=bars_of(visual), key=key, beats_per_bar=float(bpb), tempo=int(tempo or 0),
                       source=source, time=time.time(), lyrics=lyrics_of(visual), person=person or "", image=image or "",
                       verified="admin" if verified == "admin" else bool(verified))
        if str(source).startswith("edit-"):                 # 改过谱子：顶掉同一次上传识谱出来的那一版（改过的更可信）
            song["versions"] = [v for v in song["versions"] if v.get("source") != source[5:]]
        old = [i for i, v in enumerate(song["versions"]) if v.get("source") == source]
        if old and not source.startswith("edit-"):
            return sid                                       # 同一次上传不重复算
        if old:                                              # 同一次结果又改了一遍：用最后一次的
            song["versions"][old[0]] = version
        else:
            song["versions"].append(version)
        write_song(d, song, to_score)
    return sid


def display_name(d, song):
    """谱子库里这首歌显示的名字：合唱谱来的（记着声部）一律在后面加声部："感谢诗（第二声部）""盼望不熄（女高音）"。
    10-27 定的是"库里有别的声部才加"；11-03 你发现库里只有一个声部时，唱另一个声部的人看歌名以为就是自己的，选了对不上，改成一律加"""
    if not song.get("part"):
        return song["title"]
    return song["title"] + f"（{PART_NAMES.get(song['part'], song['part'])}）"


def write_song(d, song, to_score):
    """按各版本重新算出谱子库这首歌（vote + with_lyrics），写 <编号>.json 和 <编号>.score.txt"""
    bars, k, b, t = vote(song["versions"])
    song.update(bars=bars, key=k, beats_per_bar=b, tempo=t, updated=time.time())
    name = display_name(d, song)
    with open(os.path.join(d, song["id"] + ".score.txt"), "w", encoding="utf-8") as fh:
        fh.write(to_score(name, k, b, t, with_lyrics(bars, song["versions"])))
    with open(os.path.join(d, song["id"] + ".json"), "w", encoding="utf-8") as fh:
        json.dump(song, fh, ensure_ascii=False, indent=1)


def songs(data, with_time=False):
    """[(选项值, 显示的名字), ...]，最新进谱库的在前（10-20 你定的；原来是上传次数多的在前）。with_time：每项后面加进谱库的时间"""
    out = []
    d = _dir(data, "songs")
    for f in os.listdir(d):
        if f.endswith(".json"):
            try:
                s = json.load(open(os.path.join(d, f), encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if os.path.exists(os.path.join(d, s["id"] + ".score.txt")):
                name = display_name(d, s)
                out.append((s.get("created") or s.get("updated", 0), "lib:" + s["id"], name))
    out.sort(key=lambda x: -x[0])
    return [(v, name, t) if with_time else (v, name) for t, v, name in out]


def part_info(data):
    """谱子库里合唱谱的各声部：{"lib:编号": (歌名, 声部)}（首页把同一首歌的几个声部合成一个选项，11-03）"""
    out, d = {}, _dir(data, "songs")
    for f in os.listdir(d):
        if f.endswith(".json"):
            try:
                s = json.load(open(os.path.join(d, f), encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if s.get("part") and os.path.exists(os.path.join(d, s["id"] + ".score.txt")):
                out["lib:" + s["id"]] = (s["title"], s["part"])
    return out


def song_by_value(data, value):
    """选项值 "lib:编号" → 谱子库里这首歌（dict）；没有返回 None"""
    sid = value[4:] if str(value or "").startswith("lib:") else ""
    if not re.fullmatch(r"[0-9a-f]{12}", sid):
        return None
    try:
        return json.load(open(os.path.join(data, "library", "songs", sid + ".json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None


def other_parts(data, song):
    """谱子库里同一首合唱谱的其余声部（名字一样、声部不同；"另一版"名字不一样，不算）：{声部: 谱子文件}（11-03 合成总谱用）"""
    out = {}
    if not song or not song.get("part"):
        return out
    d = _dir(data, "songs")
    for f in os.listdir(d):
        if not f.endswith(".json") or f == song["id"] + ".json":
            continue
        try:
            o = json.load(open(os.path.join(d, f), encoding="utf-8"))
        except (OSError, ValueError):
            continue
        sc = os.path.join(d, o.get("id", "") + ".score.txt")
        if o.get("part") and o["part"] != song["part"] and name_key(o.get("title") or "") == name_key(song["title"]) and os.path.exists(sc):
            out.setdefault(o["part"], sc)
    return out


def score_file(data, value):
    """选项值 "lib:编号" → 谱子文件路径（不存在返回 None）"""
    sid = value[4:] if value.startswith("lib:") else ""
    if not re.fullmatch(r"[0-9a-f]{12}", sid):
        return None
    p = os.path.join(data, "library", "songs", sid + ".score.txt")
    return p if os.path.exists(p) else None
