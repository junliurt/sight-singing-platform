# -*- coding: utf-8 -*-
"""
端到端测试：结果页、AI 示范页上"谱子"这一块（播放控制、说明文字、联动、唱谱 / 唱词）。
每个测试都打开线上网站的真实页面检查，所以叫"端到端"——从用户看到的页面一直测到服务器。
"""
import math
import re

import pytest

from conftest import DEMO_JID, RESULT_JID
from helpers import (VOICE, block_titles, choose, is_disabled, labels, option_texts, score_card_text,
                     selected_text)

pytestmark = pytest.mark.e2e          # 这个文件里的测试都标成 e2e


# ---------------------------------------------------------------- 两块：我的录音 / 示范（7.103）
def test_result_page_has_two_blocks(open_page):
    pg = open_page(RESULT_JID)
    assert block_titles(pg) == ["我的录音", "示范"]
    assert pg.locator(".pl-block2").count() == 1, "两块之间应该有虚线（第二块带 pl-block2）"


def test_demo_page_has_only_demo_block(open_page):
    """只传了谱子的 AI 示范页没有录音：只有"示范"一块，没有虚线"""
    pg = open_page(DEMO_JID)
    assert block_titles(pg) == ["示范"]
    assert pg.locator(".pl-block2").count() == 0


def test_labels(open_page):
    """控件的名字（7.104、7.106）：示范区里不再重复"示范"二字；AI 声音时"“1”的高度"也在（变灰，7.114）"""
    pg = open_page(RESULT_JID)
    pg.select_option(VOICE, value="ai:clone")
    assert labels(pg, 0) == ["倍速"]
    assert labels(pg, 1) == ["速度", "唱谱 / 唱词", "“1”的高度", "先数一小节"]
    assert pg.locator(".pl-block").nth(1).locator("label:has-text('“1”的高度') select").input_value() == "mine"   # AI 示范按我唱的"1"做的


def test_ai_voice_pitch_change(open_page):
    """AI 声音换"1"的高度（7.115）：只有谱子的页面上绮萱原来是女声的高度，换成"低一组"——
    第一次要服务器做（十几秒，测试页上做过一次以后就留着），做好了能下载、能放"""
    pg = open_page(DEMO_JID)
    pg.select_option(VOICE, value="ai:fixed")
    one = pg.locator(".pl-block").last.locator("label:has-text('“1”的高度') select")
    assert one.is_enabled()
    target = "low" if one.input_value() != "low" else "high"
    one.select_option(target)
    pg.wait_for_function("() => !document.querySelector('button.pl-dl').disabled", timeout=180000)
    label = one.locator("option:checked").inner_text().split(" · ")[0].lstrip("★ ")
    assert label.split("（")[0] in pg.locator(".sv-demotips").inner_text()


def test_buttons(open_page):
    pg = open_page(RESULT_JID)
    assert pg.locator(".pl-block").nth(0).locator("button.pl-btn").first.inner_text().strip() == "▶ 听我唱"
    assert pg.locator(".pl-block").nth(1).locator("button.pl-btn").first.inner_text().strip() == "▶ 听示范"
    assert pg.locator("button.pl-dl").inner_text().strip() == "下载示范音频"


# ---------------------------------------------------------------- 说法统一用"我"（7.104）
@pytest.mark.parametrize("jid", [RESULT_JID, DEMO_JID])
def test_no_you_in_score_card(open_page, jid):
    """按钮叫"听我唱""我的录音"，这一块里说用户自己的东西就不能再用"你" """
    pg = open_page(jid)
    for v in ("ai:clone", "ai:fixed", "voice:female", "voice:male"):
        if pg.locator(f"{VOICE} option[value='{v}']").count():
            pg.select_option(VOICE, value=v)
            pg.wait_for_timeout(200)
            assert "你" not in score_card_text(pg), f"选 {v} 时，谱子这一块里出现了'你'"


