# -*- coding: utf-8 -*-
"""
单元测试：直接调用网站代码里的函数，不开浏览器、不连网，几秒跑完。
每个测试 = 准备输入 → 调函数 → 用 assert 写下"应该得到什么"。assert 后面的条件不成立，这个测试就失败。
"""
import os

import pytest

import history
import jianpu
import score_edit
import summary

QUICK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "练习曲一.score.txt")


# ---------------------------------------------------------------- 谱子文件的读取（jianpu.parse、score_edit.read_meta）
def test_quick_score_has_20_bars():
    """练习曲一一共 20 个小节（谱子文件里一行一个小节）"""
    assert len(jianpu.parse(QUICK)) == 20


def test_every_bar_adds_up_to_two_beats():
    """3/4 拍：每个小节里所有音的拍数加起来都应该是 3。拍数加不对，说明识谱或者解析出错了"""
    for i, bar in enumerate(jianpu.parse(QUICK), 1):
        assert sum(n[3] for n in bar["notes"]) == pytest.approx(3.0), f"第 {i} 小节拍数不对"


def test_first_notes_are_read_right():
    """第 1 小节开头"1:1 3:0.5 5:0.5"：每个音读成 (升降号, 唱名, 第几组, 拍数)"""
    assert jianpu.parse(QUICK)[0]["notes"][:3] == [("", "1", 0, 1.0), ("", "3", 0, 0.5), ("", "5", 0, 0.5)]


def test_low_octave_note():
    """第 2 小节的 "7_" 是低音 7：第几组 = -1"""
    assert jianpu.parse(QUICK)[1]["notes"][2] == ("", "7", -1, 0.5)


def test_score_header():
    """谱子开头的设置：标题、调号、每小节几拍、速度"""
    assert score_edit.read_meta(QUICK) == {"title": "练习曲一", "key": "G", "beats_per_bar": 3.0, "tempo": 96}


# ---------------------------------------------------------------- "我的历史"里用到的小函数（history.py）
@pytest.mark.parametrize("raw, expected", [               # 一个测试，用几组数据各跑一遍（参数化）
    ("主是我的诗歌（来自谱子截图）", "主是我的诗歌"),       # 括号里的说明去掉
    ("主是 我的 诗歌", "主是我的诗歌"),                     # 空格去掉
    ("节拍音准训练八", "节拍音准训练八"),                   # 本来就干净的不变
])
def test_norm_title(raw, expected):
    """同一首歌，不同的写法要认成同一首（"和以前比"靠它分组）"""
    assert history.norm_title(raw) == expected


@pytest.mark.parametrize("value, expected", [
    (0.3, "+0.30"),           # 偏高 0.3 个半音：带正号，两位小数（10-28）
    (-1.2, "-1.20 ⚠️"),       # 偏离超过 0.7 个半音：加警告
    (0.7, "+0.70"),           # 正好 0.7：边界上，不警告（边界值测试）
    (None, "—"),              # 没测到
])
def test_fmt_off(value, expected):
    assert history.fmt_off(value) == expected


def _bars(n, ok):
    return {"bars": {(1, 1): dict(n=n, ok=ok, off=0.0)}}


@pytest.mark.parametrize("before, after, word", [
    ((10, 2), (10, 8), "好多了"),     # 20% → 80%：多了 0.6
    ((10, 5), (10, 6), "好一些"),     # 50% → 60%：多了 0.1（正好在线上）
    ((10, 5), (10, 5), "差不多"),
    ((10, 6), (10, 5), "差了一些"),
    ((10, 9), (10, 2), "差了不少"),
])
def test_compare_two_tries(before, after, word):
    """两次对比：同一小节唱准的比例变了多少，说成"好多了 / 好一些 / 差不多 / 差了一些 / 差了不少" """
    rows = history.compare_rows(_bars(*before), _bars(*after))
    assert rows[0][4] == word


# ---------------------------------------------------------------- 规则：变绿的线
def test_green_line_is_90_percent():
    """10-21 定的：指标框、历史表都要 90% 及以上才是绿色。有人改了这条线，这个测试会提醒"""
    assert summary.GREEN == 0.9


@pytest.mark.parametrize("frac, shown, green", [      # 边界值：线下一点、正好在线上、线上一点
    (0.894, 89, False),
    (0.896, 90, True),      # 显示"90%"，就必须是绿的（10-22 以前这里是黄的：按 0.896 < 0.9 判断）
    (0.9, 90, True),
    (0.91, 91, True),
    (0.0, 0, False),
    (1.0, 100, True),
])
def test_colour_follows_the_shown_percent(frac, shown, green):
    """颜色按页面上显示出来的百分数判断，不会出现"显示 90% 却是黄色" """
    assert summary.pct(frac) == shown
    assert summary.passes(frac) is green


@pytest.mark.parametrize("fill, short", [(0.794, True), (0.796, False), (0.8, False), (0.95, False)])
def test_long_note_line_follows_the_shown_percent(fill, short):
    """长音唱满的线（80%）也按显示的百分数：唱满 79.6% 显示"80%"，就不能再说"长音偏短" """
    assert (summary.pct(fill) < summary.pct(summary.FILL)) is short


# ---------------------------------------------------------------- 明显唱错的音（summary.note_marks）
def test_drift_is_not_a_wrong_note(tmp_path):
    """整小节一起偏了（心里的"1"变了）不算唱错音；只有扣掉整小节偏移后还差得多的才算。
    10-23 以前用相对整首的偏差：跑了调的人开头一大片都被列成"唱错"，AI 点评就说错了"""
    (tmp_path / "notes.csv").write_text(
        "小节,第几遍,谱子上的音,开始时间(秒),应唱(Hz),实唱(Hz),偏差(半音),扣掉小节整体偏移后(半音)\n"
        "1,1,5,1.0,200,170,-3.0,-0.1\n"         # 整小节低了 3 个半音，音程是对的
        "1,1,6,1.2,224,190,-2.9,+0.0\n"
        "1,1,5,1.4,200,170,-3.1,-0.2\n"
        "2,1,3,2.0,160,180,+3.4,+2.0\n",         # 这个音和前后音的距离不对
        encoding="utf-8")
    wrong = summary.wrong_notes(str(tmp_path))
    assert len(wrong) == 1 and wrong[0].startswith("第2小节第1个音") and "唱成了 ♯4" in wrong[0]   # 3 高 2 个半音（11-04 起可以说升降）


# ---------------------------------------------------------------- AI 声音的拼音词典（歌声合成/score_to_ds.read_dict）
@pytest.mark.parametrize("text", [
    'entries:\n- {grapheme: SP, phonemes: [SP]}\n- {grapheme: ni, phonemes: [zh/n, zh/i]}\n- {grapheme: "-", phonemes: [SP]}\n',   # Liam、Keiro 的写法（一行一条）
    'entries:\n- grapheme: ni\n  phonemes:\n  - zh/n\n  - zh/i\n',                                                              # 绮萱的写法（分行）
])
def test_voice_dictionary_is_read(tmp_path, text):
    """两种词典写法都读得出 "ni" → n i（10-23 以前一行一条的写法读成 "ni,"，Liam、Keiro 的"唱词"示范全在唱唱名）"""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "歌声合成"))
    import score_to_ds
    (tmp_path / "dsdur").mkdir()
    (tmp_path / "dsdur" / "dsdict-zh.yaml").write_text(text, encoding="utf-8")
    d = score_to_ds.read_dict(str(tmp_path))
    assert d.get("ni") == ["n", "i"] and not any(k.endswith(",") for k in d)


def test_english_lyrics_read_by_syllable():
    """识谱读歌词：英文按音节分、一个词的前几个音节带 "-"（10-23 以前一个字母算一个字，"HiNe Ni" 成了 H i N e N i）；中文照旧一字一个"""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "看图识谱"))
    from score_ocr import lyric_tokens
    assert lyric_tokens("里 HiNe Ni, HiNe Ni.") == ["里", "Hi-", "Ne", "Ni,", "Hi-", "Ne", "Ni."]
    assert lyric_tokens("Hal-le-lu-jah, a - men") == ["Hal-", "le-", "lu-", "jah,", "a", "-", "men"]
    assert lyric_tokens("让 我 回 到, 主 啊!") == ["让", "我", "回", "到,", "主", "啊!"]


def test_english_lyrics_sung_in_english():
    """唱词：英文唱英文（10-23）。Hi-Ne-Ni 读 Hey Ne Nee；词典里的词按元音分给各个音；声音包没有的音素换成相近的"""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "歌声合成"))
    import en_lyrics as E
    d = {"hi": ["hh", "ay"], "ni": ["n", "iy"], "hallelujah": ["hh", "ae", "l", "ax", "l", "uw", "y", "ax"], "amen": ["ey", "m", "eh", "n"]}
    cells = ["里", "Hi-", "Ne", "-", "Ni,", "Hal-", "le-", "lu-", "jah,", "A-", "men", "Hi", "我"]
    p = E.pron(cells, d)
    assert p[0] is None and p[-1] is None and p[3] is None                    # 中文、拖腔不归这里管
    assert [p[1], p[2], p[4]] == [["en/hh", "en/ey"], ["en/n", "en/eh"], ["en/n", "en/iy"]]
    assert p[5:9] == [["en/hh", "en/ae"], ["en/l", "en/ax"], ["en/l", "en/uw"], ["en/y", "en/ax"]]
    assert p[11] == ["en/hh", "en/ay"]                                          # 单独的 Hi 照词典
    soulx = {x: x for x in ["hh", "ae", "l", "ah", "uw", "y", "ey", "m", "eh", "n", "iy"]}   # SoulX 没有 ax
    q = E.pron(cells, d, soulx)
    assert E.soulx(q[6]) == "en_L-AH1" and E.soulx(q[10]) == "en_M-EH1-N"


