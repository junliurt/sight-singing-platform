# -*- coding: utf-8 -*-
"""
测"声音本身"（10-22）：以前的播放测试只看进度条怎么走，示范声音变了调、唱错了音，测试发现不了。
现在把示范真的下载下来，交给网站自己的分析程序：示范是电脑按谱子唱的，应该被测出"几乎全唱准"。
每段要分析一遍（一两分钟），所以也标成 slow。
"""
import os

import pytest

from conftest import RESULT_JID
from helpers import VOICE
from synth import analyse, num

pytestmark = [pytest.mark.e2e, pytest.mark.slow]


@pytest.mark.parametrize("voice, at_least", [
    ("voice:female", 0.95),       # 电子人声：浏览器按谱子算出来的纯音，应该几乎全准
    ("ai:fixed", 0.85),    # 普通 AI 声音（DiffSinger）：人声有滑音、颤音，留一点余量
])
def test_demo_sings_in_tune(open_page, tmp_path, voice, at_least):
    pg = open_page(RESULT_JID)
    pg.select_option(VOICE, value=voice)
    pg.wait_for_timeout(200)
    with pg.expect_download(timeout=120000) as d:
        pg.click("button.pl-dl")
    f = str(tmp_path / ("demo" + os.path.splitext(d.value.suggested_filename)[1]))
    d.value.save_as(f)
    rows, _ = analyse(f, str(tmp_path / "out"))
    idev = [num(r["扣掉小节整体偏移后(半音)"]) for r in rows.values()]
    measured = [x for x in idev if x is not None]
    good = sum(abs(x) <= 0.7 for x in measured)
    assert len(measured) >= 0.9 * len(rows), f"只测到 {len(measured)}/{len(rows)} 个音的音高"
    assert good / len(measured) >= at_least, f"{voice} 示范只有 {good}/{len(measured)} 个音被测成唱准"
