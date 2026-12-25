# -*- coding: utf-8 -*-
"""
端到端测试整条流程（10-22）：建测试页.py 拿 AI 歌手（绮萱）唱的练习曲一，把第 3 小节第 2 个音调高 1 个半音、
第 20 小节整小节调低 1 个半音，在首页当录音上传。网站分析完，页面上的结果应该对得上这两处"已知的错误"。
这条测试一路穿过：首页上传 → 伴奏判断 → 排队 → 分析程序 → 写结果文件 → 网页读结果 → 浏览器里显示。
AI 歌手本身不是百分之百准、变调也有一点误差，所以判断留了余量（±0.35 个半音）。
"""
import json
import re
import urllib.request

import pytest

from conftest import OWN, SITE

NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(OWN is None, reason="还没建测试页：先跑 python 测试/建测试页.py")]


@pytest.fixture
def own(open_page):
    return open_page(OWN["jid"])


def marks(pg):
    """页面拿到的每个音的测量结果（window.SCORE_VIEW.marks）：{"小节-第几个有音高的音": [{pass_, dev, idev, ...}]}"""
    return pg.evaluate("window.SCORE_VIEW.marks")


def test_pitch_tile(own):
    """只放了一个唱错的音（第 20 小节整体偏，扣掉整体偏移后每个音都准），音准应该很高"""
    # 10-28 起是"音高"框里的唱准、唱稳两张卡片，大字是分数（"98 分"）
    big = own.locator(".tiles .half").filter(has_text="唱准").locator(".tv").inner_text()
    assert int(big.split()[0]) >= 90, big


def test_speed_is_found(own):
    """录音是 AI 示范按它自己的速度唱的（谱库里这首是 75 拍/分；别写死，从 AI 示范页读）"""
    with NO_PROXY.open(f"{SITE}/job/{OWN['demo_jid']}/svs", timeout=60) as r:
        sung = json.loads(r.read().decode("utf-8"))["bpm"]
    m = re.search(r"速度：(\d+) 拍/分", own.inner_text(".speed"))
    assert m and abs(int(m.group(1)) - sung) <= 3, (own.inner_text(".speed"), sung)


def test_the_wrong_note_is_found(own):
    """第 3 小节第 2 个音：调高了 1 个半音"""
    m = marks(own)["3-1"][0]
    assert m["idev"] == pytest.approx(1.0, abs=0.35), m


def test_the_whole_bar_shift_is_found(own):
    """第 20 小节整体调低 1 个半音：每个音偏差约 -1。10-26 起"附近的调"取这一小节和前后各一小节的中间值，
    只有一个小节低、前后都不低，附近的调还是 0，这几个音扣掉附近的调以后还是约 -1（算唱偏的音，和前后的音比低了，10-28 改测试）"""
    ms = marks(own)
    for k in range(4):
        m = ms[f"20-{k}"][0]
        assert m["dev"] == pytest.approx(-1.0, abs=0.35), (k, m)
        assert m["idev"] == pytest.approx(-1.0, abs=0.35), (k, m)


def test_other_notes_are_mostly_clean(own):
    """别的音（除了上面放进去的）九成以上扣掉整体偏移后在 0.5 个半音以内"""
    vals = [m["idev"] for k, ms in marks(own).items() if k != "3-1" for m in ms if m.get("idev") is not None]
    good = sum(abs(v) <= 0.5 for v in vals)
    assert good >= 0.9 * len(vals), f"只有 {good}/{len(vals)} 个音测得干净"


def test_home_button_label(browser, tmp_path):
    """首页大按钮的字只跟第 1 步"要做什么"走（11-01）：分析我唱的 = "开始分析"，AI 示范 = "生成 AI 示范"，分离 = "开始分离"。
    选没选谱子、录音都不变（10-23 你定的：以前按选没选录音换成"只要谱子，听 AI 唱"，不合理）。只看字，不提交"""
    ctx = browser.new_context(locale="zh-CN")
    pg = ctx.new_page()
    pg.goto(SITE + "/", timeout=60000)
    btn = pg.locator("#go-btn")
    assert btn.inner_text().strip() == "开始分析"
    pg.click("label.choice:has(input[value=__library__])")
    pg.select_option("select[name=library_song]", index=1)
    assert btn.inner_text().strip() == "开始分析"
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF" + bytes(40))                     # 只看按钮的字，内容无所谓
    pg.set_input_files("input[type=file][name=file]", str(wav))
    assert btn.inner_text().strip() == "开始分析"
    pg.click("label.choice:has(input[name=mode][value=demo])")
    assert btn.inner_text().strip() == "生成 AI 示范"
    if pg.locator("input[name=mode][value=separate]").count():   # 分离服务开着才有这张卡片
        pg.click("label.choice:has(input[name=mode][value=separate])")
        assert btn.inner_text().strip() == "开始分离"
    pg.click("label.choice:has(input[name=mode][value=analyze])")
    assert btn.inner_text().strip() == "开始分析"
    ctx.close()