def test_thin_scan_rows_are_enlarged_and_darkened():
    """识谱：给模型看的一行放大到 2400 宽；扫描的笔画细、淡时再拉开黑白对比（10-23，《Hi-Ne-Ni》漏下划线、高音点）"""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "看图识谱"))
    import numpy as np
    from PIL import Image, ImageDraw
    import score_ocr
    def row(stroke, grey):
        im = Image.new("RGB", (1280, 90), "white")
        d = ImageDraw.Draw(im)
        for x in range(60, 1200, 60):                            # 一行"数字"：竖笔 + 下划线
            d.rectangle((x, 20, x + stroke - 1, 60), fill=(grey, grey, grey))
            d.rectangle((x - 5, 66, x + 20, 66 + stroke - 1), fill=(grey, grey, grey))
        return im
    assert score_ocr.stroke_width(row(2, 0)) == 2 and score_ocr.stroke_width(row(6, 0)) == 6
    thin, thick = score_ocr.enhance(row(2, 110)), score_ocr.enhance(row(6, 110))
    assert thin.size[0] == 2400 and thick.size[0] == 2400
    darkest = lambda im: np.asarray(im.convert("L")).min()
    assert darkest(thin) < 30                                      # 细而淡的：拉开对比，墨迹变成黑的
    assert darkest(thick) > 60                                     # 粗的：只放大，颜色不动（放大的插值会让边缘深一点，灰 110 → 约 76）


def test_beat_hint_names_the_wrong_bars():
    """识谱：拍数不对的小节再认一遍时，提示里写明是第几小节、认成了几拍、应为几拍（10-23）"""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "看图识谱"))
    import score_ocr
    assert score_ocr.beats_of_line("|: 1':0.5 7:0.25 6:0.25( 5:1) 0:2 :|") == 4
    bars = [dict(line="1':0.5 1':0.5 7:0.5 6:1 0:0.5 3:0.5", ok=False), dict(line="5:4", ok=True), dict(line="6:3 1':1.5", ok=False)]
    h = score_ocr.beat_hint(bars, 4)
    assert "第 1 小节是 3.5 拍" in h and "第 3 小节是 4.5 拍" in h and "第 2 小节" not in h and "应为 4 拍" in h
    assert score_ocr.beat_hint([dict(line="5:4", ok=True)], 4) == ""


def test_thin_scan_measurement_finds_barlines_and_underlines():
    """细淡扫描专用的测量（10-23）：1 像素宽的小节线、逐行数的下划线。画一行"1 1 | 2 2 | 3"：第一小节两个音各两条线，第二小节各一条，第三小节没有"""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "看图识谱"))
    import numpy as np
    from PIL import Image, ImageDraw
    import marks
    ch = 30
    im = Image.new("L", (600, 120), 255)
    d = ImageDraw.Draw(im)
    def digit(x, lines):                                          # 一个"数字"：粗竖笔 + 小钩；下面 lines 条细横线
        d.rectangle((x + 4, 40, x + 9, 70), fill=0); d.rectangle((x, 40, x + 6, 44), fill=0)
        for k in range(lines):
            d.rectangle((x - 4, 74 + 5 * k, x + 14, 74 + 5 * k), fill=0)
    for x in (60, 110): digit(x, 2)
    d.rectangle((160, 40, 160, 70), fill=0)                       # 1 像素宽的小节线
    for x in (210, 260): digit(x, 1)
    d.rectangle((310, 40, 310, 70), fill=0)
    digit(360, 0)
    a = np.asarray(im.convert("RGB"))
    m, f = marks.ink_mask(a), marks.ink_mask(a, 40)
    bars = marks.measure_row_thin(m, f, 40, 71, 0, 120, ch)
    assert [len(b["notes"]) for b in bars] == [2, 2, 1]
    assert [n["under"] for b in bars for n in b["notes"]] == [2, 2, 1, 1, 0]


def test_comfortable_pitch_recommendation():
    """"1"的高度推荐（10-24，pitch_fit）：旋律偏高的《Hi-Ne-Ni》式旋律（1=♭B，旋律在"1"上面 2–16 个半音）女声推荐低一组、男声低两组；
    普通音域的歌推荐和以前的默认一样（女声谱上、男声低一组）"""
    import pitch_fit
    assert pitch_fit.recommend("Bb", (2, 16, 11.0), "female") == "low"
    assert pitch_fit.recommend("Bb", (2, 16, 11.0), "male") == "d24"
    assert pitch_fit.recommend("F", (-5, 9, 2.0), "female") == "high"
    assert pitch_fit.recommend("F", (-5, 9, 2.0), "male") == "low"
    assert [pitch_fit.name_shift(pitch_fit.shift_name(s)) for s in (5, 0, -1, -12, -24)] == [5, 0, -1, -12, -24]
    s = pitch_fit.summary(QUICK, "G")                    # 练习曲一最高到高音 1：女声降 3 个半音、男声降 15 个
    assert s["rec"] == {"female": "d3", "male": "d15"} and len(s["fits"]["female"]) <= 5


def test_same_key_octave_follows_voice():
    """调共用、八度跟声音走（10-24）：男声唱女声推荐的那个调、低八度；有录音时同一种声音照唱的"1"，另一种的同一个调、换八度"""
    import pitch_fit
    mel = (2, 16, 11.0)                                    # 《Hi-Ne-Ni》式：旋律在"1"上面 2–16 个半音
    assert pitch_fit.recommend("Bb", mel, "female") == "low" and pitch_fit.recommend("Bb", mel, "male") == "d24"
    assert pitch_fit.octave_for("Bb", mel, "male", -14) == -14 and pitch_fit.octave_for("Bb", mel, "female", -26 + 12) == -14
    assert pitch_fit.singer_kind(59, mel) == "female"      # 唱的"1"是 B3，旋律中间 A4：女声的音区
    assert pitch_fit.voice_pitch("Bb", mel, "female", 59) == ("mine", 59)
    name, midi = pitch_fit.voice_pitch("Bb", mel, "male", 59)
    assert midi == 47 and (59 - midi) % 12 == 0             # 男声：同一个调（B），低一个八度
    s = pitch_fit.summary(QUICK, "G")
    assert s["fits"]["female"][0] == s["rec"]["female"] and s["fits"]["male"][0] == s["rec"]["male"]


def test_curve_notes_carry_sung_frequency():
    """音高曲线的提示框要显示频率（10-26）：curve.json 每个音多存实唱的 Hz——分析时按没取整的偏差算，以前的结果用 notes.csv 的"实唱(Hz)"；没测到是 None"""
    import numpy as np
    import curve_data
    t = np.arange(0, 2, 0.01)
    f0 = np.full(len(t), 261.63)
    prob = np.ones(len(t))
    notes = [[0.2, 0.8, 60.0, 1, 1, "1", -0.123, -0.456], [1.0, 1.5, 64.0, 1, 1, "3", None, None],
             [1.6, 1.9, 62.0, 2, 1, "2", 0.1, 0.2, 296.4]]
    out = curve_data.pack(t, f0, prob, notes, key=60.0)["notes"]
    assert out[0][7] == -0.46 and out[0][8] == round(440 * 2 ** ((60 - 0.456 - 69) / 12), 1)   # 偏差取 2 位（10-28），频率按原值算
    assert out[1][8] is None
    assert out[2][8] == 296.4


def test_summary_gets_slight_notes_and_meter(tmp_path):
    """写总评时（10-26）：偏了一点的音（10-28 起 0.55–1.20，谱上黄色）单独列给模型、只说"一点"；告诉模型每小节几拍（3/4 拍的歌，模型写过"占满第四拍"）"""
    (tmp_path / "notes.csv").write_text(
        "小节,第几遍,谱子上的音,开始时间(秒),应唱(Hz),实唱(Hz),偏差(半音),扣掉小节整体偏移后(半音)\n"
        "4,1,1,3.2,261.7,249.9,-0.8,-0.8\n4,1,3,3.5,329.7,331.7,+0.1,+0.2\n12,1,5,17.3,361.7,326.0,-1.8,-1.8\n"
        "11,1,2,10.7,293.8,307.0,+0.8,+0.8\n", encoding="utf-8-sig")
    assert summary.slight_notes(str(tmp_path)) == ["第4小节第1个音：谱上 1，低了一点（0.80 个半音）",
                                                   "第11小节第1个音：谱上 2，高了一点（0.80 个半音）"]
    sc = tmp_path / "s.score.txt"
    sc.write_text("title: 到主前\nkey: C\nbeats_per_bar: 3\ntempo: 0\n\n1:1\n", encoding="utf-8")
    assert summary.meter_text(str(sc)) == "每小节 3 拍（3/4 拍）"
    sc.write_text("title: x\nbeats_per_bar: 6\n", encoding="utf-8")
    assert summary.meter_text(str(sc)).startswith("6/8 拍")
    sc.write_text("title: x\nbeats_per_bar: 9\n", encoding="utf-8")
    assert summary.meter_text(str(sc)) == "9/8 拍（每小节 9 个八分音符）"
    assert summary.meter_text(str(tmp_path / "没有.txt")) == "拍号见简谱"


def test_multi_verse_hymn_gets_no_whole_song_repeat():
    """识谱：几段歌词从头到尾都在的赞美诗是一段一段唱，不加整首反复（10-26：《我心快乐》三段词进谱子库成了唱两遍）；
    只有中间一段有两行词的，照旧标反复；头尾各容一个小节没读出两行"""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "看图识谱"))
    import score_ocr
    def run(lyric_n, mute=None):
        n = len(lyric_n)
        lines, visual = [f"{i + 1}:1 1:1" for i in range(n)], [f"{i + 1} 1" for i in range(n)]
        return score_ocr.mark_repeats(lines, visual, lyric_n, mute or [False] * n), lines
    runs, lines = run([3] * 16)
    assert runs == [] and not any("|:" in l or ":|" in l for l in lines)
    assert run([1] + [3] * 14 + [1])[0] == []                    # 弱起小节、末小节只读出一行
    assert run([1, 1, 1, 1, 2, 2, 2, 2, 1, 1])[0] == [(5, 8)]   # 中间一段两行词：还是唱两遍
    assert run([0, 0, 3, 3, 3, 3], [True, True, False, False, False, False])[0] == []   # 前奏不唱：后面整首三段词
    # 主歌三段词 + 一行词的副歌到尾（11-01，《愿神怜悯》）：每段主歌都接副歌，不标；前奏不唱的也一样
    assert run([3] * 8 + [1] * 8)[0] == []
    assert run([1] + [3] * 7 + [1, 0, 1, 1, 1, 1, 1, 1])[0] == []           # 弱起只读出一行、副歌有一小节没读出词
    assert run([0, 0] + [3] * 8 + [1] * 8, [True, True] + [False] * 16)[0] == []
    # 前面一行词、中间几行词、后面又一行词：照旧标反复；开头几行词、后面还有另一段几行词的：开头那段照旧标
    assert run([1, 1, 1, 1, 2, 2, 2, 2, 1, 1, 1, 1])[0] == [(5, 8)]
    assert run([2] * 4 + [1] * 4 + [2] * 4 + [1] * 4)[0] == [(1, 4), (9, 12)]