# ---------------------------------------------------------------- 示范说明跟着下拉框变（7.99）
@pytest.mark.parametrize("voice, must_have, must_not", [
    ("ai:clone", ["克隆我自己的声音", "我唱的“1”", "Hz", "MP3"], []),
    ("ai:fixed", ["我唱的“1”", "Hz", "MP3"], ["克隆", "用我的录音"]),     # 普通 AI 声音不能说"只用我的录音"；"1"的高度写 Hz（7.130）
    ("voice:female", ["电子人声（女）", "WAV"], ["MP3"]),
    ("voice:male", ["电子人声（男）", "WAV"], ["MP3"]),
    ("piano", ["钢琴", "WAV"], ["MP3"]),
])
def test_demo_tip_follows_voice(open_page, voice, must_have, must_not):
    pg = open_page(RESULT_JID)
    pg.select_option(VOICE, value=voice)
    pg.wait_for_timeout(200)
    tip = pg.inner_text(".sv-tip1")
    for w in must_have:
        assert w in tip, f"选 {voice} 时说明里应该有「{w}」：{tip}"
    for w in must_not:
        assert w not in tip, f"选 {voice} 时说明里不该有「{w}」：{tip}"


def test_demo_page_tip_says_score_key(open_page):
    """AI 示范页没有"我唱的 1"，按谱上的调；说明里写绝对音高和 Hz（7.130）"""
    pg = open_page(DEMO_JID)
    pg.select_option(VOICE, value="ai:fixed")
    pg.wait_for_timeout(200)
    tip = pg.inner_text(".sv-tip1")
    assert "1=" in tip and "Hz" in tip and "我唱的" not in tip


# ---------------------------------------------------------------- 速度写"拍/分"；倍速和示范速度联动（7.102、7.104）
def test_speed_options_use_beats_per_minute(open_page):
    pg = open_page(RESULT_JID)
    for t in option_texts(pg, "速度", 1):
        assert re.match(r"^\d+ 拍/分", t), f"速度选项应该写成「N 拍/分」：{t}"
    assert "（我唱速度）" in selected_text(pg, "速度", 1), "默认用我唱的速度"


def js_round(x):
    """和网站（JavaScript 的 Math.round）一样的四舍五入：88.5 → 89。
    不能用 Python 的 round()：它对正好 .5 的数往偶数靠（"银行家舍入"），round(88.5) 是 88——10-22 这条测试就因此失败过"""
    return math.floor(x + 0.5)


def test_rate_and_speed_are_linked(open_page):
    """倍速选 0.5 → 示范速度也变成一半；回到原速 → 回到原来的数（不因四舍五入越变越偏）"""
    pg = open_page(RESULT_JID)
    before = selected_text(pg, "速度", 1)
    sung = int(re.match(r"(\d+)", before).group(1))
    choose(pg, "倍速", 0, "0.5")
    assert selected_text(pg, "速度", 1) == f"{js_round(sung * 0.5)} 拍/分（我唱速度的 0.5 倍）"
    choose(pg, "倍速", 0, "1.5")
    assert selected_text(pg, "速度", 1).startswith(f"{js_round(sung * 1.5)} 拍/分")
    choose(pg, "倍速", 0, "1")
    assert selected_text(pg, "速度", 1) == before


# ---------------------------------------------------------------- 唱谱 / 唱词（7.101、7.104）
def test_lyrics_choice_greyed_when_score_has_no_lyrics(open_page):
    """快嘴练习没有歌词：选项变灰，写明原因，不藏起来"""
    pg = open_page(RESULT_JID)
    pg.select_option(VOICE, value="ai:clone")
    pg.wait_for_timeout(200)
    assert is_disabled(pg, "唱谱 / 唱词", 1)
    assert selected_text(pg, "唱谱 / 唱词", 1) == "唱谱（这份谱子没有歌词）"


def test_lyrics_choice_on_score_with_lyrics(open_page):
    pg = open_page(DEMO_JID)
    pg.select_option(VOICE, value="ai:fixed")
    pg.wait_for_timeout(200)
    assert not is_disabled(pg, "唱谱 / 唱词", 0)
    assert option_texts(pg, "唱谱 / 唱词", 0) == ["唱词", "唱谱（哆来咪）"]


def test_voice_that_only_sings_solfege(open_page):
    """波音リツ只唱 do re mi：谱子有歌词也选不了唱词"""
    pg = open_page(DEMO_JID)
    if not pg.locator(f"{VOICE} option[value='ai:ritsu']").count():
        pytest.skip("这一页没有波音リツ")
    pg.select_option(VOICE, value="ai:ritsu")
    pg.wait_for_timeout(200)
    assert selected_text(pg, "唱谱 / 唱词", 0) == "唱谱（这个声音只会唱谱）"


