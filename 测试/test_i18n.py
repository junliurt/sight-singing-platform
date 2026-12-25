# -*- coding: utf-8 -*-
"""
中英文切换（10-22）的测试。两部分：
  - 单元测试（不连网，CI 里也跑）：语言怎么选、单复数、程序拼的句子、详细报告的翻译、AI 声音名字，
    以及**程序里每一个 T("中文") 在对照表里都有英文、占位 {n} 中英文一致**——改了中文句子忘了改对照表，这里会失败。
  - 端到端（e2e）：英文页面上不能漏出中文（歌名、歌词、用户自己写的内容除外）；右上角切换能来回切、回到原来那一页；
    浏览器是英文的第一次打开就是英文，中文的是中文。
"""
import ast
import json
import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(os.path.dirname(HERE), "网站")
CJK = re.compile(r"[一-鿿]")

import i18n          # noqa: E402  conftest.py 已经把 网站/ 放进 sys.path
import i18n_en       # noqa: E402
import report_en     # noqa: E402


@pytest.fixture
def en():
    """这个测试里当前语言是英文，测完换回中文"""
    i18n.LANG.set("en")
    yield
    i18n.LANG.set("zh")


# ---------------------------------------------------------------- 语言怎么选
@pytest.mark.parametrize("cookie, accept, want", [
    (None, "zh-CN,zh;q=0.9,en;q=0.8", "zh"),     # 中文浏览器
    (None, "en-US,en;q=0.9", "en"),              # 英文浏览器
    (None, "ja-JP,ja;q=0.9", "en"),              # 别的语言：英文
    (None, "", "zh"),                            # 什么都没写：中文
    ("zh", "en-US", "zh"),                       # 点过"中文"：不管浏览器
    ("en", "zh-CN", "en"),                       # 点过"English"
    ("xx", "en-US", "en"),                       # cookie 乱写的：当没有
])
def test_pick_language(cookie, accept, want):
    assert i18n.pick(cookie, accept) == want


def test_chinese_page_is_unchanged():
    """中文页面上 T 原样返回中文，带变量的照样填进去"""
    i18n.LANG.set("zh")
    assert i18n.T("我的历史") == "我的历史"
    assert i18n.T("第 {n} 次", n=3) == "第 3 次"


def test_english_and_plural(en):
    assert i18n.T("我的历史") == "My history"
    assert i18n.T("{n} 次", n=1) == "1 try"
    assert i18n.T("{n} 次", n=4) == "4 tries"


def test_placeholder_named_s(en):
    """占位叫 s（秒）也行：10-23 识谱进度页"已用 {s} 秒"报过 500（T 的第一个参数也叫 s）"""
    assert i18n.T("已用 {s} 秒", s=5) == "5 s so far"
    i18n.LANG.set("zh")
    assert i18n.T("已用 {m} 分 {s} 秒", m=1, s="05") == "已用 1 分 05 秒"


def test_missing_translation_falls_back_to_chinese(en):
    """对照表里没有的句子：显示中文（不报错），并记下来"""
    i18n.MISSING.clear()
    assert i18n.T("这句话对照表里没有") == "这句话对照表里没有"
    assert "这句话对照表里没有" in i18n.MISSING