def _ocr():
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "看图识谱"))
    import marks
    import score_ocr
    return score_ocr, marks


def test_parentheses_are_measured_per_bar():
    """识谱：括号从图上量（11-02《感谢诗》：前奏、间奏、尾奏以前只靠模型看整页，常漏；一行中间的 ")" 也只能按整行算）。
    "(" 中间往左凸、")" 往右凸，竖线是直的；括号可以跨行；只括住一两个音的小括号不算"""
    import numpy as np
    from PIL import Image, ImageDraw
    S, M = _ocr()
    im = Image.new("L", (200, 60), 255)
    d = ImageDraw.Draw(im)
    d.arc((20, 5, 44, 45), 110, 250, fill=0, width=2)              # (
    d.arc((60, 5, 84, 45), -70, 70, fill=0, width=2)               # )
    d.rectangle((120, 5, 121, 45), fill=0)                         # 小节线
    m = np.asarray(im) < 128
    cs, lab = M.components(m)
    sides = sorted((c["x0"], M.paren_side(c, lab, 20)) for c in cs)
    assert [s for _, s in sides] == ["(", ")", None]
    bars = lambda *ps: [dict(notes=[{}] * n, parens=p) for n, p in ps]
    assert M.paren_bars(bars((4, [(0, "(")]), (4, [(4, ")")]), (3, []))) == [True, True, False]               # 前奏两小节
    assert M.paren_bars(bars((6, [(0, "(")]), (6, []), (5, [(5, ")")]), (6, []), (3, []))) == [True, True, True, False, False]   # 第 21–25 小节
    assert M.paren_bars(bars((4, [(4, ")")]), (4, []))) == [True, False]                                      # 上一行开始的括号
    assert M.paren_bars(bars((4, [(1, "("), (3, ")")]), (4, []))) == [False, False]                           # 只括两个音


def test_sharp_sign_is_not_counted_as_a_note():
    """识谱：#5 的升号和数字差不多高，以前当成一个音（11-02《感谢诗》第 19 小节量出 7 个音、模型认出 6 个，合并不上）。
    升号紧贴数字、又高出一截才算；十六分音符之间也很近，但一样高，照样是音"""
    import numpy as np
    from PIL import Image, ImageDraw
    S, M = _ocr()
    im = Image.new("L", (420, 120), 255)
    d = ImageDraw.Draw(im)
    def digit(x, y=40):
        d.rectangle((x, y, x + 11, y + 2), fill=0); d.rectangle((x + 9, y, x + 11, y + 25), fill=0)   # 像 "7"
    d.rectangle((60, 34, 66, 61), fill=0); d.rectangle((57, 44, 69, 46), fill=0)                       # 高出一截的 "#"
    digit(71)                                                                                           # 紧贴的 5
    for x in (150, 175, 200, 225):                                                                     # 十六分音符 6712，间隔一样、一样高
        digit(x)
    d.rectangle((300, 30, 301, 75), fill=0)                                                            # 小节线
    digit(330)
    a = np.asarray(im.convert("RGB"))
    bars = M.measure_row(M.ink_mask(a), 40, 66, 0, 120, 30)
    assert [len(b["notes"]) for b in bars] == [5, 1]


def test_voice_groups_follow_brackets_and_ranges():
    """识谱：多声部行组（11-02《感谢诗》）：模型答的编号差一行（[21, 24]，24 是歌词行）按范围算；
    图上左边把几行连起来的方括号、竖线为准（尾声三行一组，模型只说了两行）"""
    import numpy as np
    S, M = _ocr()
    picked = {20: {}, 22: {}, 30: {}, 32: {}, 34: {}}
    assert S._voice_groups([[20, 23]], picked) == [[20, 22]]
    assert S._voice_groups([[30, 34]], picked) == [[30, 32, 34]]
    lines = [dict(top=40 * k + 10, bottom=40 * k + 30) for k in range(8)]
    mask = np.zeros((400, 600), bool)
    mask[45:195, 20:23] = True                                     # 竖线盖住第 1–4 行（音符行 1、3）
    assert S.bracket_groups(mask, lines, {1: {}, 3: {}, 6: {}}, 18) == [[1, 3]]
    mask[:, 5:7] = True                                            # 比页面一半还高的是边框，不算
    assert S.bracket_groups(mask, lines, {1: {}, 3: {}, 6: {}}, 18) == [[1, 3]]


def test_lyrics_follow_slurs_and_positions():
    """识谱的歌词（11-02《感谢诗》）：
    按顺序分时，圆滑线下的几个音唱一个字（"4⌒3 2⌒1 7 5" 是"哈利路亚"）；
    下一行音符上方的和弦名被量成"第二行歌词"时，按字数找对得上的那一行；
    字叠印成一团、数不清时，看哪个音正下方有字；
    照抄了提示里例句的歌词认得出来"""
    import numpy as np
    S, M = _ocr()
    labs = [["4:0.5(", "3:0.5)", "2:0.5(", "1:0.5)", "7_:1", "5_:1"]]
    assert S.distribute_lyrics(["哈", "利", "路", "亚,"], labs) == [["哈", "-", "利", "-", "路", "亚,"]]
    ch = 20
    xs = [[100, 140, 180, 220], [300, 340, 380]]
    bl = [["1:1"] * 4, ["2:1", "3:1", "0:1"]]
    mask = np.zeros((200, 500), bool)
    lyr, chord = dict(top=100, bottom=118), dict(top=140, bottom=158)
    for x in (100, 180, 220, 300, 340):                            # 字在第 1、3、4、5、6 个音下面
        mask[100:118, x - 8:x + 8] = True
    for x in range(90, 420, 25):                                   # 下面一行和弦名：一个个小块
        mask[142:156, x:x + 9] = True
    out = S.lyrics_by_position(mask, [lyr, chord], {0: list("甲乙丙丁戊")}, xs, bl, ch)
    assert out[0] == [["甲", "-", "乙", "丙"], ["丁", "戊", ""]]
    mask[100:118, 92:228] = True                                   # 前四个字叠印成一团：数不清，按"音下面有没有字"
    out = S.lyrics_by_position(mask, [lyr], {0: list("甲乙丙丁戊己")}, xs, bl, ch)
    assert out[0] == [["甲", "乙", "丙", "丁"], ["戊", "己", ""]]
    assert S.copies_example(S.lyric_tokens("清 晨 阳 光 照 耀 山 和 水 ,"))
    assert not S.copies_example(S.lyric_tokens("我 们 是 主 手 所 造 ,"))


def test_arc_ends_are_not_high_dots_and_ties_keep_sharps():
    """识谱（11-02《感谢诗》）：弧线一端贴着数字，模型认成高音点（"1⌒2" → "1 2'"）——图上没量到点就去掉，量到了留着；
    一个音不会上下都有点；跨小节的延音线 "#1 - - - | 1 - - -"，后一小节沿用升号"""
    S, M = _ocr()
    line, toks = S.drop_arc_highs("1:0.5( 2':0.5)", ["1/1(", "2'/1)"], dict(notes=[dict(high=0), dict(high=0)]))
    assert line == "1:0.5( 2:0.5)" and toks == ["1/1(", "2/1)"]
    assert S.drop_arc_highs("1:0.5( 2':0.5)", ["1/1(", "2'/1)"], dict(notes=[dict(high=0), dict(high=1)]))[0] == "1:0.5( 2':0.5)"
    assert S.drop_arc_highs("1:0.5 2':0.5", ["1/1", "2'/1"], dict(notes=[dict(high=0), dict(high=0)]))[0] == "1:0.5 2':0.5"   # 不在弧线两头
    assert S.parse_token("7_'/1")[0] == "7_"
    chosen = [dict(line="#1:4", toks=["#1", "-", "-", "-"]), dict(line="1:4", toks=["1", "-", "-", "-"])]
    S.carry_tie_accidentals(chosen, [dict(tie_next=True), dict()])
    assert chosen[1]["line"] == "#1:4" and chosen[1]["toks"][0] == "#1"
    chosen = [dict(line="#1:4", toks=["#1"]), dict(line="2:4", toks=["2"])]
    S.carry_tie_accidentals(chosen, [dict(tie_next=True), dict()])
    assert chosen[1]["line"] == "2:4"


def test_choir_score_keeps_every_bar_for_each_part():
    """S.A.T.B. 合唱谱（11-03《盼望不熄》）：所选声部一组一组排——不在的组补休止、钢琴照谱留着（都标成不唱），
    "男齐："写在歌词前的那一行归男声（这几个字不是歌词）；一组标记没读出来的照最近的同样一组补；钢琴谱上方叠着的和弦音不另占小节"""
    S, M = _ocr()
    def row(n, label="", group=None, top=0, sung=True):
        return dict(index=n, part=label, group=group, top=top, bottom=top + 20, sung=sung, bars=4)
    rows = [row(9, "", 0, 100, False), row(10, "piano", 0, 140, False),         # 钢琴前奏一组
            row(14, "", None, 220, False),                                       # 叠在下一组钢琴上的和弦音
            row(16, "", 1, 250, False), row(19, "", 1, 290, False),              # 钢琴第二组
            row(23, "", 2, 400), row(25, "", 2, 440),                            # 只有女声的一组，标记没读出来
            row(28, "S.", 3, 520), row(29, "A.", 3, 560),
            row(32, "S.A.", 4, 640), row(35, "T.B.", 4, 680),
            row(40, "", None, 800, False),                                       # 间奏
            row(45, "男齐", None, 900),                                          # 歌词前写着"男齐："
            row(50, "", None, 1000)]                                             # 没标声部、有歌词：大家一起唱
    lyr = {6: {0: list("主的心意")}, 8: {0: list("容许")}, 9: {0: list("主的")}, 10: {0: list("主的")}, 12: {0: list("主的")}, 13: {0: list("哈利")}}
    plan = lambda p: [(rows[i]["index"], m) for i, m in S.satb_plan(rows, p, lyr, ch=30)]
    assert plan("T") == [(9, "mute"), (16, "mute"), (23, "rest"), (28, "rest"), (35, "sing"), (40, "mute"), (45, "sing"), (50, "sing")]
    assert plan("S") == [(9, "mute"), (16, "mute"), (23, "sing"), (28, "sing"), (32, "sing"), (40, "mute"), (45, "rest"), (50, "sing")]
    assert rows[5]["part"] == "S." and rows[5]["part_guess"]                 # 照下面"S." "A."那一组补的
    assert S.rest_bar(4.0) == ("0:1 0:1 0:1 0:1", "0 0 0 0") and S.rest_bar(3.0)[0] == "0:1 0:1 0:1"
    assert S.has_sung_notes(["( 3:1 5:3 )", "# 词1: 主 的", "0:1 0:1 0:1 0:1", "6_:2 #1:2"])
    assert not S.has_sung_notes(["( 3:1 5:3 )", "# 词1: 主 的", "0:1 0:1 0:1 0:1"])
    fake = lambda msgs, **kw: "```\n男 齐: 主 的 心 意 不 曾 改 变,\n```"
    lines, label = S.read_lyrics(fake, __import__("PIL.Image", fromlist=["Image"]).new("RGB", (400, 60), "white"))
    assert label == "男齐" and "".join(lines[0]) == "主的心意不曾改变,"


