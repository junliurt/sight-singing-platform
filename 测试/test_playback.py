# -*- coding: utf-8 -*-
"""
端到端测试：真的放声音，看进度条怎么走。
放声音的测试要等真实时间（几秒），所以判断时留了余量：4 秒原速应该走 3–5 秒，不要求正好 4。
"""
import pytest

from conftest import DEMO_JID, RESULT_JID
from helpers import VOICE, choose, play_time

pytestmark = pytest.mark.e2e


def _play(pg, button):
    pg.click(f"button.pl-btn:has-text('{button}')")
    pg.wait_for_timeout(600)


def test_change_rate_while_recording_plays(open_page):
    """放我的录音时改倍速，马上生效、不停下来（7.106）"""
    pg = open_page(RESULT_JID)
    _play(pg, "听我唱")
    t0 = play_time(pg)
    pg.wait_for_timeout(4000)
    t1 = play_time(pg)
    assert 3 <= t1 - t0 <= 5, f"原速放 4 秒，进度应该走约 4 秒，实际 {t1 - t0} 秒"
    choose(pg, "倍速", 0, "0.5")
    pg.wait_for_timeout(4000)
    t2 = play_time(pg)
    assert 1 <= t2 - t1 <= 3, f"改成 0.5 倍后放 4 秒，进度应该只走约 2 秒，实际 {t2 - t1} 秒"
    assert pg.locator("button.pl-btn:has-text('停止')").count(), "改倍速时录音不该停下来"


def test_progress_bar_is_in_the_right_block(open_page):
    """放录音时进度条在"我的录音"块里，放示范时在"示范"块里（7.103）"""
    pg = open_page(RESULT_JID)
    _play(pg, "听我唱")
    pg.locator(".pl-block").nth(0).locator(".pl-seek").wait_for(timeout=15000)   # 录音载入后才有进度条（网慢时要一两秒）
    pg.click("button.pl-btn:has-text('停止')")
    pg.uncheck("text=先数一小节")
    pg.select_option(VOICE, value="ai:fixed")
    _play(pg, "听示范")
    pg.locator(".pl-block").nth(1).locator(".pl-seek").wait_for(timeout=15000)
    assert pg.locator(".pl-block").nth(0).locator(".pl-seek").count() == 0


def test_skip_buttons_work_for_ai_demo(open_page):
    """放 AI 示范时 "+10 秒""−10 秒" 要管用（7.98 修过：原来点了没反应）"""
    pg = open_page(RESULT_JID)
    pg.uncheck("text=先数一小节")
    pg.select_option(VOICE, value="ai:fixed")
    _play(pg, "听示范")
    pg.wait_for_timeout(1500)
    t0 = play_time(pg)
    pg.click("text=+10 秒")
    pg.wait_for_timeout(500)
    t1 = play_time(pg)
    assert 9 <= t1 - t0 <= 12, f"+10 秒：{t0} → {t1}"
    pg.click("text=−10 秒")
    pg.wait_for_timeout(500)
    t2 = play_time(pg)
    assert -12 <= t2 - t1 <= -8, f"−10 秒：{t1} → {t2}"


def test_change_speed_while_ai_demo_plays(open_page):
    """放 AI 示范时改速度，马上生效，"正在播放"里的拍数跟着改（7.106）"""
    pg = open_page(RESULT_JID)
    pg.uncheck("text=先数一小节")
    pg.select_option(VOICE, value="ai:fixed")
    _play(pg, "听示范")
    pg.wait_for_timeout(1500)
    choose(pg, "速度", 1, "50")
    assert "50 拍/分" in pg.locator(".pl-block2 .pl-now").inner_text()
    assert pg.locator("button.pl-btn:has-text('停止')").count()


def _hl(pg):
    """正在唱的那个音的浅蓝框在哪（第几个小节的 svg、横坐标）；没有返回 None"""
    return pg.evaluate("""(() => { const r = document.querySelector('rect[fill="#d0ebff"]'); if (!r) return null;
        const svgs = [...document.querySelectorAll('svg')]; return [svgs.indexOf(r.ownerSVGElement), r.getAttribute('x')]; })()""")


