# -*- coding: utf-8 -*-
"""结果页最后的反馈框（11-03）：输入框一直在，准不准可以不选、只写字就能交；连点两下只记一次"""
import json
import os
import tempfile

os.environ.setdefault("SINGING_DATA", tempfile.mkdtemp())   # import app 之前：别在本机网站文件夹里建 data
import app  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

JID = "f" * 32


@pytest.fixture
def site(tmp_path, monkeypatch):
    (tmp_path / "jobs" / JID).mkdir(parents=True)
    (tmp_path / "jobs" / JID / "job.json").write_text(json.dumps(dict(id=JID, status="done", score="")), encoding="utf-8")
    monkeypatch.setattr(app, "DATA", str(tmp_path))
    monkeypatch.setattr(app, "JOBS", str(tmp_path / "jobs"))
    return TestClient(app.app), tmp_path


def test_text_box_is_there_without_a_rating():
    html = app.feedback_card(JID, {})
    assert "<textarea" in html and 'id="fbmore"' in html and "display:none" not in html
    assert "想说的话" in html and "可以不选" in html and "改进 AI" not in html
    assert 'rows="2"' in html and "比如" not in html                                  # 框里只有语音输入的灰字，带话筒图标
    assert 'class="fb-ph"' in html and 'aria-label="mic"' in html and "说中文，建议用中文键盘" in html
    assert app.feedback_card(JID, {"feedback": {"rating": "wrong"}}).count("哪里不对？") == 2   # 选了不准：直接问哪里不对


def test_text_only_feedback_is_saved_once(site):
    client, tmp_path = site
    for _ in range(2):                                            # 连点两下
        r = client.post(f"/job/{JID}/feedback", data={"text": "说得太专业了，看不懂"}, follow_redirects=False)
        assert r.status_code == 303
    assert app.read_job(JID)["feedback"]["text"] == "说得太专业了，看不懂"
    assert app.read_job(JID)["feedback"]["rating"] == ""
    lines = (tmp_path / "feedback.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    client.post(f"/job/{JID}/feedback", data={"rating": "partly", "text": "说得太专业了，看不懂"}, follow_redirects=False)
    assert len((tmp_path / "feedback.jsonl").read_text(encoding="utf-8").splitlines()) == 2   # 改了就再记一条
