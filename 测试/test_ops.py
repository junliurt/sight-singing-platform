# -*- coding: utf-8 -*-
"""网站自己的"运维"（10-30，第 21 讲的五条改进），不用连网站：
算过的分数文件没变就不重算（derived）、失败了自动再试一次（retry_later）、管理员页顶上的提醒（admin_alerts）、
几份文件一起改要么全成要么全退回（txn.files）"""
import collections
import json
import os
import tempfile

os.environ.setdefault("SINGING_DATA", tempfile.mkdtemp())   # import app 之前：别在本机网站文件夹里建 data
import app  # noqa: E402
import pytest  # noqa: E402
import txn  # noqa: E402


# ---------------------------------------------------------------- 文件没变就用算过的
def test_derived_recomputes_only_when_files_change(tmp_path):
    """同一个结果文件夹算第二次直接用上次的；里面的 notes.csv 一改（修改时间变了）就重算"""
    (tmp_path / "notes.csv").write_text("a", encoding="utf-8")
    calls = []
    fn = lambda: calls.append(1) or len(calls)
    assert app.derived("t", str(tmp_path), fn) == 1
    assert app.derived("t", str(tmp_path), fn) == 1 and len(calls) == 1
    p = tmp_path / "notes.csv"
    p.write_text("b", encoding="utf-8")
    os.utime(p, ns=(os.stat(p).st_atime_ns, os.stat(p).st_mtime_ns + 1_000_000_000))
    assert app.derived("t", str(tmp_path), fn) == 2


def test_derived_ignores_big_files(tmp_path):
    """录音、音高缓存这些大文件变了不算（分数不看它们）"""
    (tmp_path / "job.json").write_text("{}", encoding="utf-8")
    calls = []
    app.derived("u", str(tmp_path), lambda: calls.append(1))
    (tmp_path / "recording.mp3").write_bytes(b"x")
    app.derived("u", str(tmp_path), lambda: calls.append(1))
    assert len(calls) == 1


# ---------------------------------------------------------------- 失败了自动再试一次
class FakeTimer:
    made = []

    def __init__(self, delay, fn):
        self.delay, self.fn, self.daemon = delay, fn, False
        FakeTimer.made.append(self)

    def start(self):
        pass


def test_retry_only_once(tmp_path, monkeypatch):
    """第一次失败：记下重试的时间、RETRY_DELAY 秒后再交出去；第二次失败就不再试（照常算失败）"""
    jid = "a" * 32
    (tmp_path / jid).mkdir()
    (tmp_path / jid / "job.json").write_text(json.dumps({"id": jid, "status": "running"}), encoding="utf-8")
    monkeypatch.setattr(app, "JOBS", str(tmp_path))
    monkeypatch.setattr(app.threading, "Timer", FakeTimer)
    FakeTimer.made.clear()
    again = []
    assert app.retry_later(jid, "retried", again.append) is True
    assert FakeTimer.made[0].delay == app.RETRY_DELAY and FakeTimer.made[0].daemon
    FakeTimer.made[0].fn()
    assert again == [jid]
    assert app.read_job(jid).get("retried")
    assert app.retry_later(jid, "retried", again.append) is False


def test_unreadable_score_is_not_retried():
    """识谱"没找到音符行"是图本身的问题，再试也一样：不重试；模型超时这类要重试"""
    assert "没有找到音符行（女高）".startswith(app.OCR_NO_RETRY)
    assert "图上没有找到文字".startswith(app.OCR_NO_RETRY)
    assert not "Read timed out".startswith(app.OCR_NO_RETRY)


# ---------------------------------------------------------------- 管理员页顶上的提醒
def people_with(*statuses):
    return [{"jobs": [(f"j{i}", dict(status=s, finished=1000 + i, created=i)) for i, s in enumerate(statuses)]}]


@pytest.fixture
def quiet(monkeypatch):
    """硬盘、后台服务都正常"""
    Usage = collections.namedtuple("Usage", "total used free")
    monkeypatch.setattr(app.shutil, "disk_usage", lambda p: Usage(100, 50, 50))
    monkeypatch.setattr(app.subprocess, "run", lambda cmd, **kw: type("R", (), {"stdout": "active\n" * (len(cmd) - 2)})())
    monkeypatch.setattr(app.time, "time", lambda: 2000.0)