def test_pause_and_resume(open_page):
    """所有的播放都能暂停、继续（7.116）：我的录音、AI 示范（先数一小节时就暂停）、电子人声"""
    pg = open_page(RESULT_JID)
    # 我的录音
    _play(pg, "听我唱")
    pg.wait_for_timeout(2000)
    pg.click("button.pl-pause")
    t1 = play_time(pg)
    pg.wait_for_timeout(2500)
    assert play_time(pg) == t1, "暂停了，进度不该再走"
    assert pg.locator("button.pl-pause").inner_text().strip() == "▶ 继续"
    pg.click("button.pl-pause")
    pg.wait_for_timeout(2500)
    assert play_time(pg) >= t1 + 1, "继续以后进度应该接着走"
    pg.click("button.pl-btn:has-text('停止')")
    # AI 示范：先数一小节的时候就暂停，继续以后直接放
    pg.select_option(VOICE, value="ai:clone")
    pg.check("text=先数一小节")
    pg.click("button.pl-btn:has-text('听示范')")
    pg.wait_for_timeout(300)
    pg.click("button.pl-pause")
    t1 = play_time(pg)
    pg.wait_for_timeout(4000)
    assert play_time(pg) == t1, "数拍子时暂停了，AI 示范不该自己开始"
    pg.click("button.pl-pause")
    pg.wait_for_timeout(1500)
    t2 = play_time(pg)
    pg.wait_for_timeout(2500)
    assert play_time(pg) >= t2 + 1, "继续以后 AI 示范应该开始放"
    pg.click("button.pl-btn:has-text('停止')")
    # 电子人声：浅蓝框停在同一个音上
    pg.select_option(VOICE, value="voice:female")
    pg.uncheck("text=先数一小节")
    pg.click("button.pl-btn:has-text('听示范')")
    pg.wait_for_timeout(2500)
    pg.click("button.pl-pause")
    h = _hl(pg)
    pg.wait_for_timeout(2500)
    assert h and _hl(pg) == h, "暂停了，正在唱的音不该往前走"
    pg.click("button.pl-pause")
    pg.wait_for_timeout(2500)
    assert _hl(pg) != h, "继续以后应该接着往下唱"


def _advances_past(pg, t, wait=15000):
    """等进度走过 t 秒（新的 MP3 要先下载，网慢的时候要等一会儿）；走过了返回 True"""
    for _ in range(wait // 500):
        if (play_time(pg) or 0) >= t:
            return True
        pg.wait_for_timeout(500)
    return False


def test_switch_voice_while_playing(open_page):
    """放示范时换声音马上生效（7.118）：AI 声音之间接着同一秒放；暂停着换，还是暂停着；换到电子人声从正在唱的小节接着放。
    只用一开始就做好的绮萱、Liam（别的声音选到才做，7.121）。"1"的高度整首歌共用（7.130）：先选"低一组"——Liam 本来就是这个高度，
    绮萱的低一组在测试页上做过了，两边都有现成的，换声音才接得上"""
    pg = open_page(DEMO_JID)
    pg.select_option(VOICE, value="ai:fixed")
    pg.locator(".pl-block").last.locator("label:has-text('“1”的高度') select").select_option("low")
    pg.wait_for_function("() => !document.querySelector('button.pl-dl').disabled", timeout=180000)
    pg.uncheck("text=先数一小节")
    pg.click("button.pl-btn:has-text('听示范')")
    pg.wait_for_timeout(4000)
    t1 = play_time(pg)
    pg.select_option(VOICE, value="ai:liam")
    assert pg.locator("button.pl-btn:has-text('停止')").count(), "换声音不该停下来"
    assert "Liam" in pg.locator(".pl-now").inner_text()
    assert _advances_past(pg, t1 + 1), f"应该接着放（换之前 {t1} 秒，换之后 {play_time(pg)} 秒）"
    assert play_time(pg) < t1 + 20, "应该接着同一秒放，不是跳到别处"
    # 暂停着换：还是暂停，继续以后用新的声音接着放
    pg.click("button.pl-pause")
    t3 = play_time(pg)
    pg.select_option(VOICE, value="ai:fixed")
    pg.wait_for_timeout(2000)
    assert pg.locator("button.pl-pause").inner_text().strip() == "▶ 继续" and play_time(pg) == t3
    pg.click("button.pl-pause")
    assert _advances_past(pg, t3 + 1) and "绮萱" in pg.locator(".pl-now").inner_text()
    # 换到电子人声：不从头开始
    h = _hl(pg)
    pg.select_option(VOICE, value="voice:female")
    pg.wait_for_timeout(1500)
    assert pg.locator("button.pl-btn:has-text('停止')").count()
    h2 = _hl(pg)
    assert h2 and h2[0] >= h[0], f"应该从正在唱的小节接着放（换之前 {h}，换之后 {h2}）"
