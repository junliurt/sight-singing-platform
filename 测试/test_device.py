# -*- coding: utf-8 -*-
"""
设备编号（app.device_of）和"同一个微信"（app.wx_same）的单元测试，不用连网站。
10-26：学员甲同一部小米手机调了显示大小，网页读到的屏幕从 925×417 变成 889×400、915×412，成了三台设备，
微信又清了 cookie，昨晚 7 段录音就算成了"无名 935a"。安卓改按物理像素算屏幕，再加上微信编号（MMWEBID）认同一部手机。
"""
import json
import os
import tempfile

os.environ.setdefault("SINGING_DATA", tempfile.mkdtemp())   # import app 之前：别在本机网站文件夹里建 data
import app  # noqa: E402
import history  # noqa: E402
import pytest  # noqa: E402

UA_MI = ("Mozilla/5.0 (Linux; Android 16; 23113RKC6C Build/BP2A.250605.031.A3; wv) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Version/4.0 Chrome/143.0.7499.192 Mobile Safari/537.36 MMWEBID/8108 MicroMessenger/8.0.78.3180(0x28004EE1) WeChat/arm64")
UA_PC = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0"


def fp(sw, sh, dpr, ua=UA_MI, gpu="Adreno (TM) 740", touch=5):
    return json.dumps(dict(ua=ua, sw=sw, sh=sh, cd=24, dpr=dpr, tz="Asia/Shanghai", tzo=-480, hc=8, touch=touch,
                           gl=dict(renderer=gpu, vendor="Qualcomm"), canvas="c9318152", fonts=["Roboto", "Noto Sans CJK"]))


@pytest.fixture
def data(tmp_path, monkeypatch):
    """每个测试一个空的数据文件夹"""
    dev = tmp_path / "devices"
    monkeypatch.setattr(app, "DATA", str(tmp_path))
    monkeypatch.setattr(app, "JOBS", str(tmp_path / "jobs"))
    monkeypatch.setattr(app, "DEVICES", str(dev))
    monkeypatch.setattr(app, "PHYS_INDEX", str(dev / "_phys.json"))
    app._wx_cache[:] = [None, {}]
    (tmp_path / "jobs").mkdir()
    return tmp_path


def test_android_display_size_keeps_key(data):
    """同一部手机调显示大小：逻辑像素和缩放比例一起变，物理像素（1080×2400）不变，设备编号不变"""
    keys = {app.device_of(fp(w, h, d))["key"] for w, h, d in ((417, 925, 1080 / 417), (400, 889, 2.7), (412, 915, 2.625))}
    assert len(keys) == 1
    # 屏幕真不一样的手机（1440×3200）是另一台
    assert app.device_of(fp(412, 915, 3.5))["key"] not in keys


def test_desktop_key_unchanged(data):
    """电脑、iPhone 照旧按逻辑像素（浏览器缩放只改缩放比例，乘起来反而会变）"""
    d = app.device_of(fp(1920, 1080, 1.25, ua=UA_PC, gpu="ANGLE (Intel)", touch=0))
    assert d["key"] == d["key_v1"]
    assert d["key"] == app.device_of(fp(1920, 1080, 1.5, ua=UA_PC, gpu="ANGLE (Intel)", touch=0))["key"]


def test_old_android_upload_keeps_its_key(data):
    """以前上传时记下的设备（旧算法的编号）：调了显示大小再来，还是那个旧编号（_phys.json 第一次用时从以前的上传补上）"""
    old = app.device_of(fp(412, 915, 2.625))
    os.remove(app.PHYS_INDEX)                                # 当作改算法之前：还没有 _phys.json
    job = data / "jobs" / ("a" * 32)
    job.mkdir()
    keep = {k: old[k] for k in app.DEVICE_KEEP if k in old}
    keep["key"] = "0123456789abcdef"                         # 旧算法算的编号
    (job / "job.json").write_text(json.dumps(dict(device=keep)), encoding="utf-8")
    assert app.device_of(fp(400, 889, 2.7))["key"] == "0123456789abcdef"


def test_same_wechat_links_browsers(data):
    """同一个微信（手机型号、MMWEBID 一样）里的两个浏览器编号：设备编号不一样也连成一个人；型号不同不连"""
    a, b, c = "1" * 32, "2" * 32, "3" * 32
    app.note_device(a, dict(app.device_of(fp(412, 915, 2.625)), key="aaaaaaaaaaaaaaaa"))
    app.note_device(b, dict(app.device_of(fp(400, 889, 2.7)), key="bbbbbbbbbbbbbbbb"))
    other = app.device_of(fp(412, 915, 2.625, ua=UA_MI.replace("23113RKC6C", "24031PN0DC")))
    app.note_device(c, dict(other, key="cccccccccccccccc"))
    assert app.wx_same(a) == {b}
    assert b in app.device_linked(a) and a in app.device_linked(b)
    assert c not in app.device_linked(a)
    history.add_not_me(str(data), a, [b])                    # 管理员拆开过的不连
    assert b not in app.device_linked(a)
