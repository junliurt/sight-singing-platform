# -*- coding: utf-8 -*-
"""端到端测试共用的小工具：读 / 改"谱子"那一块的下拉框、读进度条的时间。"""
import re

VOICE = "label[title='示范用什么声音唱'] select"          # 选声音的下拉框


def block_titles(pg):
    """播放控制分几块、每块叫什么：["我的录音", "示范"]"""
    return pg.eval_on_selector_all(".pl-block .pl-title", "es => es.map(e => e.innerText.trim())")


def labels(pg, block):
    """第 block 块（从 0 数）里各个下拉框 / 勾选框前面的文字，比如 ["速度", "唱谱 / 唱词", "先数一小节"]。
    选声音的下拉框前面没有文字，不算"""
    return pg.evaluate("""i => [...document.querySelectorAll('.pl-block')[i].querySelectorAll('.pl-bar > label')]
        .map(l => l.querySelector('select') ? (l.firstChild && l.firstChild.nodeType === 3 ? l.firstChild.textContent.trim() : '')
                                            : l.innerText.trim())
        .filter(t => t)""", block)


def _label_js(name, block):
    return f"""[...document.querySelectorAll('.pl-block')[{block}].querySelectorAll('.pl-bar > label')]
        .find(l => l.firstChild && l.firstChild.nodeType === 3 && l.firstChild.textContent.trim() === {name!r})"""


def selected_text(pg, name, block):
    """某个下拉框现在显示的文字，比如 selected_text(pg, "速度", 1) → "59 拍/分（我唱速度）" """
    return pg.evaluate(f"(() => {{ const s = ({_label_js(name, block)}).querySelector('select'); return s.options[s.selectedIndex].text; }})()")


def option_texts(pg, name, block):
    return pg.evaluate(f"[...({_label_js(name, block)}).querySelector('select').options].map(o => o.text)")


def is_disabled(pg, name, block):
    return pg.evaluate(f"({_label_js(name, block)}).querySelector('select').disabled")


def choose(pg, name, block, value):
    """改某个下拉框的值（和人在页面上选一样，会触发 Vue 的更新）"""
    pg.evaluate(f"""v => {{ const s = ({_label_js(name, block)}).querySelector('select');
        s.value = v; s.dispatchEvent(new Event('change')); }}""", value)
    pg.wait_for_timeout(250)


def play_time(pg):
    """进度条右边的时间换成秒："0:04 / 1:10" → 4。没在放（没有进度条）返回 None"""
    t = pg.evaluate("(() => { const s = document.querySelector('.pl-time'); return s ? s.innerText : null; })()")
    if not t:
        return None
    m = re.match(r"(\d+):(\d+)", t)
    return int(m.group(1)) * 60 + int(m.group(2))


def score_card_text(pg):
    """"谱子"这一块（含上面的两个说明框）的全部文字"""
    return pg.evaluate("[...document.querySelectorAll('.sv-fix')].map(e => e.innerText).join('\\n') + '\\n' + document.querySelector('#score-view').innerText")
