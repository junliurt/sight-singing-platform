# -*- coding: utf-8 -*-
"""
pytest 的"预制场景"（fixture）：每个测试要用的浏览器、页面在这里准备好，测试函数只要在参数里写上名字就能用。
pytest 会自动读这个文件（文件名必须叫 conftest.py），不用 import。

要测的网站、用哪两页，可以用环境变量改（换了测试页时不用改代码）：
  SING_SITE        网站地址，默认 http://127.0.0.1:8090
  SING_RESULT_JID  一页"有录音"的分析结果。默认用 测试/测试页.json 里的测试专用页（建测试页.py 上传合成演唱建的，
                   练习曲一，有克隆声音和 AI 示范，谱子没有歌词）；还没建的话用负责人的一次练习
  SING_DEMO_JID    一页"只传了谱子"的 AI 示范页（默认：测试时建的《主是我的诗歌》，有歌词）
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "网站"))     # 单元测试要 import 网站的代码（jianpu、history……）

SITE = os.environ.get("SING_SITE", "http://127.0.0.1:8090")
_INFO = os.path.join(HERE, "测试页.json")
OWN = json.load(open(_INFO, encoding="utf-8")) if os.path.exists(_INFO) else None     # 测试专用页（没有就是 None）
RESULT_JID = os.environ.get("SING_RESULT_JID") or (OWN or {}).get("jid") or "dcd59bf5…"
DEMO_JID = os.environ.get("SING_DEMO_JID", "4cd4b339…")


def pytest_collection_modifyitems(config, items):
    """识谱回归（标 ocr）占服务器显卡，只有命令里明确写了 -m ocr 才跑。
    以前靠 pytest.ini 里的 -m "not ocr"，可命令行再写一个 -m（比如 -m "not slow"）就把它顶掉了，10-22 因此误跑过一次"""
    expr = config.getoption("markexpr") or ""
    if "ocr" in expr.replace("not ocr", ""):
        return
    skip = pytest.mark.skip(reason="识谱回归占服务器显卡，要跑请用 -m ocr")
    for item in items:
        if "ocr" in item.keywords:
            item.add_marker(skip)


TEST_SID = "7e57c0de…"   # 自动测试用的浏览器编号（固定，见 browser）


@pytest.fixture(scope="session")
def browser():
    """整轮测试只开一次浏览器（开浏览器要一两秒，每个测试都开太慢）。
    channel="msedge"：用电脑上装的 Edge；headless：不显示窗口；
    --no-proxy-server：不走这台电脑的代理（代理会干扰测试，见手册第二篇 §7）；
    --autoplay-policy：允许不点鼠标就放声音（测播放要用）"""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True,
                              args=["--no-proxy-server", "--autoplay-policy=no-user-gesture-required"])
        # 每个测试开的浏览器都带同一个编号（sid），再加 viakey（网站就不登记设备）（10-23）：
        # 以前每开一个就是一个新浏览器，网站上多一条记录，跑了几天攒了 700 多条，管理员页分人慢到 504
        new_context = b.new_context

        def _new_context(*a, **kw):
            ctx = new_context(*a, **kw)
            ctx.add_cookies([{"name": "sid", "value": TEST_SID, "url": SITE}, {"name": "viakey", "value": "1", "url": SITE}])
            return ctx
        b.new_context = _new_context
        yield b
        b.close()


@pytest.fixture
def open_page(browser):
    """打开网站上的一页结果，等谱子画出来再交给测试。用法：pg = open_page(RESULT_JID)。
    每页单独一个"浏览器环境"（context），互不影响；页面上的 JavaScript 报错收集在 errors 里，
    测试结束时检查——页面报错就算测试失败，哪怕要检查的那几项都对"""
    opened = []

    def _open(jid, width=1000, height=1000, **ctx_args):
        """ctx_args：浏览器环境的其他设置，比如模拟手机的 is_mobile、has_touch、user_agent（test_mobile.py）"""
        ctx_args.setdefault("locale", "zh-CN")                # 网站按浏览器语言选中英文（10-22）：这些测试查的是中文页面
        ctx = browser.new_context(viewport={"width": width, "height": height}, accept_downloads=True, **ctx_args)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"{SITE}/job/{jid}", timeout=60000)
        pg.wait_for_selector("#score-view svg", timeout=30000)
        pg.wait_for_timeout(800)                              # 等 Vue 把控件都画好
        opened.append((pg, errors))
        return pg

    yield _open
    problems = [e for _, errs in opened for e in errs]
    for pg, _ in opened:
        pg.context.close()
    assert not problems, f"页面上有 JavaScript 报错：{problems}"
