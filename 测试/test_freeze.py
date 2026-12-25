# -*- coding: utf-8 -*-
"""
用谱子库谱子的结果，开始分析时存一份自己的谱子（app.freeze_library_score，10-26）：谱子库以后再变，这次的结果不跟着变。
10-26 21:20 谱子库《我心快乐》被改成 32 小节，按 16 小节分析的十几次结果页上的谱子就对不上了。不用连网站。
"""
import json
import os
import sys
import tempfile

os.environ.setdefault("SINGING_DATA", tempfile.mkdtemp())   # import app 之前：别在本机网站文件夹里建 data
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "看图识谱"))
import app  # noqa: E402
import library  # noqa: E402
import pytest  # noqa: E402
import score_ocr  # noqa: E402

JOY = "1 3\n// 词1: 我 心\n5/1 5/1 5/1 3/1\n1/1 3/1 2\n1/1 3/1 2\n1 3\n5/1 5/1 5/1 3/1\n1/1 3/1 2/1 2/1\n1 -"


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DATA", str(tmp_path))
    monkeypatch.setattr(app, "JOBS", str(tmp_path / "jobs"))
    (tmp_path / "jobs").mkdir()
    return tmp_path


def test_library_score_is_frozen_into_the_result(data):
    to_score = lambda t, k, b, tp, v: score_ocr.visual_to_score(t, k, b, tp, v)[0]
    sid = library.add_version(str(data), "我心快乐", "", "D", 2, 0, JOY, "j0", to_score, person="p0")
    jid = "a" * 32
    os.makedirs(data / "jobs" / jid)
    (data / "jobs" / jid / "job.json").write_text(json.dumps(dict(id=jid, score="lib:" + sid, status="queued", file="x.m4a")),
                                                 encoding="utf-8")
    job = app.freeze_library_score(jid)
    lib_file = library.score_file(str(data), "lib:" + sid)
    mine = data / "jobs" / jid / "score.txt"
    assert job["custom_score"] and job["lib_score"] == "lib:" + sid and job["key"] == "D"
    assert mine.read_text(encoding="utf-8") == open(lib_file, encoding="utf-8").read()
    assert app.score_path(jid, job) == str(mine)
    with open(lib_file, "a", encoding="utf-8") as fh:              # 谱子库以后又变了
        fh.write("5:2\n")
    assert "5:2" not in mine.read_text(encoding="utf-8")           # 这次结果的谱子不变
    assert not app.from_image(job)                                 # 不是截图识谱来的
    assert "截图" not in app.score_title(job)
    assert app.song_key(job) == "lib:" + sid                       # 还是谱子库里那首歌（归练习记录用）
    assert app.freeze_library_score(jid) == app.read_job(jid)      # 再调一次不重复存


def test_other_parts_of_a_choir_score_go_into_the_library(data, monkeypatch):
    """合唱谱（11-03 你要的）：上传的人选了第二声部，认完以后在后台把第一声部也认出来、存进谱子库，
    唱第一声部的人来了能直接选"感谢诗（第一声部）"；认过的声部记下，不重复认；认不出的记下原因、接着认别的"""
    calls = []

    def fake_recognize(path, *a, part=None, **kw):
        calls.append(part)
        if part == "V3":
            raise RuntimeError("没有找到第三声部的音符行")
        return dict(visual=JOY, header=dict(title="感谢诗", key="G", beats_per_bar=4, tempo=88))
    monkeypatch.setattr(score_ocr, "recognize", fake_recognize)
    jid = "b" * 32
    os.makedirs(data / "jobs" / jid)
    (data / "jobs" / jid / "score_image.png").write_bytes(b"png")
    (data / "jobs" / jid / "job.json").write_text(json.dumps(dict(
        id=jid, status="done", file="x.m4a", part="V2", found_parts=["V1", "V2", "V3"], score_hash="h" * 32,
        score_src="score_image.png", visual=JOY, title="感谢诗", owner="o1")), encoding="utf-8")
    assert app.other_parts_todo(app.read_job(jid)) == ["V1", "V3"]
    app.run_other_parts(jid)
    job = app.read_job(jid)
    assert calls == ["V1", "V3"] and job["parts_done"] == ["V1", "V3"] and "V3" in job["parts_errors"][0]
    assert [n for _, n in library.songs(str(data))] == ["感谢诗（第一声部）"]
    assert app.other_parts_todo(job) == []                          # 认过的不再认
    app.run_other_parts(jid)
    assert calls == ["V1", "V3"]
    single = dict(job, part="", parts_done=[])                      # 选了"谱子只有一行旋律"：不认别的声部
    assert app.other_parts_todo(single) == []


