# -*- coding: utf-8 -*-
"""
模拟手机（10-22）：原来只把窗口调成 390 像素宽截图。现在用 iPhone 的屏幕、触摸、浏览器标识（User-Agent）打开，
再模拟微信里的浏览器。注意：这仍是电脑上的 Edge 在"假装"手机，真手机上的微信、Safari 最好还要手工过一遍。
"""
import pytest

from conftest import DEMO_JID, RESULT_JID, SITE
from helpers import VOICE

pytestmark = pytest.mark.e2e

IPHONE = dict(width=390, height=844, device_scale_factor=3, is_mobile=True, has_touch=True,
              user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 "
                         "(KHTML, like Gecko) Version/18.6 Mobile/15E148 Safari/604.1")
WECHAT = dict(IPHONE, user_agent=IPHONE["user_agent"] + " MicroMessenger/8.0.50(0x1800322d) NetType/WIFI Language/zh_CN")


def no_sideways_scroll(pg):
    """手机上页面不能左右滚动（有东西超出屏幕宽度时就会）"""
    return pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


@pytest.mark.parametrize("jid", [RESULT_JID, DEMO_JID])
def test_result_page_fits_the_phone(open_page, jid):
    pg = open_page(jid, **IPHONE)
    assert no_sideways_scroll(pg)


def test_home_page_fits_the_phone(browser):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="zh-CN",
                              **{k: v for k, v in IPHONE.items() if k not in ("width", "height")})
    pg = ctx.new_page()
    pg.goto(SITE + "/", timeout=60000)
    pg.wait_for_selector("#mainform")
    assert no_sideways_scroll(pg)
    ctx.close()


def test_tap_to_play(open_page):
    """用手指点（tap，不是鼠标 click）"听示范"，能放"""
    pg = open_page(RESULT_JID, **IPHONE)
    pg.select_option(VOICE, value="voice:female")
    pg.tap("button.pl-btn:has-text('听示范')")
    pg.wait_for_timeout(800)
    assert pg.locator("button.pl-btn:has-text('停止')").count() == 1


def test_wechat_says_open_in_browser(open_page):
    """微信里不能下载文件：点"下载示范音频"要提示"在浏览器打开" """
    pg = open_page(RESULT_JID, **WECHAT)
    pg.tap("button.pl-dl")
    pg.wait_for_timeout(300)
    assert "微信里不能下载文件" in pg.inner_text(".sv-dlmsg")