# ---------------------------------------------------------------- 对照表和程序对得上
def _code_keys():
    """程序里所有 T("…") / tr("…") 的中文钥匙（Python 用语法树找；浏览器脚本用正则）"""
    keys = set()
    for f in ["app.py", "summary.py", "jianpu.py", "curve_data.py"]:
        tree = ast.parse(open(os.path.join(WEB, f), encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) in ("T", "tr") and node.args:
                a = node.args[0]
                for c in ([a] if isinstance(a, ast.Constant) else [a.body, a.orelse] if isinstance(a, ast.IfExp) else []):
                    if isinstance(c, ast.Constant) and isinstance(c.value, str) and CJK.search(c.value):
                        keys.add(c.value)
    rx = re.compile(r"""\bT\(\s*(?:[^'"()]*\?\s*)?(['"])((?:(?!\1).)*?)\1(?:\s*:\s*(['"])((?:(?!\3).)*?)\3)?""")
    for f in os.listdir(os.path.join(WEB, "static")):
        if f.endswith(".js"):
            for m in rx.finditer(open(os.path.join(WEB, "static", f), encoding="utf-8").read()):
                keys.update(k for k in (m.group(2), m.group(4)) if k and CJK.search(k) and not k.endswith(("的", "，", "比该唱的")))
    return keys


def test_every_key_in_the_code_has_english():
    missing = sorted(k for k in _code_keys() if k not in i18n_en.EN)
    assert not missing, f"{len(missing)} 句没有英文：{missing[:10]}"


def test_placeholders_match():
    """{n}、{song} 这些占位：中英文要一样，不然英文页面会报错或漏掉数字"""
    bad = []
    for zh, en_ in i18n_en.EN.items():
        for e in (en_ if isinstance(en_, tuple) else (en_,)):
            want = set(re.findall(r"\{(\w+)\}", zh))
            got = set(re.findall(r"\{(\w+)\}", e))
            if got - want or (want - got and not (isinstance(en_, tuple) and want - got <= {"n"})):
                bad.append(zh)
    assert not bad, bad[:10]


def test_no_chinese_in_english_values():
    left = [k for k, v in i18n_en.EN.items() for e in (v if isinstance(v, tuple) else (v,))
            if CJK.search(re.sub(r"e\.g\. 负责人|“[^”]*”", "", e))]
    assert not left, left[:10]


def test_browser_table_is_small_and_complete():
    """发给浏览器的那部分只有脚本用到的句子（英文页面每页都带着它）"""
    size = len(json.dumps(i18n_en.JS_EN, ensure_ascii=False).encode())
    assert size < 30_000, size
    for k in ("{n} 拍/分", "▶ 听示范", "下载示范音频", "正在上传，请稍候…"):
        assert k in i18n_en.JS_EN


# ---------------------------------------------------------------- 程序拼的句子、详细报告、声音名字
@pytest.mark.parametrize("zh, want", [
    ("38 个音里有 35 个唱准了", "35 of 38 notes in tune"),
    ("有一段唱偏了：反复第2遍整体唱高了一点", "One section drifted: Repeat, 2nd time was a little high overall"),
    ("速度：75 拍/分（谱上 90）", "Tempo: 75 BPM (score: 90)"),
    ("长短不太稳：长音平均只唱了77%的长度", "Note lengths uneven: long notes held only 77% of their length on average"),
    ("第 3 小节有不认识的音", "Bar 3 has a note that can't be read"),
])
def test_generated_sentences(en, zh, want):
    assert i18n.tr(zh) == want


def test_report_translation():
    md = ("- 录音长度：53.4 秒\n- 速度：约 **每分钟 75 拍**\n"
          "| 段落 | 整体偏移（半音） | 这一段的\"1\" |\n|---|---|---|\n| 反复第2遍 | -0.8 ⚠️ | 262 Hz（C4） |\n"
          "| 3.9s | 3 | 1 | 低6 | 偏高 0.9 | 309 Hz |\n"
          "**回到反复开头（第 9 小节）时：** 第二遍比第一遍 低了 0.0 个半音，回得很准 ✓\n"
          "| 十六分音符 | 93 | 1.02 | 0.93–1.07 |\n| 4 | 1 | 7̣ | 1 | 0.66 | 测不准 |")
    out = report_en.translate(md)
    assert not CJK.search(out), out
    assert "Recording length: 53.4 s" in out and "about **75 BPM**" in out
    assert "Repeat, 2nd time" in out and "262 Hz (C4)" in out
    assert "low 6" in out and "high 0.9" in out and "sixteenth note" in out and "unreliable" in out
    assert "back on pitch ✓" in out


def test_report_lines_seen_on_the_server():
    """10-22 从服务器 53 次结果里收集的固定句子都能翻（换了分析程序的句子，这里要跟着补）"""
    for zh in report_en.LINES:
        assert not CJK.search(report_en.translate(zh)), zh


@pytest.mark.parametrize("zh, want", [
    ("普通 AI 声音 · 绮萱（女）", "AI voice · Qixuan (female)"),
    ("普通 AI 声音 · Keiro（男，偏高）", "AI voice · Keiro (male, higher)"),
    ("克隆我自己的 AI 声音", "AI clone of my voice"),
    ("波音リツ · カノン · AI 合成", "Namine Ritsu · Canon · AI synthesis"),
])
def test_voice_names(zh, want):
    assert i18n_en.voice_en(zh) == want


def test_title_suffixes():
    """歌名后面程序加的附注翻成英文；歌名本身查不到原来英文名的不翻，有的用英文名（10-26：《盼望不熄》谱子上印着 ENDURING HOPE）"""
    assert i18n_en.title_en("到主前（女高音）（第1–8小节）") == "到主前 (soprano) (bars 1–8)"
    assert i18n_en.title_en("盼望不熄（女高音）（第1–8小节）") == "Enduring Hope (soprano) (bars 1–8)"
    assert i18n_en.title_en("404 我心快乐（唱了一遍，没唱反复）") == "404 我心快乐 (sung once, without the repeat)"


# ---------------------------------------------------------------- 端到端
ALLOWED = re.compile(r"练习曲一|快嘴练习|主是我的诗歌|耶稣给你平安|自动测试|切换到中文|中文|视唱练习")   # 歌名（耶稣给你平安：11-01 上线时测试身份分离过的歌）、测试身份的名字、切换按钮上的"中文"和它的提示（给看中文的人看，故意用中文）


@pytest.mark.e2e
@pytest.mark.parametrize("path", ["/", "/job/{RESULT}", "/job/{DEMO}", "/job/{RESULT}/edit", "/me", "/job/0000000000000000000000000000000z"])
def test_english_pages_have_no_chinese(browser, path):
    from conftest import SITE, RESULT_JID, DEMO_JID
    ctx = browser.new_context(viewport={"width": 1000, "height": 1000}, locale="en-US")
    ctx.add_cookies([{"name": "lang", "value": "en", "url": SITE}])
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(SITE + path.format(RESULT=RESULT_JID, DEMO=DEMO_JID), timeout=60000)
    pg.wait_for_timeout(1500)
    texts = pg.evaluate("""() => { const out = [], w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); let n;
      while ((n = w.nextNode())) { const el = n.parentElement; if (!el || ['SCRIPT', 'STYLE'].includes(el.tagName)) continue;
        if (el.closest('#score-view svg, #editor svg, option[value^="lib:"], select[name=library_song], #demolib option') || el.matches('.hist-song > h2')) continue;   // 歌名是数据，不翻（11-09：示范库下拉框、我的历史每首歌的标题）
        const t = n.textContent.trim(); if (t) out.push(t); }
      document.querySelectorAll('[title],[placeholder]').forEach(e => ['title', 'placeholder'].forEach(a => { const v = e.getAttribute(a); if (v) out.push(v); }));
      return out; }""")
    left = [t for t in texts if CJK.search(ALLOWED.sub("", re.sub(r'"[^"]*"', "", t)))]
    ctx.close()
    assert not errors, errors
    assert not left, left[:8]


@pytest.mark.e2e
def test_switch_language_and_back(browser):
    """右上角：中文页面上写"English"，点了变英文、还在同一页；再点"中文"变回来"""
    from conftest import SITE, RESULT_JID
    ctx = browser.new_context(locale="zh-CN")
    pg = ctx.new_page()
    pg.goto(f"{SITE}/job/{RESULT_JID}", timeout=60000)
    assert pg.inner_text(".top-lang") == "English" and pg.inner_text(".top-me") == "我的历史"
    pg.click(".top-lang")
    pg.wait_for_load_state()
    assert pg.url.endswith(RESULT_JID) and pg.inner_text(".top-me") == "My history" and pg.inner_text(".top-lang") == "中文"
    pg.goto(f"{SITE}/me")                                   # 记住了：别的页面也是英文
    assert pg.inner_text(".top-me") == "My history"
    pg.click(".top-lang")
    pg.wait_for_load_state()
    assert pg.inner_text(".top-me") == "我的历史"
    ctx.close()


@pytest.mark.e2e
@pytest.mark.parametrize("locale, want", [("en-US", "My history"), ("zh-CN", "我的历史")])
def test_first_visit_follows_browser_language(browser, locale, want):
    from conftest import SITE
    ctx = browser.new_context(locale=locale)
    pg = ctx.new_page()
    pg.goto(SITE + "/", timeout=60000)
    assert pg.inner_text(".top-me") == want
    ctx.close()
