# -*- coding: utf-8 -*-
"""
端到端测试："下载示范音频"。真的从服务器下载（不模拟），检查文件内容和页面上的提示。
注意：这台电脑装了 IDM，要先在 IDM 里把网站加进"下列站点不要自动开始下载"，否则 IDM 会弹窗、
浏览器拿到空文件（手册第二篇 §7.3）。
"""
import os

import pytest

from conftest import DEMO_JID, RESULT_JID
from helpers import VOICE

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("jid, voice, head", [
    (RESULT_JID, "ai:clone", b"ID3"),     # MP3 文件开头是 "ID3"
    (RESULT_JID, "ai:fixed", b"ID3"),
    (RESULT_JID, "voice:female", b"RIFF"),        # WAV 文件开头是 "RIFF"
    (DEMO_JID, "ai:fixed", b"ID3"),
    (DEMO_JID, "piano", b"RIFF"),
])
def test_real_download(open_page, tmp_path, jid, voice, head):
    pg = open_page(jid)
    pg.select_option(VOICE, value=voice)
    pg.wait_for_timeout(200)
    with pg.expect_download(timeout=90000) as d:
        pg.click("button.pl-dl")
    f = tmp_path / d.value.suggested_filename           # tmp_path：pytest 给的临时文件夹，测完自动删
    d.value.save_as(f)
    assert os.path.getsize(f) > 100_000, "文件太小，可能是空的（被下载工具接管？）"
    assert open(f, "rb").read(4).startswith(head), "文件头不对，不是 MP3 / WAV"
    pg.wait_for_timeout(300)
    msg = pg.inner_text(".sv-dlmsg")
    assert msg.startswith("下载的是：") and "拍/分" in msg, msg


def test_download_taken_over_by_a_download_tool(open_page):
    """模拟 IDM 这类下载工具接管下载（浏览器拿到空的 204）：不存空文件，提示去它的窗口里下载。
    这是唯一一条模拟的测试——真实环境里不好造出这种情况"""
    pg = open_page(DEMO_JID)
    pg.route("**/demo/**", lambda route: route.fulfill(status=204, body=b""))
    pg.select_option(VOICE, value="ai:fixed")
    pg.click("button.pl-dl")
    pg.wait_for_timeout(1500)
    assert "下载工具" in pg.inner_text(".sv-dlmsg")


def test_message_cleared_when_voice_changes(open_page):
    """换了声音，上一次的"下载的是……"就不对了，要清掉"""
    pg = open_page(DEMO_JID)
    pg.select_option(VOICE, value="ai:fixed")
    with pg.expect_download(timeout=90000):
        pg.click("button.pl-dl")
    pg.wait_for_timeout(300)
    assert pg.locator(".sv-dlmsg").count() == 1
    pg.select_option(VOICE, value="voice:female")
    pg.wait_for_timeout(200)
    assert pg.locator(".sv-dlmsg").count() == 0
