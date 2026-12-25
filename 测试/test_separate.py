# -*- coding: utf-8 -*-
"""分离伴奏和人声、首页第 1 步"要做什么"（11-01），不用连网站：
上传（要有音频、限 20 分钟、记在"我的历史"另外一块、不进练习记录）、等分离服务（做好了 / 失败了自动再试一次）、
结果页（伴奏、人声各一个播放器和下载按钮，没有谱子）、下载的文件名、分离服务里分析的请求排在前面"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

os.environ.setdefault("SINGING_DATA", tempfile.mkdtemp())   # import app 之前：别在本机网站文件夹里建 data
import app  # noqa: E402
import history  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
import soundfile as sf  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

SID = "5e9a" + "0" * 27 + "1"


@pytest.fixture
def site(tmp_path, monkeypatch):
    """一个空的数据目录、分离服务"开着"；上传后交给分离服务的那一步先不真做（记下编号）"""
    (tmp_path / "jobs").mkdir()
    monkeypatch.setattr(app, "DATA", str(tmp_path))
    monkeypatch.setattr(app, "JOBS", str(tmp_path / "jobs"))
    monkeypatch.setattr(app, "SEP_ENABLED", True)
    monkeypatch.setattr(app, "note_device", lambda *a, **k: None)
    sent = []
    monkeypatch.setattr(app, "submit_sep", sent.append)
    client = TestClient(app.app)
    client.cookies.set("sid", SID)
    return client, tmp_path, sent


def wav(path, sec=2.0):
    t = np.arange(int(44100 * sec)) / 44100
    sf.write(path, 0.3 * np.sin(2 * np.pi * 440 * t), 44100)
    return path


def make_job(tmp_path, **kw):
    jid = "c" * 32
    d = tmp_path / "jobs" / jid
    d.mkdir()
    (d / "input.wav").write_bytes(b"x")
    job = dict(id=jid, created=time.time(), file="input.wav", orig_name="493 耶稣给你平安.mp3", owner=SID, sep_only=True, score="", audio_sec=227.3)
    job.update(kw)
    (d / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    return jid, d


# ---------------------------------------------------------------- 首页、上传
def test_homepage_has_three_modes(site):
    """第 1 步"要做什么"：三个标签（11-09）：分析我唱的（默认）/ 歌唱示范 / 音频工具；音频工具里选分离伴奏和人声或者歌曲移调"""
    client, _, _ = site
    html = client.get("/").text
    for v in ("analyze", "demo", "separate"):
        assert f'name="mode" value="{v}"' in html
    assert 'name="mode" value="analyze" checked' in html and 'class="tabs"' in html
    assert 'data-mode="demo"' in html and 'data-mode="separate"' in html and 'id="sepwarn"' in html and 'id="audiowarn"' in html
    assert 'value="__separate__"' not in html and 'id="scorecard"' in html and 'id="audiocard"' in html
    assert "<b>音频工具</b>" in html and 'id="toolcard"' in html
    assert 'name="tool" value="separate" checked' in html and 'name="tool" value="transpose"' in html
    assert 'name="tool" value="piano"' in html and "分离钢琴和其他乐器" in html   # 第三个工具（11-09）
    assert '<option value="2">升高 2 个半音</option>' in html and '<option value="-6">降低 6 个半音</option>' in html
    # 按钮跟着"要做什么"换名字（字在服务器上翻好，放在属性里）
    assert 'data-analyze="开始分析" data-demo="上传，做成示范" data-separate="开始分离" data-transpose="开始移调" data-piano="开始分离">开始分析</button>' in html


def test_no_separate_card_without_separation_service(site, monkeypatch):
    client, _, _ = site
    monkeypatch.setattr(app, "SEP_ENABLED", False)
    html = client.get("/").text
    assert 'value="separate"' not in html and 'data-mode="separate"' not in html and "choices three" not in html
    assert 'name="mode" value="demo"' in html


@pytest.mark.parametrize("form", [{"mode": "separate"}, {"score": "__separate__"}])   # 后一种：11-01 当天第三张卡片的写法，旧页面还能用
def test_upload_makes_separate_job(site, tmp_path, form):
    """有音频就建一次"只分离"：不进练习记录（jobs），记在 seps；交给分离服务"""
    client, _, sent = site
    with open(wav(tmp_path / "song.wav"), "rb") as fh:
        r = client.post("/upload", data=form, files={"file": ("我的歌.wav", fh, "audio/wav")}, follow_redirects=False)
    assert r.status_code == 303
    jid = r.headers["location"].split("/")[-1]
    job = app.read_job(jid)
    assert job["sep_only"] and job["orig_name"] == "我的歌.wav" and 1.5 < job["audio_sec"] < 2.5
    assert sent == [jid]
    rec = history.load(str(tmp_path), SID)
    assert rec.get("seps") == [jid] and jid not in rec.get("jobs", [])


def test_upload_needs_audio(site):
    client, tmp_path, sent = site
    r = client.post("/upload", data={"mode": "separate"}, follow_redirects=False)
    assert r.status_code == 400 and "请先选择要分离的歌" in r.text
    assert sent == [] and not os.listdir(tmp_path / "jobs")


def test_upload_too_long(site, monkeypatch):
    """超过上限的不收，文件夹删掉"""
    client, tmp_path, sent = site
    monkeypatch.setattr(app, "SEP_ONLY_MAX_SEC", 1)
    with open(wav(tmp_path / "long.wav", 2.5), "rb") as fh:
        r = client.post("/upload", data={"mode": "separate"}, files={"file": ("long.wav", fh, "audio/wav")}, follow_redirects=False)
    assert r.status_code == 400 and "超过了" in r.text
    assert sent == [] and not os.listdir(tmp_path / "jobs")


@pytest.fixture
def library_song():
    songs = app.score_list()
    if not songs:
        pytest.skip("本机谱库是空的")
    return songs[0][0]


def test_demo_mode_keeps_audio_as_original(site, tmp_path, monkeypatch, library_song):
    """选了"歌唱示范"又传了录音（11-09 起）：录音是原声，竖线跟着走，不打分（score_only + demo_rec），记在 demos"""
    client, _, _ = site
    queued = []
    monkeypatch.setattr(app, "enqueue", queued.append)
    with open(wav(tmp_path / "a.wav"), "rb") as fh:
        r = client.post("/upload", data={"mode": "demo", "score": "__library__", "library_song": library_song},
                        files={"file": ("a.wav", fh, "audio/wav")}, follow_redirects=False)
    assert r.status_code == 303
    jid = r.headers["location"].split("/")[-1]
    job = app.read_job(jid)
    assert job.get("score_only") and job.get("demo_rec") and job.get("file") and queued == [jid]
    assert history.load(str(tmp_path), SID).get("demos") == [jid]


def test_transpose_upload(site, tmp_path, monkeypatch):
    """音频工具·歌曲移调（11-09）：记 tool、semis，交给移调（不进分析的队），记在"我的历史"的音频工具那一块"""
    client, _, _ = site
    sent = []
    monkeypatch.setattr(app, "submit_sep", sent.append)
    with open(wav(tmp_path / "a.wav"), "rb") as fh:
        r = client.post("/upload", data={"mode": "separate", "tool": "transpose", "semis": "-3"},
                        files={"file": ("我的歌.wav", fh, "audio/wav")}, follow_redirects=False)
    assert r.status_code == 303
    jid = r.headers["location"].split("/")[-1]
    job = app.read_job(jid)
    assert job["sep_only"] and job["tool"] == "transpose" and job["semis"] == -3 and sent == [jid]
    assert history.load(str(tmp_path), SID).get("seps") == [jid]
    assert app.tool_label(job) == "我的歌（降低 3 个半音）"


@pytest.mark.parametrize("semis", ["", "0", "7", "-9", "abc"])
def test_transpose_needs_semis(site, tmp_path, monkeypatch, semis):
    """没选移多少、或者超出 1–6 个半音：说清楚，不建任务"""
    client, _, _ = site
    monkeypatch.setattr(app, "submit_sep", lambda j: None)
    with open(wav(tmp_path / "a.wav"), "rb") as fh:
        r = client.post("/upload", data={"mode": "separate", "tool": "transpose", "semis": semis},
                        files={"file": ("a.wav", fh, "audio/wav")}, follow_redirects=False)
    assert r.status_code == 400 and "几个半音" in r.text


def test_analyze_mode_needs_audio(site, tmp_path, monkeypatch, library_song):
    """选了"分析我唱的"却没收到录音：不悄悄变成 AI 示范，说清楚"""
    client, _, _ = site
    monkeypatch.setattr(app, "enqueue", lambda j: None)
    r = client.post("/upload", data={"mode": "analyze", "score": "__library__", "library_song": library_song}, follow_redirects=False)
    assert r.status_code == 400 and "AI 示范" in r.text and not os.listdir(tmp_path / "jobs")


# ---------------------------------------------------------------- 等分离服务
def fake_worker(d, status):
    """假的分离服务：看到请求就写结果（done：两个 mp3 + ratio_db）或失败，删掉请求"""
    def run():
        for _ in range(100):
            req = d / "sep_request.json"
            if req.exists():
                assert json.loads(req.read_text(encoding="utf-8"))["mode"] == "full"
                if status == "done":
                    (d / "sep_vocals.mp3").write_bytes(b"v")
                    (d / "sep_accomp.mp3").write_bytes(b"a")
                (d / "sep_status.json").write_text(json.dumps({"status": status, "ratio_db": -25.0, "kbps": 192, "error": "显卡忙"}), encoding="utf-8")
                req.unlink()
                return
            time.sleep(0.1)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


def test_run_separate_done(site):
    _, tmp_path, _ = site
    jid, d = make_job(tmp_path, status="queued")
    th = fake_worker(d, "done")
    app.run_separate(jid)
    th.join(5)
    job = app.read_job(jid)
    assert job["status"] == "done" and job["sep_ratio"] == -25.0 and job["sep_kbps"] == 192


class FakeTimer:
    made = []

    def __init__(self, delay, fn):
        self.daemon = False
        FakeTimer.made.append(fn)

    def start(self):
        pass


def test_run_separate_failure_retries_once(site, monkeypatch):
    """失败了：第一次排上自动重试，第二次才算失败"""
    _, tmp_path, _ = site
    monkeypatch.setattr(app.threading, "Timer", FakeTimer)
    FakeTimer.made.clear()
    jid, d = make_job(tmp_path, status="queued")
    fake_worker(d, "failed").join(0)
    app.run_separate(jid)
    assert app.read_job(jid)["status"] == "queued" and len(FakeTimer.made) == 1
    fake_worker(d, "failed")
    app.run_separate(jid)
    job = app.read_job(jid)
    assert job["status"] == "error" and "显卡忙" in job["error"] and len(FakeTimer.made) == 1


# ---------------------------------------------------------------- 结果页、下载、我的历史
def test_result_page(site):
    """做好了：原声（11-03，放最上面）、伴奏、人声各一个播放器和下载按钮；没有谱子、没有 PDF；伴奏那一路很轻时提示可能是清唱"""
    client, tmp_path, _ = site
    jid, d = make_job(tmp_path, status="done", sep_ratio=-25.0, sep_kbps=192)
    (d / "sep_vocals.mp3").write_bytes(b"v")
    (d / "sep_accomp.mp3").write_bytes(b"a")
    html = client.get(f"/job/{jid}").text
    assert "伴奏和人声：493 耶稣给你平安" in html
    assert f'src="/job/{jid}/sep/accomp"' in html and f'src="/job/{jid}/sep/vocals"' in html
    assert html.index(f'src="/job/{jid}/sep/orig"') < html.index(f'src="/job/{jid}/sep/accomp"')
    assert "下载原声" in html and 'data-name="493_耶稣给你平安.wav"' in html
    assert "下载伴奏" in html and "下载人声" in html and 'data-name="493_耶稣给你平安_伴奏.mp3"' in html
    assert "可能本来就是清唱" in html
    assert "report.pdf" not in html and "jianpu" not in html


def test_piano_upload_run_and_page(site):
    """音频工具·分离钢琴和其他乐器（11-09）：上传记 tool=piano；请分离服务做 mode=piano，交回钢琴、去掉钢琴两个文件就算做好；
    结果页原声、钢琴、其他三张卡片，下载文件名"原文件名_钢琴.mp3""原文件名_去掉钢琴.mp3"；钢琴那一路很轻时提示可能没有钢琴"""
    client, tmp_path, _ = site
    sent = []
    old = app.submit_sep
    app.submit_sep = sent.append
    try:
        with open(wav(tmp_path / "a.wav"), "rb") as fh:
            r = client.post("/upload", data={"mode": "separate", "tool": "piano"},
                            files={"file": ("K301 小提琴奏鸣曲.wav", fh, "audio/wav")}, follow_redirects=False)
    finally:
        app.submit_sep = old
    assert r.status_code == 303
    jid = r.headers["location"].split("/")[-1]
    assert app.read_job(jid)["tool"] == "piano" and sent == [jid] and history.load(str(tmp_path), SID).get("seps") == [jid]
    d = tmp_path / "jobs" / jid

    def worker():
        for _ in range(100):
            req = d / "sep_request.json"
            if req.exists():
                assert json.loads(req.read_text(encoding="utf-8"))["mode"] == "piano"
                (d / "sep_piano.mp3").write_bytes(b"p")
                (d / "sep_rest.mp3").write_bytes(b"r")
                (d / "sep_status.json").write_text(json.dumps({"status": "done", "ratio_db": -24.0, "kbps": 192}), encoding="utf-8")
                req.unlink()
                return
            time.sleep(0.1)
    th = threading.Thread(target=worker, daemon=True)
    th.start()
    app.run_separate(jid)
    th.join(5)
    job = app.read_job(jid)
    assert job["status"] == "done" and job["sep_ratio"] == -24.0
    html = client.get(f"/job/{jid}").text
    assert "钢琴和其他乐器：K301 小提琴奏鸣曲" in html
    for w in ("orig", "piano", "rest"):
        assert f'src="/job/{jid}/sep/{w}"' in html
    assert 'data-name="K301_小提琴奏鸣曲_钢琴.mp3"' in html and 'data-name="K301_小提琴奏鸣曲_去掉钢琴.mp3"' in html
    assert "可能没有钢琴" in html
    assert client.get(f"/job/{jid}/sep/piano").status_code == 200 and client.get(f"/job/{jid}/sep/rest").status_code == 200
    assert app.tool_label(job) == "K301 小提琴奏鸣曲（钢琴和其他乐器）"
    me = client.get("/me").text
    assert "分离钢琴和其他乐器" in me


def test_admin_by_feature(site):
    """管理员页"按功能"（11-09）：每样功能一个标签，所有人的都列在一起，点名字到这个人的标签页；案例排在最前面、标"案例"；
    结果页上写案例的出处"""
    client, tmp_path, _ = site
    jid, d = make_job(tmp_path, status="done", tool="piano", sep_ratio=-3.0, case="莫扎特 K.304：Carrie Rehkopf（小提琴），CC BY-SA 3.0")
    (d / "sep_piano.mp3").write_bytes(b"p")
    (d / "sep_rest.mp3").write_bytes(b"r")
    jid2 = "e" * 32
    (tmp_path / "jobs" / jid2).mkdir()
    (tmp_path / "jobs" / jid2 / "job.json").write_text(json.dumps(dict(id=jid2, created=time.time(), file="input.wav", orig_name="到主前.mp3",
                                                                       sep_only=True, status="done", tool="transpose", semis=-2), ensure_ascii=False), encoding="utf-8")
    people = [dict(label="甲", jobs=[], demos=[], seps=[jid2], odd={}, dups={}),
              dict(label="负责人", jobs=[], demos=[], seps=[jid], odd={}, dups={})]
    tabs, panes = app.feature_panes(people)
    for k in ("analyze", "demo", "separate", "transpose", "piano"):
        assert f'data-tab="f-{k}"' in tabs and f'id="pane-f-{k}"' in panes
    piano = panes[panes.index('id="pane-f-piano"'):panes.index('id="pane-f-piano"') + 3000]
    assert 'data-tab="p1">负责人</a>' in piano and 'class="case-tag"' in piano and "其中案例 1 个" in piano
    trans = panes[panes.index('id="pane-f-transpose"'):panes.index('id="pane-f-piano"')]
    assert 'data-tab="p0">甲</a>' in trans and "降低 2 个半音" in trans and "case-tag" not in trans
    html = client.get(f"/job/{jid}").text
    assert "Carrie Rehkopf" in html and "case-tag" in html


def test_progress_while_waiting(site):
    client, tmp_path, _ = site
    jid, d = make_job(tmp_path, status="running")
    (d / "sep_request.json").write_text(json.dumps({"mode": "full"}), encoding="utf-8")
    p = client.get(f"/job/{jid}/progress").json()
    assert p["status"] == "running" and "马上开始" in p["msg"]
    (d / "sep_status.json").write_text(json.dumps({"status": "working", "started": time.time() - 10}), encoding="utf-8")
    assert "正在把伴奏和人声分开" in client.get(f"/job/{jid}/progress").json()["msg"]


def test_download_name(site):
    client, tmp_path, _ = site
    jid, d = make_job(tmp_path, status="done")
    (d / "sep_accomp.mp3").write_bytes(b"abc")
    r = client.get(f"/job/{jid}/sep/accomp?dl=1")
    assert r.status_code == 200 and r.content == b"abc"
    assert "filename*=UTF-8''493_%E8%80%B6%E7%A8%A3%E7%BB%99%E4%BD%A0%E5%B9%B3%E5%AE%89_%E4%BC%B4%E5%A5%8F.mp3" in r.headers["content-disposition"]
    assert client.get(f"/job/{jid}/sep/other").status_code == 404
    (d / "input.wav").write_bytes(b"RIFFxyz")                 # 原声（11-03）：上传的原文件，扩展名照旧
    r = client.get(f"/job/{jid}/sep/orig")
    assert r.status_code == 200 and r.content == b"RIFFxyz" and "wav" in r.headers["content-type"]
    r = client.get(f"/job/{jid}/sep/orig?dl=1")
    assert "filename*=UTF-8''493_%E8%80%B6%E7%A8%A3%E7%BB%99%E4%BD%A0%E5%B9%B3%E5%AE%89.wav" in r.headers["content-disposition"]


def test_history_has_separate_block(site):
    client, tmp_path, _ = site
    jid, _ = make_job(tmp_path, status="done")
    history.add_sep(str(tmp_path), SID, jid)
    html = client.get("/me").text
    assert "伴奏分离" in html and f'href="/job/{jid}"' in html and "分好了" in html


# ---------------------------------------------------------------- 分离服务：分析的请求先做；整首分离出两个立体声 mp3
def worker():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "伴奏分离"))
    import sep_worker
    return sep_worker


def test_worker_full_mode(tmp_path, monkeypatch):
    """假的模型（直接给两个立体声 WAV：人声 440 Hz、伴奏轻 20 dB 的 220 Hz）：出 sep_vocals.mp3 / sep_accomp.mp3（立体声），
    sep_status 里伴奏比人声轻约 20 dB；请求文件删掉，不留 vocals.wav 这些分析用的文件"""
    sw = worker()
    monkeypatch.setattr(sw, "TMP", str(tmp_path / "tmp"))
    d = tmp_path / "job"
    d.mkdir()
    src = wav(d / "input.wav", 70.0)                      # 70 秒：band_db_long 要分两段算

    class FakeSep:
        def separate(self, audio):
            t = np.arange(int(44100 * 70)) / 44100
            sf.write(os.path.join(sw.TMP, "in_(Vocals)_m.wav"), np.stack([0.3 * np.sin(2 * np.pi * 440 * t)] * 2, axis=1), 44100)
            sf.write(os.path.join(sw.TMP, "in_(Instrumental)_m.wav"), np.stack([0.03 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1), 44100)
            return ["in_(Vocals)_m.wav", "in_(Instrumental)_m.wav"]
    req = d / "sep_request.json"
    req.write_text(json.dumps({"audio": str(src), "mode": "full"}), encoding="utf-8")
    sw.process(str(d), FakeSep())
    st = json.loads((d / "sep_status.json").read_text(encoding="utf-8"))
    assert st["status"] == "done" and st["mode"] == "full" and -21 < st["ratio_db"] < -19 and st["kbps"] == 320
    for name in ("sep_vocals.mp3", "sep_accomp.mp3"):         # soundfile 读不了 mp3：用 ffprobe 看声道
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=channels", "-of", "csv=p=0", str(d / name)],
                             capture_output=True, text=True).stdout.strip()
        assert out == "2", (name, out)
    assert not req.exists() and not (d / "vocals.wav").exists()


def test_worker_puts_analysis_first(tmp_path, monkeypatch):
    sep_worker = worker()
    monkeypatch.setattr(sep_worker, "JOBS", str(tmp_path))
    for i, (name, mode) in enumerate([("full1", "full"), ("ana", None), ("full2", "full")]):
        (tmp_path / name).mkdir()
        p = tmp_path / name / "sep_request.json"
        p.write_text(json.dumps({"mode": mode} if mode else {}), encoding="utf-8")
        os.utime(p, (1000 + i, 1000 + i))
    assert [os.path.basename(d) for d in sep_worker.pending()] == ["ana", "full1", "full2"]


def test_admin_moves_separation_to_another_person(site, monkeypatch):
    """管理员页的"伴奏分离"也能移给别人（11-03）：从原来那个人"我的历史"的伴奏分离里拿掉、记到另一个人的伴奏分离里，不进练习记录"""
    client, tmp_path, _ = site
    jid, _ = make_job(tmp_path, status="done")
    history.add_sep(str(tmp_path), SID, jid)
    other = "f" * 32
    monkeypatch.setattr(app, "check_admin_form", lambda request, t: None)
    monkeypatch.setattr(app, "admin_snapshot", lambda jobs: "snap")
    monkeypatch.setattr(app, "admin_log", lambda *a, **k: None)
    app.admin_move(None, t="x", to=other, j=[jid])
    assert jid not in history.load(str(tmp_path), SID).get("seps", [])
    assert jid in history.load(str(tmp_path), other).get("seps", []) and jid not in history.load(str(tmp_path), other).get("jobs", [])
    assert app.read_job(jid)["owner"] == other and app.read_job(jid).get("moved_by_admin")