def test_ties_and_slurs_across_bar_lines(tmp_path):
    """跨小节的连音线（10-27：《到主前》第 33 小节最后一个音连不到第 34 小节，按钮是灰的）：
    读谱、编辑器保存、写回谱子文件，来回一遍不丢；只剩一头的去掉"""
    sc = tmp_path / "x.score.txt"
    sc.write_text("title: x\nkey: C\nbeats_per_bar: 2\ntempo: 80\n\n"
                  "1:1 2:1~\n2:1 3:1(\n4:1) 5:1\n6:1 7:1(\n", encoding="utf-8")
    bars = jianpu.parse(str(sc))
    assert bars[0]["ties"] == [1]                                # 最后一个音的 ~：连到下一小节
    assert bars[1]["slur_out"] == 1 and bars[2]["slur_in"] == 0  # 圆滑线跨过小节线
    assert bars[3]["slur_out"] is None                           # 最后一小节起头的圆滑线：没有下一小节，不要
    data = score_edit.score_json(str(sc))
    data["bars"][2]["slur_in"] = None                            # 编辑器里另一头没了：保存时两头都去掉
    data["bars"][3]["ties"] = [1]                                # 最后一小节最后一个音：没有可连的
    ok, err = score_edit.clean(data)
    assert err is None and ok["bars"][1]["slur_out"] is None and ok["bars"][3]["ties"] == []
    ok["bars"][1]["slur_out"], ok["bars"][2]["slur_in"] = 1, 0
    sc.write_text(score_edit.data_to_score(ok), encoding="utf-8")
    again = jianpu.parse(str(sc))
    assert again[0]["ties"] == [1] and again[1]["slur_out"] == 1 and again[2]["slur_in"] == 0


def test_whole_song_sung_twice_is_recognised(tmp_path):
    """整首唱了几遍（10-27，sung_range.choose_passes）：开头报幕（把握低）、唱一遍、停 6 秒、再唱一遍 → 2；只唱一遍 → 1。
    从开始唱的地方算起（start），报幕不算"""
    import csv
    import math
    import re
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import analyze_singing as A
    import sung_range
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "练习曲二.score.txt")
    lines = [re.split(r"(?:^|\s)#(?=\s|$)", l)[0].strip() for l in open(src, encoding="utf-8")]
    bars = [l for l in lines if l and not re.match(r"^[a-z_]+\s*:", l)]
    to_score = lambda ls: "beats_per_bar: 2\n" + "\n".join(ls)
    seq = [(semi, beats) for _, _, ns in A.parse_score(src)[2] for _, semi, beats in ns]

    def write(name, times):
        rows = [(k * 0.01, 180 + 40 * math.sin(k / 7), 0.3) for k in range(600)]   # 报幕：音高乱跳、把握低
        for t0 in times:
            t = t0
            for semi, beats in seq:
                if semi is not None:
                    rows += [(t + k * 0.01, 293.66 * 2 ** (semi / 12), 0.9) for k in range(int(beats * 0.75 / 0.01) - 3)]
                t += beats * 0.75
        p = tmp_path / name
        with open(p, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["时间(秒)", "频率(Hz)", "音名", "置信度"])
            w.writerows([f"{a:.3f}", f"{b:.1f}", "", f"{c:.2f}"] for a, b, c in rows)
        return str(p)
    one = sum(b for _, b in seq) * 0.75
    assert sung_range.choose_passes(write("twice.csv", [10, 10 + one + 6]), bars, to_score, A.parse_score, 2, start=10) == 2
    info = {}
    assert sung_range.choose_passes(write("once.csv", [10]), bars, to_score, A.parse_score, 2, start=10, info=info) == 1
    assert info["one"][0] > 0.9                                  # 整首唱一遍对得很好：try_partial 就不再判"只唱了前几小节"（10-28）


def test_first_bars_only_if_the_tempo_is_possible(tmp_path):
    """"只唱了前几小节"（sung_range.choose）：前 8 小节按正常速度唱完就停 → 前 8 小节；同样的音唱得慢 8 倍、铺满整段录音
    （每分钟不到 10 拍，其实是后面还在唱）→ 不算，按整首（10-28：学员甲唱整首反复版被判成"前 23 小节"）"""
    import csv
    import re
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import analyze_singing as A
    import sung_range
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "练习曲二.score.txt")
    lines = [re.split(r"(?:^|\s)#(?=\s|$)", l)[0].strip() for l in open(src, encoding="utf-8")]
    bars = [l for l in lines if l and not re.match(r"^[a-z_]+\s*:", l)]
    to_score = lambda ls: "beats_per_bar: 2\n" + "\n".join(ls)
    first8 = [(semi, beats) for _, _, ns in A.parse_score(src)[2][:8] for _, semi, beats in ns]

    def write(name, spb):
        rows, t = [], 1.0
        for semi, beats in first8:
            if semi is not None:
                rows += [(t + k * 0.01, 293.66 * 2 ** (semi / 12), 0.9) for k in range(int(beats * spb / 0.01) - 3)]
            t += beats * spb
        p = tmp_path / name
        with open(p, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["时间(秒)", "频率(Hz)", "音名", "置信度"])
            w.writerows([f"{a:.3f}", f"{b:.1f}", "", f"{c:.2f}"] for a, b, c in rows)
        return str(p)
    assert sung_range.choose(write("normal.csv", 0.75), bars, to_score, A.parse_score, 2) == (8, False)
    said = []
    assert sung_range.choose(write("slow.csv", 6.0), bars, to_score, A.parse_score, 2, log=said.append) == (len(bars), False)
    assert "不可能，不算" in said[0]


def test_mute_bars_can_help_alignment(tmp_path):
    """清唱对齐拿不唱小节里伴奏弹的音帮忙（10-28，analyze_singing.mute_variant / fit_score）：前奏、间奏、尾奏分得清；
    留下的间奏音标 mute，只用来对齐，评分只算要唱的音"""
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import analyze_singing as A
    p = tmp_path / "s.score.txt"
    p.write_text("beats_per_bar: 2\n( 5:2 )\n1:0.5 3:0.5 5:1\n( 6:1 6:1 )\n5:1 3:1\n( 1:2 )\n", encoding="utf-8")
    A.parse_score(str(p), mute_notes=True)
    assert A.parse_score.mute_cat == ["intro", None, "inner", None, "outro"]
    assert [b[0] for b in A.parse_score(str(p))[2]] == [2, 4]                    # 默认照旧不留不唱的小节
    notes, total = A.mute_variant(str(p), ("inner",))
    assert [(n["bar"], n["mute"]) for n in notes] == [(2, False)] * 3 + [(3, True)] * 2 + [(4, False)] * 2 and total == 6
    for n in notes:                                                              # 要唱的都唱准了，间奏那两个音测歪了：不影响评分
        n["sung"] = 60 + n["rel"] + (5 if n["mute"] else 0)
    assert A.fit_score(notes, 60) == 1.0


def test_partly_sung_score_keeps_every_bar():
    """只唱了一段（10-28，sung_range.mute_outside）：谱子不剪，别的小节加括号当"不唱"（小节号和整首一样）；
    原来就不唱的前奏照旧；:| 在没唱的那段里时，|: 也去掉（不然分析程序跳回去再对一遍）；歌词行留着"""
    import sung_range
    blocks = ["( 3 - 6_ 1 )", "|: 3 6_ 6_ 1\n// 词1: 让 我 回 到", "2 2 7_ 1", "7_ 6_ 0 :| 1 2", "3 3 3 4"]
    assert sung_range.mute_outside(blocks, 1, 3) == ["( 3 - 6_ 1 )", "3 6_ 6_ 1\n// 词1: 让 我 回 到", "2 2 7_ 1",
                                                     "( 7_ 6_ 0 1 2 )", "( 3 3 3 4 )"]
    assert sung_range.mute_outside(blocks, 1, 4)[1].startswith("|: ") and ":|" in sung_range.mute_outside(blocks, 1, 4)[3]
    assert sung_range.mute_outside(blocks, 3, 5)[1] == "( 3 6_ 6_ 1 )\n// 词1: 让 我 回 到"


def test_unsung_bars_follow_the_sung_notes_without_accompaniment_beats(tmp_path):
    """判成清唱、没有伴奏拍子时，前奏 / 间奏 / 尾奏（不唱的小节）在录音里的位置按唱到的音推（10-27：原唱录音前奏几小节竖线不走）"""
    n = lambda d, b: {"d": d, "beats": b}
    bars = [{"notes": [n("1", 4)], "mute": True}, {"notes": [n("2", 4)], "mute": True}] + \
           [{"notes": [n("3", 1), n("0", 1), n("5", 2)]} for _ in range(3)] + [{"notes": [n("1", 4)], "mute": True}] + \
           [{"notes": [n("3", 1), n("0", 1), n("5", 2)]} for _ in range(2)] + [{"notes": [n("6", 4)], "mute": True}]
    spb, t0 = 0.5, 10.0                                      # 每拍 0.5 秒，第 3 小节（第 8 拍）在 10 秒开始唱
    sung = []
    for bar in (3, 4, 5, 7, 8):
        beat = (bar - 1) * 4
        sung += [[bar, 1, 0, t0 + (beat - 8) * spb], [bar, 1, 1, t0 + (beat + 2 - 8) * spb]]
    got = {b: t for b, _, i, t in score_edit.mute_timeline(str(tmp_path), {"bars": bars}, sung)}
    assert got == {1: 6.0, 2: 8.0, 6: 16.0, 9: 22.0}            # 前奏往前推、间奏插值、尾奏往后推


