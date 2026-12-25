# -*- coding: utf-8 -*-
"""
端到端测试：总体评价上方的指标框（音准、节奏）。
规则（7.105、7.106，10-30 改成三档）：颜色只看大字——超过 95 分绿（ok）、85–95 分黄（warn）、不到 85 分红（bad）；别的问题写在第二行，前面加"⚠"，橙色。
"""
import re

import pytest

from conftest import RESULT_JID

pytestmark = pytest.mark.e2e


def _tiles(pg):
    """每一张卡片（10-28 起：音高框里唱准、唱稳两张，节奏框里长短准一张，别的框各一张）"""
    return pg.eval_on_selector_all(".tiles .half", """hs => hs.map(h => ({
        cls: h.className, name: (h.querySelector('.tl') || h.closest('.tile').querySelector('.tl')).innerText,
        big: h.querySelector('.tv').innerText,
        lines: [...h.querySelectorAll('.tn')].map(n => ({text: n.innerText, warn: n.classList.contains('tw')}))}))""")


def test_tile_colour_follows_the_big_number(open_page):
    """每张卡片的颜色只看自己的大字（10-28：唱准、唱稳各自上色）。10-30 起三档（summary.score_level）：超过 95 分绿（ok）、
    85–95 分黄（warn）、不到 85 分红（bad）；大字改成 <b>92</b><small>分</small>，数字和"分"之间不一定有空格"""
    pg = open_page(RESULT_JID)
    tiles = [t for t in _tiles(pg) if re.fullmatch(r"\d+\s*分", t["big"].strip())]
    assert {t["name"] for t in tiles} >= {"唱准", "唱稳", "长短准"}
    for t in tiles:
        v = int(re.match(r"\d+", t["big"].strip()).group(0))
        want = "ok" if v > 95 else "warn" if v >= 85 else "bad"
        assert want in t["cls"].split(), f"{t['name']} {v} 分应该是 {want}，实际 class={t['cls']}"


def test_warning_lines_start_with_sign_and_are_orange(open_page):
    """第二行以"⚠"开头的，要有橙色的样式（tw）；没有"⚠"的不能是橙色"""
    pg = open_page(RESULT_JID)
    for t in _tiles(pg):
        for line in t["lines"]:
            assert line["warn"] == line["text"].startswith("⚠"), f"{t['name']}：{line}"