def test_no_alerts_when_all_fine(quiet):
    assert app.admin_alerts(people_with("done", "done")) == []


def test_three_failures_in_a_row_are_red(quiet):
    """最近连续 3 段都失败：红色；中间夹着"没认出谱子"（图本身的问题）不算失败也不打断"""
    unread = dict(status="error", ocr_failed=True, ocr_error="没有找到音符行", finished=1003)
    p = people_with("done", "error", "error", "error")
    p[0]["jobs"].insert(3, ("u", unread))
    (red, text), = app.admin_alerts(p)
    assert red and "3" in text


def test_one_recent_failure_is_yellow(quiet):
    (red, text), = app.admin_alerts(people_with("done", "error", "done"))
    assert not red and "1" in text


def test_full_disk_and_stopped_service(monkeypatch):
    Usage = collections.namedtuple("Usage", "total used free")
    monkeypatch.setattr(app.shutil, "disk_usage", lambda p: Usage(100 * 2 ** 30, 96 * 2 ** 30, 4 * 2 ** 30))
    states = ["active"] * len(app.ALERT_SERVICES)
    states[0] = "failed"
    monkeypatch.setattr(app.subprocess, "run", lambda cmd, **kw: type("R", (), {"stdout": "\n".join(states)})())
    alerts = app.admin_alerts([])
    assert any(red and "96%" in t for red, t in alerts)
    assert any(red and app.ALERT_SERVICES[0] in t and "failed" in t for red, t in alerts)


# ---------------------------------------------------------------- 几份文件一起改
def test_txn_keeps_changes_and_backup(tmp_path):
    """改成了：新内容留着，原样备份在 bak 里"""
    (tmp_path / "notes.csv").write_text("old", encoding="utf-8")
    with txn.files(str(tmp_path), ("notes.csv",), bak="_bak-t"):
        (tmp_path / "notes.csv").write_text("new", encoding="utf-8")
    assert (tmp_path / "notes.csv").read_text(encoding="utf-8") == "new"
    assert (tmp_path / "_bak-t" / "notes.csv").read_text(encoding="utf-8") == "old"


def test_txn_puts_everything_back_on_error(tmp_path):
    """改到一半出错：改过的换回原样，这次新写出来的挪进 bak（.failed-时间），错误照样抛出来"""
    (tmp_path / "notes.csv").write_text("old", encoding="utf-8")
    with pytest.raises(ValueError):
        with txn.files(str(tmp_path), ("notes.csv", "curve.json"), bak="_bak-t"):
            (tmp_path / "notes.csv").write_text("half", encoding="utf-8")
            (tmp_path / "curve.json").write_text("{}", encoding="utf-8")
            raise ValueError("算到一半出错")
    assert (tmp_path / "notes.csv").read_text(encoding="utf-8") == "old"
    assert not (tmp_path / "curve.json").exists()
    assert [f for f in os.listdir(tmp_path / "_bak-t") if f.startswith("curve.json.failed-")]


def test_txn_check_failure_rolls_back(tmp_path):
    (tmp_path / "report.md").write_text("old", encoding="utf-8")
    with pytest.raises(txn.CheckFailed):
        with txn.files(str(tmp_path), ("report.md",), bak="_bak-t", check=lambda: False):
            (tmp_path / "report.md").write_text("bad", encoding="utf-8")
    assert (tmp_path / "report.md").read_text(encoding="utf-8") == "old"


def test_txn_second_run_keeps_first_backup_but_rolls_back_to_entry(tmp_path):
    """同一个脚本跑第二遍：bak 里还是最早的原样；第二遍出错时退回的是第二遍进去时的样子（第一遍改成的不丢）"""
    (tmp_path / "notes.csv").write_text("v0", encoding="utf-8")
    with txn.files(str(tmp_path), ("notes.csv",), bak="_bak-t"):
        (tmp_path / "notes.csv").write_text("v1", encoding="utf-8")
    with pytest.raises(RuntimeError):
        with txn.files(str(tmp_path), ("notes.csv",), bak="_bak-t"):
            (tmp_path / "notes.csv").write_text("v2", encoding="utf-8")
            raise RuntimeError
    assert (tmp_path / "notes.csv").read_text(encoding="utf-8") == "v1"
    assert (tmp_path / "_bak-t" / "notes.csv").read_text(encoding="utf-8") == "v0"