def test_interlude_keeps_its_beats_when_timed_by_accompaniment(tmp_path):
    """有伴奏、按伴奏的拍子计时：唱过以后的不唱小节（间奏）照样占拍子，后面的音不往前挤；开头的前奏、最后的尾奏不留（10-27《主，我邀请你（完整版）》）"""
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import analyze_singing as A
    sc = tmp_path / "s.score.txt"
    sc.write_text("title: t\nbeats_per_bar: 4\n( 1:4 )\n3:2 5:2\n( 1:4 )\n( 2:4 )\n6:4\n( 1:4 )\n", encoding="utf-8")
    beats = lambda ex: [n["beat"] for n in A.build_expected(ex)[3]]
    assert beats(A.parse_score(str(sc))[2]) == [0, 2, 4]                      # 清唱：不唱的小节都跳过（和以前一样）
    _, _, ex = A.parse_score(str(sc), keep_mute=True)
    assert beats(ex) == [0, 2, 12] and A.build_expected(ex)[2] == 16          # 间奏 8 拍留着；尾奏不算进总拍数


def test_interlude_bars_on_the_page_follow_the_accompaniment_beats(tmp_path):
    """网页上间奏小节的竖线：没有反复的谱子，谱上第几拍就是伴奏上第几拍（10-27 以前当成尾奏推，位置错）"""
    import json
    n = lambda d, b: {"d": d, "beats": b}
    bars = [{"notes": [n("1", 4)], "mute": True}, {"notes": [n("3", 4)]}, {"notes": [n("1", 4)], "mute": True},
            {"notes": [n("5", 4)]}, {"notes": [n("1", 4)], "mute": True}]
    (tmp_path / "beats.json").write_text(json.dumps({"beats": [float(i) for i in range(40)], "start_beat": 10, "step": 1.0,
                                                    "total_beats": 12.0, "pass_starts": [10]}), encoding="utf-8")
    got = {b: t for b, _, i, t in score_edit.mute_timeline(str(tmp_path), {"bars": bars})}
    assert got == {1: 6.0, 3: 14.0, 5: 22.0}                                  # 前奏、间奏、尾奏


def _bars_notes(levels, per=2, first=None):
    """每小节 per 个音、整体偏差 levels[i]（半音）的假测量结果；first：某些小节第一个音另给偏差（变的那一步）"""
    notes, t = [], 0.0
    for b, lv in enumerate(levels, 1):
        for k in range(per):
            dev = (first or {}).get(b, lv) if k == 0 else lv
            notes.append(dict(bar=b, pas=1, rel=0.0, sung=dev, t=t, beat=t, beats=1.0, label="1"))
            t += 1.0
    return notes


def test_sudden_key_slip_is_judged_against_the_level_before():
    """调突然掉下来、之后一直没回来：变完的第一小节按变之前的高度判；掉下去再回来：前面偏的那几小节按回来以后的高度判；
    前面已经比开头唱高了、这一下掉回来（10-27 老师说《到主前》第 14 小节的 6 唱低了：其实是第 11–13 小节唱高了）：不标音，说全过程；
    慢慢跑调照旧扣掉、不算唱错"""
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import analyze_singing as A
    ns = _bars_notes([0.0, 0.1, 0.0, 0.1, -0.75, -0.75, -0.7, -0.75, -0.75])        # 一直在开头的调上，第 5 小节起低了 0.8
    A.analyze(ns, 0.0, 4)
    assert [(s["kind"], s["at"][0]) for s in A.analyze.slips] == [("leave", 5)]
    assert all(n["slip_err"] < -0.7 for n in ns if n["bar"] == 5)                # 和变之前的调比（虚线框、说明用）
    assert all(abs(n["interval_err"]) <= 0.3 for n in ns if n["bar"] == 5)        # 唱准照常和附近三小节比：这一下只扣唱稳（10-28）
    assert all(abs(n["interval_err"]) <= 0.3 for n in ns if n["bar"] in (7, 8))   # 后面几小节：心里的"1"变了，照旧扣掉
    assert all(n["slip"] == ("比前面" if n["bar"] == 5 else "") for n in ns)       # 记进 notes.csv 的"调突然变了"
    s = A.analyze.slips[0]                    # 证据：同一个唱名变之前、变之后各唱了多少 Hz（网页上点音对得上，10-27）
    assert s["ev"][0] == "same" and (s["ev"][1][0], s["ev"][2][0]) == (4, 5)
    assert A.slip_text(s).startswith("第 5 小节起一下子比前面低了约 0.80 个半音：第 4 小节的 1 唱 ")   # 两位小数（10-28）
    ns = _bars_notes([0.2, 0.0, 0.5, 0.6, -0.3, -0.3, -0.2, -0.3, -0.2])           # 第 3–4 小节唱高了，第 5 小节掉回来、掉过了头
    A.analyze(ns, 0.0, 4)
    assert [(s["kind"], s["at"][0], s["end"][0], s["back"][0]) for s in A.analyze.slips] == [("home", 3, 4, 5)]
    assert all(abs(n["interval_err"]) <= 0.7 for n in ns)                         # 第 5 小节是准的：不标黄
    assert all(n["slip"] == ("回原调" if n["bar"] == 5 else "") for n in ns)       # 只记下来，图上写 Hz
    t = A.slip_text(A.analyze.slips[0])
    # 写明和谁比（10-28 你问"第 14 小节比谁掉了 0.7"）：比的是前两小节
    assert t.startswith("第 3–4 小节唱高了约 ") and "第 5 小节起一下子比前两小节低了约 " in t and "，掉过了头，之后几小节偏低约 0.30：" in t
    ns = _bars_notes([0.0, 0.1, 0.0, -1.2, -1.4, 0.0, 0.1, -0.1, 0.0])             # 第 4–5 小节低，第 6 小节回来
    A.analyze(ns, 0.0, 4)
    assert [(s["kind"], s["at"][0], s["end"][0]) for s in A.analyze.slips] == [("back", 4, 5)]
    assert all(n["slip_err"] < -1.0 and abs(n["interval_err"]) <= 0.3 for n in ns if n["bar"] in (4, 5))
    assert A.slip_text(A.analyze.slips[0]).startswith("第 4–5 小节一下子比前后低了约 1.30 个半音，第 6 小节又回来了：")
    ns = _bars_notes([0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.4, 1.6])                 # 慢慢跑高：不是"突然"
    A.analyze(ns, 0.0, 4)
    assert A.analyze.slips == []


def test_key_slip_line_reaches_the_tile_and_english():
    """报告里"调突然变了"那一行：音准框写"调突然变过"（橙色），英文页面翻得出来"""
    import i18n
    import report_en
    line = "第 14 小节起一下子比前面低了约 0.7 个半音：第 13 小节的 6 唱 435 Hz，第 14 小节的 6 唱 420 Hz"
    assert report_en.translate(f"**调突然变了：** {line} ⚠️") == ("**Sudden pitch shift:** from bar 14 suddenly about 0.7 semitones lower than "
                                                                "the bars before: the 6 in bar 13 was sung at 435 Hz, the 6 in bar 14 at 420 Hz ⚠️")
    i18n.LANG.set("en")
    try:
        assert i18n.tr(f"调突然变过：{line}").startswith("Sudden pitch shift: from bar 14 suddenly")
    finally:
        i18n.LANG.set("zh")
    assert report_en.slip_en("第 4–5 小节一下子比前后低了约 1.3 个半音，第 6 小节又回来了") == \
        "bars 4–5 suddenly about 1.3 semitones lower than the bars around them, back on pitch at bar 6"
    assert report_en.slip_en("第 14 小节起一下子比前面低了约 0.7 个半音：从第 13 小节的 4 到第 14 小节的 高1 应该升 7 个半音，唱成了升 6.0 个") == \
        ("from bar 14 suddenly about 0.7 semitones lower than the bars before: from the 4 in bar 13 to the high 1 in bar 14 "
         "should rise 7 semitones, sung as a rise of 6.0")
    # 掉回来 / 拉回来（kind="home"）：说全过程
    home = "第 11–13 小节唱高了约 0.5 个半音，第 14 小节一下子掉了约 0.7 个半音，掉过了头，之后几小节偏低约 0.3：第 13 小节的 6 唱 435 Hz，第 14 小节的 6 唱 420 Hz"
    assert report_en.slip_en(home) == ("bars 11–13 were about 0.5 semitones high, then at bar 14 it suddenly dropped about 0.7 semitones, overshooting: "
                                       "the next bars were about 0.3 low: the 6 in bar 13 was sung at 435 Hz, the 6 in bar 14 at 420 Hz")
    assert report_en.slip_en("第 13 小节唱低了约 0.4 个半音，第 14 小节一下子升了约 0.6 个半音，回到了原来的调").endswith(
        "suddenly rose about 0.6 semitones, back to the original key")
    i18n.LANG.set("en")
    try:
        assert i18n.tr(f"调突然变过：{home}").startswith("Sudden pitch shift: bars 11–13 were about 0.5 semitones high")
    finally:
        i18n.LANG.set("zh")