def test_electronic_voice_has_no_lyrics_choice(open_page):
    """电子人声、钢琴不唱字：没有"唱谱 / 唱词"，换成"'1'的高度" """
    pg = open_page(RESULT_JID)
    pg.select_option(VOICE, value="voice:female")
    pg.wait_for_timeout(200)
    names = labels(pg, 1)
    assert "唱谱 / 唱词" not in names and "“1”的高度" in names


def test_any_semitone_pitch(open_page):
    """"1"的高度每个半音都能选（7.120）：只有谱子的页面上有 2 个默认 + 28 个"其他高度"；
    绮萱选"比谱上低 2 个半音"（测试页上做过就留着），示范说明写着这个高度、能下载"""
    pg = open_page(DEMO_JID)
    pg.select_option(VOICE, value="ai:fixed")
    one = pg.locator(".pl-block").last.locator("label:has(option[value=d2]) select")
    assert one.locator("option").count() == 30
    one.select_option("d2")
    pg.wait_for_function("() => !document.querySelector('button.pl-dl').disabled", timeout=180000)
    short = one.locator("option:checked").inner_text().lstrip("★ ").split("（")[0]     # 1=D4（7.134 起标签写绝对音高）
    assert short.startswith("1=") and short in pg.locator(".sv-demotips").inner_text()


def test_more_voice_made_when_chosen(open_page):
    """"更多普通 AI 声音"一开始不做，选到才做（7.121）：选了以后要么已经有（以前做过），要么出进度条，做好了能下载"""
    pg = open_page(DEMO_JID)
    ids = [v for v in pg.locator(VOICE + " option").evaluate_all("os => os.map(o => o.value)") if v.startswith("ai:")]
    assert len(ids) >= 5, ids
    pg.select_option(VOICE, value="ai:jiangke")
    pg.wait_for_timeout(1500)
    if not pg.locator("button.pl-dl").is_enabled():
        assert pg.locator(".sv-prog").count() == 1 and "正在做" in pg.locator(".sv-demotips").inner_text()
    pg.wait_for_function("() => !document.querySelector('button.pl-dl').disabled", timeout=180000)
    assert "姜柯" in pg.locator(".sv-demotips").inner_text()


def test_pitch_is_shared_by_all_voices(open_page):
    """"1"的高度是整首歌的一个设置（7.130）：钢琴上选了"低一组"，换到 AI 声音还是"低一组"；再换回钢琴也不变；标签写绝对音高和 Hz"""
    pg = open_page(DEMO_JID)
    one = lambda: pg.locator(".pl-block").last.locator("label:has-text('“1”的高度') select")
    pg.select_option(VOICE, value="piano")
    one().select_option("low")
    pg.select_option(VOICE, value="ai:fixed")
    assert one().input_value() == "low"
    pg.select_option(VOICE, value="piano")
    assert one().input_value() == "low"
    txt = one().locator("option:checked").inner_text()
    assert "Hz" in txt and "旋律" in txt



def test_comfortable_pitches_on_top(open_page):
    """"1"的高度下拉框（7.134）：最上面一组是"合适的高度"，第一项带 ★、是默认选中的；一共 30 项不重复；选男声时上面那组换成男声的"""
    pg = open_page(DEMO_JID)
    one = pg.locator(".pl-block").last.locator("label:has-text('“1”的高度') select")
    groups = one.locator("optgroup").evaluate_all("gs => gs.map(g => g.label)")
    assert groups[0].startswith("合适的高度"), groups
    first = one.locator("optgroup").first.locator("option").first
    assert first.inner_text().startswith("★") and one.input_value() == first.get_attribute("value")
    vals = one.locator("option").evaluate_all("os => os.map(o => o.value)")
    assert len(vals) == len(set(vals)) == 30
    pg.select_option(VOICE, value="ai:liam")
    assert one.locator("optgroup").evaluate_all("gs => gs.map(g => g.label)")[0] == "合适的高度（男声）"