def test_result_page_shows_full_choir_score(data):
    """结果页的总谱（11-03）：用谱子库合唱谱（第二声部）的结果，同名的第一声部一起送到网页、存一份进结果文件夹；
    普通的谱子照旧只有一个声部。结果页要能打开——11-03 上线时新函数和老的 job_part 重名，所有结果页 500 了 4 分钟"""
    from fastapi.testclient import TestClient
    to_score = lambda t, k, b, tp, v: score_ocr.visual_to_score(t, k, b, tp, v)[0]
    v2 = library.add_version(str(data), "感谢诗", "V2", "G", 2, 88, JOY, "j1", to_score, person="p1")
    library.add_version(str(data), "感谢诗", "V1", "G", 2, 88, JOY.replace("1 3\n", "3 5\n", 1), "j1", to_score, person="p1")
    plain = library.add_version(str(data), "我心快乐", "", "D", 2, 0, JOY, "j2", to_score, person="p1")
    client = TestClient(app.app)
    for jid, sid, want in (("c" * 32, v2, True), ("d" * 32, plain, False)):
        os.makedirs(data / "jobs" / jid)
        (data / "jobs" / jid / "job.json").write_text(json.dumps(dict(id=jid, score="lib:" + sid, status="done", file="x.m4a", created=1.0)),
                                                      encoding="utf-8")
        app.freeze_library_score(jid)
        r = client.get(f"/job/{jid}")
        assert r.status_code == 200
        assert ('"partLabel": "Ⅱ"' in r.text and '"part": "V1"' in r.text and (data / "jobs" / jid / "parts" / "V1.score.txt").exists()) == want
        assert ('"parts": []' in r.text) == (not want)


def test_choir_song_is_one_choice_and_part_can_be_detected(data, monkeypatch):
    """谱子库合唱谱（11-03 第二步）：首页一首歌一个选项、选了再选声部（分析时多一个"让电脑听"）；
    分析时各声部都和录音对一下，别的声部低 5% 以上才算唱的是它；选了"让电脑判断"的换过来，自己选的只在结果页提示、点按钮才换"""
    from fastapi.testclient import TestClient
    to_score = lambda t, k, b, tp, v: score_ocr.visual_to_score(t, k, b, tp, v)[0]
    v2 = library.add_version(str(data), "感谢诗", "V2", "G", 2, 88, JOY, "j1", to_score, person="p1")
    v1 = library.add_version(str(data), "感谢诗", "V1", "G", 2, 88, JOY.replace("1 3\n", "3 5\n", 1), "j1", to_score, person="p1")
    client = TestClient(app.app)
    home = client.get("/").text
    assert home.count("感谢诗（2 个声部）") == 1 and f'value="lib:{v1}" data-parts=' in home and 'id="partpick"' in home
    # 判断声部：代价低 5% 以上才换
    jid = "e" * 32
    os.makedirs(data / "jobs" / jid)
    (data / "jobs" / jid / "job.json").write_text(json.dumps(dict(id=jid, score="lib:" + v2, status="done", file="x.m4a", created=1.0)), encoding="utf-8")
    app.freeze_library_score(jid)
    (data / "jobs" / jid / "x.m4a").write_bytes(b"x")              # 有录音才提示（只有谱子的 AI 示范不提示）
    class Out:
        def __init__(self, costs): self.stdout = json.dumps(costs)
    log = __import__("io").StringIO()
    monkeypatch.setattr(app.subprocess, "run", lambda *a, **k: Out({"V1": 960.0, "V2": 1000.0}))
    assert app.part_check(jid, log) is None                         # 只低 4%：不换
    monkeypatch.setattr(app.subprocess, "run", lambda *a, **k: Out({"V1": 900.0, "V2": 1000.0}))
    assert app.part_check(jid, log) == "V1" and app.read_job(jid)["part_costs"]["V1"] == 900.0
    # 自己选的声部：结果页提示，按钮换过来、重新排队
    app.write_job(jid, part_hint="V1")
    page = client.get(f"/job/{jid}").text
    assert "/job/" + jid + "/part_switch" in page and "换成第一声部重新分析" in page
    sent = []
    monkeypatch.setattr(app, "enqueue", sent.append)
    r = client.post(f"/job/{jid}/part_switch", data={"part": "V1"}, follow_redirects=False)
    job = app.read_job(jid)
    assert r.status_code == 303 and sent == [jid] and job["status"] == "queued" and job["part"] == "V1" and job["part_from"] == "V2"
    assert job["lib_score"] == "lib:" + v1 and (data / "jobs" / jid / "parts" / "V2.score.txt").exists()
    assert (data / "jobs" / jid / "score.txt").read_text(encoding="utf-8") == open(library.score_file(str(data), "lib:" + v1), encoding="utf-8").read()
    assert client.post(f"/job/{jid}/part_switch", data={"part": "V2"}).status_code == 409    # 还在排队：先不让换