def test_pitch_points_one_point_per_problem(tmp_path):
    """音准扣分（10-28，summary.pitch_points）：唱准、唱稳各从 100 扣，每扣 1 分都是一条说得出位置的问题——有偏音（≥ 0.5）的小节
    一个扣 1 分；某个唱名总偏、调突然变了，每 0.25 个半音扣 1 分；跑调（11-04 起代替"调走了"）0.30 以内不扣、每多 0.05 扣 1 分；
    测量可疑的小节（和前后都差 1.5 以上）不算；英文也翻得出来"""
    import i18n
    rows = ["小节,第几遍,谱子上的音,偏差(半音),扣掉小节整体偏移后(半音)"]
    for bar in range(1, 13):
        dev = 2.5 if bar == 7 else 1.4 if bar >= 9 else 0.0     # 第 7 小节测错了；第 9 小节起调高了 1.4
        for i, d in enumerate("1235"):
            idev = 0.6 if (bar, d) == (3, "2") else 1.2 if bar == 7 and d == "1" else -0.3 if d == "5" else 0.0
            rows.append(f"{bar},1,{d},{dev:+.1f},{idev:+.1f}")
    (tmp_path / "notes.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (tmp_path / "report.md").write_text("## 一、跑调\n\n**调突然变了：** 第 14 小节起一下子比前面低了约 0.7 个半音："
                                        "第 13 小节的 6 唱 435 Hz，第 14 小节的 6 唱 420 Hz ⚠️\n\n## 二、每小节\n", encoding="utf-8")
    pp = summary.pitch_points(str(tmp_path))
    assert pp["items"] == [("偏音", "第 3 小节：2 唱高了 0.60 个半音", 1), ("总偏", "5 总是唱低，平均低 0.30 个半音", 1),
                           ("突变", "第 14 小节起一下子比前面低了约 0.7 个半音", 3), ("跑调", "越唱越高：最后三分之一比开头高了 1.40 个半音", 22)]
    assert (pp["zhun"], pp["wen"], pp["skip"]) == (98, 75, ["第 7 小节"])
    # 每扣 1 分都说明白（11-04）：跑调写开头、最后三分之一各是哪几小节、调多少（第 7 小节测量可疑，不算），差多少、扣几分；调突然变了、唱名总偏写算式
    assert summary.why_lines(pp, "跑调", pp["items"][3][1], 22) == [
        "开头三分之一（第 1 小节到第 3 小节）的调 +0.00，最后三分之一（第 10 小节到第 12 小节）的调 +1.40（就是曲线下面每小节的小柱子，取中间的数）",
        "差 1.40，比 0.30 多 1.10，每多 0.05 扣 1 分：扣 22 分",
        "各小节的调一直在往高走，不是来回晃（直线拟合 p = 0.001，小于 0.05 才算）"]
    assert summary.why_lines(pp, "突变", pp["items"][2][1], 3) == ["0.7 个半音，每 0.25 个半音扣 1 分：扣 3 分"]
    assert summary.why_lines(pp, "总偏", pp["items"][1][1], 1) == ["0.30 个半音，每 0.25 个半音扣 1 分：扣 1 分"]
    # 明细里写出每个唱偏的音是怎么算的（10-28：也是差分——和全曲的"1"比的偏差减去附近几小节整体的高低）。3877 第 5 小节的 3
    assert summary.calc_line("3", -0.5, 318.5, 314.9, -0.2) == "3：应唱 318.5 Hz，实唱 314.9 Hz，和全曲的“1”比 −0.20；附近几小节整体 +0.30；−0.20 − (+0.30) = −0.50"
    assert summary.calc_line("1", 0.57, 345.3, 358.6, 0.65) == "1：应唱 345.3 Hz，实唱 358.6 Hz，和全曲的“1”比 +0.65；附近几小节整体 +0.08；+0.65 − (+0.08) = +0.57"
    # 调突然变了那一行写明第几小节：唱偏的那几小节到一下子变的那一小节
    assert summary.slip_bars("第 11–13 小节唱高了约 0.5 个半音，第 14 小节一下子掉了约 0.7 个半音，掉过了头，之后几小节偏低约 0.3") == (11, 14, None)
    assert summary.slip_bars("第 4–5 小节（第2遍）一下子比前后低了约 1.3 个半音，第 6 小节又回来了") == (4, 5, "2")
    # 唱准、唱稳在同一个"音高"框里，左右两半（10-28）
    # 几个小节就写出是哪几个（10-28）
    assert summary.point_tile(pp) == ("音高", [("唱准", "98 分", ["第 3 小节有音唱偏 −1 分", "5 总是唱低 −1 分"], "ok"),
                                               ("唱稳", "75 分", ["第 14 小节调突然变了 −3 分", "越唱越高 −22 分"], "bad")], [], "bad")
    # 分数的颜色（10-30 你定的）：超过 95 绿、85–95 黄、不到 85 红
    assert [summary.score_level(v) for v in (100, 96, 95, 85, 84)] == ["ok", "ok", "warn", "warn", "bad"]
    # "可以交给老师了"和绿色一样：唱准、唱稳都超过 95 分（10-30 你定的；原来 90）
    assert summary.ready(dict(zhun=96, wen=100)) and not summary.ready(dict(zhun=95, wen=100)) and not summary.ready(dict(zhun=99, wen=93))
    i18n.LANG.set("en")
    try:
        assert i18n.tr("第 12 小节（第2遍）：高1 唱高了 1.2 个半音、5 唱低了 0.5 个半音") == \
            "bar 12 (time 2): the high 1 was 1.2 semitones high, the 5 was 0.5 semitones low"
        assert i18n.tr("5 总是唱低，平均低 0.30 个半音") == "5 always sung low: 0.30 semitones on average"
        assert i18n.tr("调走了 1.4 个半音：第 9 小节最高，第 1 小节最低") == "Drifted 1.4 semitones: highest at bar 9, lowest at bar 1"
        assert summary.point_tile(pp)[1][0][:3] == ("In tune", "98 points", ["Off notes in bar 3 −1 point", "5 always sung low −1 point"])
        assert summary.point_tile(pp)[1][1][2] == ["Sudden pitch shift at bar 14 −3 points", "Drifted up −22 points"]
        i18n.MISSING.clear()
        page = summary.points_html(pp)
        assert "bar 3: the 2 was 0.60 semitones high" in page and not i18n.MISSING, i18n.MISSING
        assert "Drifted up: the last third was 1.40 semitones higher than the start" in page
    finally:
        i18n.LANG.set("zh")


