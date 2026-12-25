# -*- coding: utf-8 -*-
"""
中英文切换（10-22）：网站原来只有中文。做法和常见的 gettext 一样——程序里照旧写中文，用 T("中文") 包起来；
当前请求是英文时，T 去对照表（i18n_en.py 的 EN）里找英文，找不到就还用中文（不会出错，只是没翻）。

当前语言怎么定（app.py 的中间件每个请求设一次，放在 contextvars 里，T 不用传参数）：
  1. cookie "lang"（右上角点"English / 中文"时写的，记十年）；
  2. 没有 cookie：看浏览器语言（Accept-Language 的第一个）。中文 → 中文；别的语言 → 英文；什么都没写 → 中文。

带变量的句子：T("交过 {n} 次", n=3)——中英文各自把 {n} 放在合适的位置。
JavaScript 里的文字：页面头上放 window.T（同样的规则），对照表是 i18n_en.py 的 JS_EN，只在英文页面上发给浏览器。
"""
import contextvars
import json
import re

from i18n_en import EN, JS_EN

LANG = contextvars.ContextVar("lang", default="zh")
COOKIE = "lang"
MISSING = set()          # 英文页面上要了、对照表里没有的句子（测试用：test_i18n.py 查它，有就是漏翻了）


def lang():
    return LANG.get()


def is_en():
    return LANG.get() == "en"


def T(s, /, **kw):
    """s 是中文原句。英文时换成对照表里的英文；有 kw 就把 {名字} 换成值。
    s 后面的 "/"：占位也可以叫 s（"已用 {s} 秒"），不和这个参数撞（10-23 识谱时的进度页因此报过 500）"""
    if LANG.get() == "en":
        t = EN.get(s)
        if t is None:
            if re.search(r"[一-鿿]", s):
                MISSING.add(s)
            t = s
    else:
        t = s
    if isinstance(t, tuple):                                  # 英文分单复数：("1 try", "{n} tries")，按 n 选
        t = t[0] if kw.get("n") == 1 else t[1]
    return t.format(**kw) if kw else t


def plural(n, one, many):
    """英文的单复数（中文不用）：plural(1, "time", "times") → "1 time" """
    return f"{n} {one if n == 1 else many}"


def pick(cookie, accept_language):
    """这个请求用哪种语言"""
    if cookie in ("zh", "en"):
        return cookie
    first = (accept_language or "").split(",")[0].strip().lower()
    if not first:
        return "zh"
    return "zh" if first.startswith("zh") else "en"


def quote_title(t):
    """歌名：中文用书名号《》，英文用引号（歌名本身不翻译）"""
    return f"“{t}”" if is_en() else f"《{t}》"


def js_head():
    """页面 <head> 里的一小段脚本：window.LANG、window.T（规则同上），英文时带上 JS 的对照表"""
    table = json.dumps(JS_EN, ensure_ascii=False).replace("</", "<\\/") if is_en() else "{}"
    return ("<script>window.LANG=" + json.dumps(lang()) + ";window.I18N=" + table + ";"
            "window.T=function(s,v){var t=(window.LANG==='en'&&window.I18N[s])||s;"
            "if(Array.isArray(t))t=(v&&+v.n===1)?t[0]:t[1];"            # 单复数（10-23）：和服务器上的 T 一样，n 是 1 用第一个
            "if(v)t=t.replace(/\\{(\\w+)\\}/g,function(m,k){return k in v?v[k]:m;});return t;};</script>")


def tr(s):
    """程序拼出来的句子（带数字、段落名，比如指标框里的"38 个音里有 35 个唱准了"）：
    先在对照表里找整句，找不到再试 i18n_en.PATTERNS 里的规则（正则 → 英文模板）；都不行原样返回"""
    if not s or LANG.get() != "en":
        return s
    if s in EN:
        return EN[s]
    from i18n_en import PATTERNS
    for rx, rep in PATTERNS:
        m = rx.fullmatch(s)
        if m:
            return rep(m) if callable(rep) else m.expand(rep)
    if re.search(r"[\u4e00-\u9fff]", s):
        MISSING.add(s)
    return s


def voice_text(s):
    """AI 示范声音的名字和出处（"普通 AI 声音 · 绮萱（女）"）：英文时换成英文（i18n_en.voice_en）"""
    if not s or LANG.get() != "en":
        return s
    from i18n_en import voice_en
    return voice_en(s)


def title_text(t):
    """歌名后面程序加的附注（"（女高音）""（第1–5小节）""（唱了一遍，没唱反复）"）：英文时翻；歌名本身不动"""
    if not t or LANG.get() != "en":
        return t
    from i18n_en import title_en
    return title_en(t)