def test_wen_spread_and_drift_follow_the_literature(tmp_path):
    """唱稳按文献（11-04 你定的，AI_professor/26）：散开 = 同一个谱上的音各减本组平均后的合并标准差（Pfordresher 的精确度），
    每个音最多按 1 个半音算，0.22 以内不扣、每多 0.01 扣 1 分；跑调 = 最后三分之一和开头三分之一的调差多少（Mauch 的 D），
    直线拟合显著才算（来回晃不算），0.30 以内不扣、每多 0.05 扣 1 分"""
    import i18n
    (tmp_path / "report.md").write_text("## 一、跑调\n\n## 二、每小节\n", encoding="utf-8")
    rows = ["小节,第几遍,谱子上的音,偏差(半音),扣掉小节整体偏移后(半音)"]
    for bar in range(1, 13):                       # 3 一次高 0.4、一次低 0.4：平均不偏（没有总偏），也没有一个到 0.55（没有偏音）
        for d in "135":
            x = (0.4 if bar % 2 else -0.4) if d == "3" else 3.0 if (bar, d) == (12, "5") else 0.0
            rows.append(f"{bar},1,{d},{x:+.2f},{x:+.2f}")
    (tmp_path / "notes.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    pp = summary.pitch_points(str(tmp_path))
    # 第 12 小节的 5 偏了 3 个半音：唱准扣 1 分；算散开时按 1 个半音算（不然散开是 0.55、扣 33 分）
    # 11-04 你说把 −5 拆成五个 −1、每一处说清楚：离平常（这个音的平均）差得最多的地方先算，把它唱到和平常一样散开降多少、少扣几分。
    # 第 12 小节的 5 偏得特别多（按 1 个半音算，比平常的 +0.08 高 0.92），这一处就占 4 分；3 一次高一次低，每一处 1 分，改好三处就不扣了
    assert pp["items"] == [("偏音", "第 12 小节：5 唱高了 3.00 个半音", 1),
                           ("散开", "第 12 小节的 5 比平常唱的 5 高了 0.92 个半音", 4), ("散开", "第 1 小节的 3 比平常唱的 3 高了 0.40 个半音", 1),
                           ("散开", "第 2 小节的 3 比平常唱的 3 低了 0.40 个半音", 1), ("散开", "第 3 小节的 3 比平常唱的 3 高了 0.40 个半音", 1)]
    assert (pp["zhun"], pp["wen"]) == (99, 93)
    assert summary.point_tile(pp)[1][1][2] == ["同一个音有时高有时低 −7 分"]          # 框里还是合成一行
    # 0.29 怎么来的（你问的）：先写一次每个音平常多少、散开多少，公式和代进去的数，一共扣几分
    assert summary.spread_head(pp["spread"]) == [
        "每个音你平常唱多少、散开多少：3（12 次）平常 +0.00、散开 0.42；5（12 次）平常 +0.08、散开 0.29；1（12 次）平常 +0.00、散开 0.00",
        "合起来的散开 = √(每个音每次离平常的差，平方后全部加起来 ÷ 每个音的“次数 − 1”加起来) = √(2.84 ÷ 33) = 0.29（次数多的音分量大）",
        "0.29 比 0.22 多 0.07，每多 0.01 扣 1 分：一共扣 7 分。下面每一条是一处这次唱得和平常不一样的地方，把它唱到和平常一样，就少扣那几分"]
    assert summary.why_lines(pp, "散开", pp["items"][1][1], 4) == ["你平常唱 5 是 +0.08（12 次的平均），第 12 小节唱的是 +3.00（红）（按 1 算）",
                                                                 "把这里唱到和平常一样：散开 0.293 → 0.246，少扣 4 分"]
    assert summary.why_lines(pp, "散开", pp["items"][2][1], 1) == ["你平常唱 3 是 +0.00（12 次的平均），第 1 小节唱的是 +0.40",
                                                                 "把这里唱到和平常一样：散开 0.246 → 0.236，少扣 1 分"]
    page = summary.points_html(pp)
    assert page.index("每个音你平常唱多少") < page.index("第 12 小节的 5 比平常唱的 5 高了 0.92 个半音")    # 先写一次，再一条一条
    # 谱上标 ↑↓：扣分的每一处，比平常高 ↑、低 ↓（3 是每小节第 2 个音，5 是第 3 个）
    marks = {f"{b}-{i}": [{"pass_": 1}] for b in range(1, 13) for i in range(3)}
    assert summary.spread_marks(marks, str(tmp_path))
    assert {k: (v[0]["sp"], v[0]["spd"]) for k, v in marks.items() if v[0].get("sp")} == \
        {"12-2": ("hi", 0.92), "1-1": ("hi", 0.4), "2-1": ("lo", 0.4), "3-1": ("hi", 0.4)}
    i18n.LANG.set("en")
    try:
        assert i18n.tr(pp["items"][3][1]) == "the 3 in bar 2 was 0.40 semitones lower than you usually sing it"
        assert i18n.tr("第 12 小节（第2遍）的 5（2 次）比平常唱的 5 低了 1.15 个半音；第 15 小节的 高1 比平常唱的 高1 高了 0.85 个半音") == \
            ("the 5 in bar 12 (time 2) (2 times) was 1.15 semitones lower than you usually sing it; "
             "the high 1 in bar 15 was 0.85 semitones higher than you usually sing it")
        assert summary.point_tile(pp)[1][1][2] == ["Same note sometimes high, sometimes low −7 points"]
        i18n.MISSING.clear()
        summary.points_html(pp)
        assert not i18n.MISSING, i18n.MISSING
    finally:
        i18n.LANG.set("zh")
    # 来回晃：最后三分之一比开头高 0.5，但整首没有一直往一个方向走（p = 0.65），不算跑调；每个音和前后比都准，也不散
    rows = ["小节,第几遍,谱子上的音,偏差(半音),扣掉小节整体偏移后(半音)"]
    for bar, v in enumerate([0.0, 0.9, -0.9, 0.0, 0.9, -0.9, 0.0, 0.9, -0.9, 0.5, 0.5, 0.5], 1):
        rows += [f"{bar},1,{d},{v:+.2f},+0.00" for d in "135"]
    (tmp_path / "notes.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    pp = summary.pitch_points(str(tmp_path))
    assert (pp["items"], pp["wen"]) == ([], 100)
    assert summary.point_tile(pp)[1][1][2] == ["没有扣分：同一个音每次都唱得差不多，调也很稳"]


def test_summary_lint_catches_contradictions():
    """总评写完先查（11-04，summary.lint_summary）：唱稳 95 分或更低却说调稳、写了几个半音，要模型改了重写；节奏稳、唱稳高分时说调稳都可以"""
    low, high = dict(zhun=92, wen=74), dict(zhun=98, wen=100)
    d = lambda verdict, good=(), detail="": dict(verdict=verdict, good=[dict(title=g, detail="") for g in good],
                                                improve=[dict(title="改进", where="第 1 小节", detail=detail, tip="")], next="")
    assert summary.lint_summary(d("整体调性没跑，但第14、19小节音高波动大", ["整体调性稳定"]), low).startswith("唱稳只有 74 分")
    assert summary.lint_summary(d("音准很稳，节奏也好"), low)
    assert summary.lint_summary(d("整体节奏很稳，重点练第 11 小节"), low) == ""
    assert summary.lint_summary(d("节奏很稳，大部分音准，注意个别音程和音高稳定性"), low) == ""      # 建议，不是说稳（e7aa480b）
    assert summary.lint_summary(dict(d("节奏很稳"), good=[dict(title="高音区表现自信", detail="高1 都唱准了，音高位置很稳")]), low) == ""
    assert summary.lint_summary(d("整体调性很稳，节奏也好"), high) == ""
    assert "半音" in summary.lint_summary(d("第二遍跑高了", detail="整个调一下子高了约1.4个半音"), high)
    assert summary.lint_summary(d("第二遍跑高了", detail="两处 4 唱成了 3，低了大约一个全音"), high)


def test_key_slip_notes_are_marked_and_judged_like_others(tmp_path):
    """调突然变了的音（notes.csv 的"调突然变了"，10-27）：谱子（score_edit 的标记）、曲线（curve.json 多一项）都认，
    曲线上的虚线框按"该唱 + 实际偏差 − 扣掉后的偏差"画。10-28 起准不准和别的音一样按偏差判（不再一律标黄：扣的是唱稳，上面有括线）"""
    import numpy as np
    import curve_data
    (tmp_path / "notes.csv").write_text(
        "小节,第几遍,谱子上的音,开始时间(秒),应唱(Hz),实唱(Hz),偏差(半音),扣掉小节整体偏移后(半音),调突然变了,比旁边几小节(半音)\n"
        "13,1,6,23.64,425.2,435.1,+0.4,-0.0,,\n"
        "14,1,6,25.64,425.2,420.3,-0.2,-0.1,比前面,-0.7\n"
        "14,1,6,26.89,425.2,422.7,-0.1,+0.0,比前面,-0.6\n"
        "15,1,7,27.50,477.2,475.9,-0.0,+0.1,回原调,\n", encoding="utf-8")       # 前面唱偏了、这里掉回来：是准的
    # 10-28：调突然变了的音和这一段自己比（扣掉附近三小节）：准；整段一起偏的那一下只扣唱稳。和旁边几小节比另存一列（虚线框、说明用）
    assert summary.accuracy(str(tmp_path)) == (4, 4)
    assert [g for _, g in summary.note_grades(str(tmp_path))] == ["ok", "ok", "ok", "ok"]
    assert score_edit.note_marks(str(tmp_path))["14-0"][0]["sdev"] == -0.7
    assert [m["slip"] for k in ("13-0", "14-0", "14-1") for m in score_edit.note_marks(str(tmp_path))[k]] == ["", "比前面", "比前面"]
    notes, _ = curve_data.notes_from_files(str(tmp_path))
    assert [n[9] for n in notes] == [0, 1, 1, 3]
    assert curve_data._grade(notes[3], None) == "ok"                                # 回原调：不标黄
    notes = notes[:3]
    packed = curve_data.pack(np.array([25.7]), np.array([420.3]), np.array([1.0]), notes)
    assert [n[9] for n in packed["notes"]] == [0, 1, 1] and [n[10] for n in packed["notes"]] == [None, -0.7, -0.6]
    n = packed["notes"][1]
    assert n[2] + n[7] - curve_data.slip_dev(n) == pytest.approx(n[2] + 0.5)          # 虚线框：照前面的调（高了 0.5）该唱的高度
    assert curve_data._grade(n, None) == "ok" and curve_data._grade(n, "off") == "off"    # 和这一段自己比 −0.1：不标
    assert curve_data._grade(packed["notes"][0], None) == "ok"
    # 曲线下面的小柱子（每小节整体偏高 / 偏低，和全曲的"1"比，两位小数）：第 13 小节高 0.40，第 14 小节低 0.15
    assert [(o[3], o[2]) for o in curve_data.bar_offsets(packed["notes"])] == [(13, 0.4), (14, -0.15)]


def test_off_note_threshold_and_short_notes(tmp_path):
    """偏音门槛 0.55（10-28 你定的：原来 0.5，0.45 也显示成 0.5、算偏音，学员甲反复版扣多了）；
    短于 0.15 秒的音不算（听不出高低，扣分没有价值）——音多长看 curve.json 里这个音的起止"""
    import json
    rows, notes, t = ["小节,第几遍,谱子上的音,开始时间(秒),偏差(半音),扣掉小节整体偏移后(半音)"], [], 0.0
    for bar in range(1, 7):
        for d in "1234":
            x = {(2, "2"): 0.5, (3, "2"): 0.55, (4, "2"): 0.9, (5, "3"): 1.2}.get((bar, d), 0.0)
            rows.append(f"{bar},1,{d},{t:.2f},{x:+.2f},{x:+.2f}")
            notes.append([t, t + (0.05 if (bar, d) == (4, "2") else 0.5), 60, bar, 1, d, x, x])
            t += 0.5
    (tmp_path / "notes.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (tmp_path / "curve.json").write_text(json.dumps({"notes": notes}), encoding="utf-8")
    pp = summary.pitch_points(str(tmp_path))
    # 第 2 小节 0.50 不算；第 3 小节 0.55 算；第 4 小节 0.9 只有 0.05 秒，不算；第 5 小节 1.2 算
    assert [i for i in pp["items"] if i[0] == "偏音"] == [("偏音", "第 3 小节：2 唱高了 0.55 个半音", 1), ("偏音", "第 5 小节：3 唱高了 1.20 个半音", 1)]
    assert pp["zhun"] == 98
    # 谱子、曲线上的颜色和扣分是同一批音（10-28 你定的：黄 ≥ 0.55；红 11-04 起 ≥ 1.10，原来 1.20；太短的、测量可疑的不标）
    g = {(r["小节"], r["谱子上的音"]): g for r, g in summary.note_grades(str(tmp_path))}
    assert (g[("2", "2")], g[("3", "2")], g[("4", "2")], g[("5", "3")], g[("1", "1")]) == ("ok", "off", "short", "bad", "ok")
    assert [summary.note_grade(x) for x in (0.549, 0.55, -1.09, 1.1, -1.25, None)] == ["ok", "off", "off", "bad", "bad", None]
    assert summary.accuracy(str(tmp_path)) == (24, 22)                              # 唱准 = 没标黄、红的音
    import score_edit
    marks = summary.grade_marks(score_edit.note_marks(str(tmp_path)), str(tmp_path))
    assert (marks["3-1"][0]["g"], marks["4-1"][0]["g"], marks["5-2"][0]["g"]) == ("off", "short", "bad")
    data = curve_data_grades(tmp_path)
    assert data["grades"][9] == "off" and data["grades"][13] == "short" and data["grades"][18] == "bad"
    # 报告第三节"音程有问题的音"：就是扣分的这两个音，两位小数
    md = "\n".join(summary.interval_md(str(tmp_path)))
    assert "偏到 0.55 个半音以上" in md and md.count("| 偏高 ") == 2 and "| 偏高 0.55 |" in md and "| 偏高 1.20 |" in md


def curve_data_grades(tmp_path):
    import json
    import curve_data
    return curve_data.attach_grades(json.load(open(tmp_path / "curve.json", encoding="utf-8")), str(tmp_path))


def test_no_scores_when_the_score_may_be_wrong(tmp_path):
    """谱子可能选错（10-28 你定的，app.score_doubt 记在 job.json）：结果页、PDF 不给分（一个"先不打分"的框，没有扣分明细），
    历史表、和以前比也不给分、不拿来比；写总评的模型收到"不要说分数"。分数本身照算（pitch_points），去掉标记就回来"""
    import json
    rows = ["小节,第几遍,谱子上的音,开始时间(秒),偏差(半音),扣掉小节整体偏移后(半音)"]
    for bar in range(1, 7):
        rows += [f"{bar},1,{d},{bar * 2 + i * 0.5:.2f},+0.00,{0.8 if (bar, d) == (3, '2') else 0:+.2f}" for i, d in enumerate("1234")]
    (tmp_path / "notes.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (tmp_path / "job.json").write_text(json.dumps({"score_doubt": "uncovered"}), encoding="utf-8")
    assert summary.score_doubt(str(tmp_path)) == "uncovered"
    assert summary.pitch_points(str(tmp_path))["zhun"] == 99 and summary.shown_points(str(tmp_path)) is None
    assert summary.tile_cards(str(tmp_path)) == [("分数", "先不打分", ["谱子可能选错了（见上面的提示），分数不准，先不给"], "warn")]
    assert summary.metrics(str(tmp_path))[0][:2] == ("提醒", "谱子可能选错")
    f = summary.facts(str(tmp_path))
    assert (f["zhun"], f["wen"], f["pct"], f["doubt"]) == (None, None, None, "uncovered")
    (tmp_path / "job.json").write_text(json.dumps({"score_doubt": ""}), encoding="utf-8")
    assert summary.shown_points(str(tmp_path))["zhun"] == 99 and summary.facts(str(tmp_path))["zhun"] == 99


def test_slip_bracket_says_it_once(tmp_path):
    """调突然变了（10-28 你定的）：第 11–13 小节唱高了、第 14 小节掉回来——错的是 11–13，不是 14。谱子、曲线上从第 11 到第 14 小节画一条括线，
    统一说一句（summary.slip_spans）；三种说法都能缩成括线上的短话，英文也翻得出来"""
    import i18n
    home = "第 11–13 小节唱高了约 0.5 个半音，第 14 小节一下子掉了约 0.7 个半音，掉过了头，之后几小节偏低约 0.3：第 13 小节的 6 唱 435 Hz，第 14 小节的 6 唱 420 Hz"
    (tmp_path / "report.md").write_text(f"## 一、跑调\n\n**调突然变了：** {home} ⚠️\n\n## 二、每小节\n", encoding="utf-8")
    assert summary.slip_spans(str(tmp_path)) == [(11, 14, None, "整体唱高了约 0.5，第 14 小节一下子掉了约 0.7，掉过了头")]
    # 10-28 起报告写明和谁比："第 14 小节起一下子比前两小节低了约 0.7"；括线、扣分都认
    new = home.replace("第 14 小节一下子掉了约", "第 14 小节起一下子比前两小节低了约")
    (tmp_path / "report.md").write_text(f"## 一、跑调\n\n**调突然变了：** {new} ⚠️\n\n## 二、每小节\n", encoding="utf-8")
    assert summary.slip_spans(str(tmp_path)) == [(11, 14, None, "整体唱高了约 0.5，第 14 小节起一下子比前两小节低了约 0.7，掉过了头")]
    assert summary.slip_bars(new) == (11, 14, None)
    assert summary.slip_label("第 14 小节起一下子比前面低了约 0.7 个半音：第 13 小节的 6 唱 435 Hz") == "从这里起一下子比前面低了约 0.7"
    assert summary.slip_label("第 4–5 小节（第2遍）一下子比前后低了约 1.3 个半音，第 6 小节又回来了") == "一下子比前后低了约 1.3，第 6 小节又回来了"
    i18n.LANG.set("en")
    try:
        assert i18n.tr("整体唱高了约 0.5，第 14 小节一下子掉了约 0.7，掉过了头") ==             "About 0.5 semitones high overall, then at bar 14 a sudden drop of about 0.7, overshooting"
        assert i18n.tr("从这里起一下子比前面低了约 0.7") == "From here suddenly about 0.7 semitones lower than before"
        assert i18n.tr("整体唱高了约 0.5，第 14 小节起一下子比前两小节低了约 0.7，掉过了头") == \
            "About 0.5 semitones high overall, then from bar 14 suddenly about 0.7 lower than the two bars before, overshooting"
        import report_en
        assert report_en.slip_en(new) == ("bars 11–13 were about 0.5 semitones high, then from bar 14 it was suddenly about 0.7 semitones lower "
                                          "than the two bars before, overshooting: the next bars were about 0.3 low: "
                                          "the 6 in bar 13 was sung at 435 Hz, the 6 in bar 14 at 420 Hz")
    finally:
        i18n.LANG.set("zh")


# ---------------------------------------------------------------- 颤音（analyze_singing.vibrato_fix，规则 C，10-30）
def test_vibrato_center_only_for_regular_vibrato():
    """宽、又有规律的颤音（每秒 5 次、上下摆约 3 个半音）按 RMVPE 的平均（中心）算；
    从下面滑上来的音（摆幅也大，但不来回摆）和窄的颤音照 pYIN 算（第 19 讲：会众摆幅大的音多是滑音）"""
    import sys

    import numpy as np
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import analyze_singing as A
    key, hop, dur = 60.0, 0.01, 1.0
    t = np.arange(int(dur / hop)) * hop
    hz = lambda st: A.midi_to_hz(key + st)                   # 谱上的音就是 "1"（rel = 0）
    vib = hz(0.3 + 1.5 * np.sin(2 * np.pi * 5 * t))          # 中心 +0.3，摆幅约 2.9
    slide = hz(np.where(t < 0.45, -6 + 13.3 * t, -0.5))      # 从低 6 个半音滑上来，稳在 −0.5
    narrow = hz(0.1 + 0.3 * np.sin(2 * np.pi * 5 * t))       # 窄颤音：摆幅约 0.6
    assert A.vib_regularity(A.hz_to_midi(vib[15:85])) > 0.6         # 0.7 秒的完美正弦约 0.71（错开一个周期，重叠的帧少了）
    assert A.vib_regularity(A.hz_to_midi(slide[15:85])) < A.VIB_REG
    f0 = np.concatenate([vib, slide, narrow])
    notes = [dict(bar=i + 1, pas=1, t=i * dur, t_end=(i + 1) * dur - A.GRID_T, rel=0.0, sung=key + pyin)
             for i, pyin in enumerate((1.0, -0.6, 0.1))]       # pYIN：颤音测高了（+1.0）
    fixed = A.vibrato_fix(notes, f0, key, hop)
    assert [f["bar"] for f in fixed] == [1]
    assert abs(notes[0]["sung"] - (key + 0.3)) < 0.1 and notes[0]["sung_pyin"] == key + 1.0
    assert notes[1]["sung"] == key - 0.6 and notes[2]["sung"] == key + 0.1


def test_sung_as_name_with_sharps_and_flats():
    """像唱成了哪个音（11-04 你定的）：按最近的半音；在音阶上的照唱名说，不在的唱高说"升"下面的音、唱低说"降"上面的音，写谱上的符号"""
    say = lambda label, dev: summary._rel_name(summary._label_rel(label) + dev, dev > 0)
    assert say("1", 1.15) == "♯1" and say("4", 1.15) == "♯4" and say("3", -1.18) == "♭3" and say("5", -1.23) == "♭5"
    assert say("低5", -1.15) == "低♭5" and say("高1", 1.1) == "高♯1" and say("1", 3.0) == "♯2"
    assert say("3", 1.0) == "4" and say("1", -1.11) == "低7" and say("7", 1.2) == "高1" and say("2", 2.1) == "3"
    assert say("2", 2.5) == "3"                                    # 正好在 3 和 4 中间：都在音阶上，取低的
    assert summary._label_rel("低#5") == -4 and summary._label_rel("b7") == 10 and summary._label_rel("升4") == 6   # notes.csv 写 #、b
    assert say("#4", 1.1) == "5" and say("b7", -1.2) == "6"


def test_curve_line_uses_rmvpe(tmp_path):
    """黑线用 RMVPE 画（11-04 你定的：只改图）：清唱的换；有伴奏的、没有 _rmvpe.npz 的照旧用 pYIN；只画唱的那一段（前后各 1 秒）、纵轴范围以外的不画"""
    import json
    import numpy as np
    import curve_data
    f0 = np.zeros(600)                                          # 6 秒，每 10 毫秒一个
    f0[100:200] = 261.63                                        # 1–2 秒唱 C4（MIDI 60）
    f0[220:300] = 293.66                                        # 2.2–3 秒唱 D4（62）
    f0[500:520] = 261.63                                        # 5 秒以后：唱完 1 秒以外，不画
    np.savez(tmp_path / "_rmvpe.npz", f0=f0, sig=0)
    (tmp_path / "job.json").write_text(json.dumps({"has_accomp": False}), encoding="utf-8")
    base = {"t": [1.0], "m": [59.9], "ylo": 55.0, "yhi": 66.0, "notes": [[1.0, 2.0, 60, 1, 1, "1"], [2.2, 3.0, 62, 1, 1, "2"]]}
    d = curve_data.use_rmvpe(dict(base), str(tmp_path))
    assert d["line"] == "rmvpe" and d["m"].count(None) == 1    # 两个音中间空了 0.2 秒：断开一次
    pts = [(t, m) for t, m in zip(d["t"], d["m"]) if m is not None]
    assert len(pts) == 180 and abs(pts[0][1] - 60) < 0.01 and abs(pts[-1][1] - 62) < 0.01 and max(t for t, _ in pts) < 3.0
    (tmp_path / "job.json").write_text(json.dumps({"has_accomp": True}), encoding="utf-8")
    assert curve_data.use_rmvpe(dict(base), str(tmp_path))["m"] == [59.9]      # 有伴奏：照旧
    (tmp_path / "_rmvpe.npz").unlink()
    (tmp_path / "job.json").write_text(json.dumps({"has_accomp": False}), encoding="utf-8")
    assert curve_data.use_rmvpe(dict(base), str(tmp_path))["m"] == [59.9]      # 没有 RMVPE：照旧


def test_speech_intro_is_skipped():
    """示范的原声（11-09）：开头报幕、念白（音高一直在滑），停一下（前奏）再唱（一个音一个音稳住）——歌声从唱的地方算起；
    一开头就唱的不跳；"说话"占了一大半的当没判出来"""
    import sys
    import numpy as np
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from analyze_singing import speech_intro_end
    t = np.arange(0, 60, 0.01)
    rng = np.random.default_rng(0)
    talk = 150 * 2 ** (4 * np.sin(2 * np.pi * 2.5 * t) / 12)                          # 一直在滑（说话的音高）
    sing = 262 * 2 ** (np.repeat(rng.integers(0, 8, len(t) // 50 + 1), 50)[:len(t)] / 12)   # 每 0.5 秒一个稳住的音
    f0 = np.where(t < 15, talk, np.where(t < 20, np.nan, sing))
    assert abs(speech_intro_end(t, f0) - 20.0) < 0.05
    assert speech_intro_end(t, np.where(t < 20, np.nan, sing)) is None              # 一开头就唱
    assert speech_intro_end(t, np.where(t < 45, talk, np.where(t < 48, np.nan, sing))) is None   # 说话占了一大半
