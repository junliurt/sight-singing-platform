# -*- coding: utf-8 -*-
"""
歌唱示范的原声（11-09）：按歌词认出唱了几遍、每遍从第几秒开始（app.find_lyric_starts / lyric_openings）。
用的是一段原唱真认出来的字（SenseVoice，15 秒一小段），开源版把每个字都换成了别的字（顺序、时间、认错的地方不变）：唱了 4 遍，词1、词2、（间奏）词1、词2。不用连网站。
"""
import os
import sys
import tempfile

os.environ.setdefault("SINGING_DATA", tempfile.mkdtemp())   # import app 之前：别在本机网站文件夹里建 data
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "看图识谱"))
import app  # noqa: E402

VISUAL_457 = ("5_/1 5_/1 1/1 2/1 3 -\n// 词1: 春 夏 秋 冬 风！\n// 词2: 雨 - 雪 - 风！\n"
              "3/1 5/1 3/1 2/1 1/1 2 3/1\n// 词1: 云 山 川 河 海 林 木\n// 词2: 云 山 川 河 海 林 木\n"
              "1 6_/1 7_/1 5_ -\n// 词1: 花 草 竹 石？\n// 词2: 花 草 竹 石？")
ASR_457 = ("春26.3 夏26.5 秋27.0 田27.2 园27.5 桥28.5 山28.7 川29.1 河29.3 海29.7 林29.9 木30.4 花30.7 草31.2 竹31.6 石31.9 "
           "路32.9 林33.3 木36.1 城37.4 门38.2 窗38.5 灯39.6 窗39.8 木40.4 纸41.1 笔41.3 书42.0 画42.8 琴43.0 棋44.0 茶44.5 酒44.7 "
           "米45.5 面45.7 花46.1 果46.9 林47.2 瓜47.7 川48.2 木48.6 桃49.5 雨50.9 雪51.2 李51.7 杏52.9 梅53.2 川53.5 河53.7 海54.1 "
           "林54.4 木54.8 花55.2 草55.6 竹55.9 川56.2 路57.3 林57.7 川58.2 兰58.5 菊58.9 春59.2 松59.8 柏60.4 鱼60.7 虾61.8 鸡62.2 "
           "鸭62.4 木62.7 兰63.0 牛64.1 川64.3 木64.7 木64.8 羊65.3 马66.5 鹿67.3 马73.4 春81.9 夏82.1 秋82.5 田82.8 园83.1 桥84.1 "
           "山84.3 川84.7 河84.9 海85.3 林85.5 木86.0 花86.3 草86.8 竹87.1 川89.4 猫89.8 狗90.0 窗90.3 虎91.0 窗91.3 木91.6 龙91.9 "
           "城92.9 窗93.1 花93.4 门93.8 窗94.0 凤95.2 窗95.4 木96.0 蝶96.6 田96.9 书97.5 画98.4 琴98.6 棋99.5 茶100.0 酒100.3 "
           "米101.0 面101.2 花101.7 果102.4 林102.7 瓜103.2 川103.6 川103.7 木104.1 桃105.1 花106.4 雪106.7 园107.3 杏108.5 蜂108.7 "
           "川109.1 河109.3 海109.7 林110.0 木110.3 花110.7 草111.2 竹111.5 川111.8 路112.9 林113.3 川113.7 兰114.1 菊114.4 春114.8 "
           "松115.3 柏116.0 鱼116.3 虾117.3 鸡117.7 鸭117.9 木118.2 兰118.5 牛119.6 川119.9 木120.3 羊120.9 燕121.2 马122.1 鹿122.9 "
           "牛126.3 川126.6 羊127.8 马128.9 鹿129.5")


def tokens(s):
    return [[x[0], float(x[1:])] for x in s.split()]


def test_lyric_openings_per_verse():
    """每段歌词开头：连音的"-"、标点不算"""
    assert app.lyric_openings(VISUAL_457) == [list("春夏秋冬风云山川河海"), list("雨雪风云山川河海林木")]


def test_457_was_sung_four_times():
    """认错字照样找得到：第一段开头四个字认错一个、第二段开头的字认成了别的字；第二小节以后两段一样的词不算开头"""
    starts = app.find_lyric_starts(tokens(ASR_457), app.lyric_openings(VISUAL_457))
    assert starts == [26.3, 50.9, 81.9, 106.7]


def test_one_verse_sung_once():
    """只唱了一遍：只有一个开头（网站就按原来的办法判断）"""
    one = [t for t in tokens(ASR_457) if t[1] < 50]
    assert app.find_lyric_starts(one, app.lyric_openings(VISUAL_457)) == [26.3]


def test_lyric_snap_moves_late_syllables(tmp_path, monkeypatch):
    """对完以后按歌词校正竖线（app.demo_lyric_snap）：第几遍唱第几段歌词（两段轮流）；识别出的字和竖线差 0.15 秒以上，说明可能没对准，
    挪到哪看音高（识别时间前后，从上一个音换到这个音的那一刻），不照识别的时间（识别本身前后差 0.25 秒左右）；
    识别说不对、音高说对的不动；和上一个音同音高（看不出换音）的不动"""
    import csv
    import json
    monkeypatch.setattr(app, "JOBS", str(tmp_path))
    jid = "a" * 32
    d = tmp_path / jid
    d.mkdir()
    (d / "job.json").write_text(json.dumps({"id": jid, "visual": "1 3 5 -\n// 词1: 甲 乙 丙\n// 词2: 丁 戊 己"}, ensure_ascii=False), encoding="utf-8")
    C, E, G = "261.6", "329.6", "392.0"
    rows = [("1", "1", "1", "1.00", C), ("1", "1", "3", "1.50", E), ("1", "1", "5", "2.00", G),
            ("1", "2", "1", "5.00", C), ("1", "2", "3", "5.50", E), ("1", "2", "3", "6.00", E)]
    with open(d / "notes.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["小节", "第几遍", "谱子上的音", "开始时间(秒)", "应唱(Hz)"])
        w.writerows(rows)
    sung = [(0.9, 1.7, C), (1.7, 2.0, E), (2.0, 2.6, G), (4.9, 5.8, C), (5.8, 6.6, E)]   # 实际唱的：乙晚 0.2 秒，戊晚 0.3 秒
    with open(d / "pitch.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["时间(秒)", "频率(Hz)"])
        for k in range(0, 700):
            t = k / 100
            w.writerow([f"{t:.2f}", next((f for a, b, f in sung if a <= t < b), "0")])
    (d / "lyric_times.json").write_text(json.dumps([["甲", 1.02], ["乙", 1.66], ["丙", 1.80], ["丁", 5.0], ["戊", 5.95], ["己", 6.3]],
                                                   ensure_ascii=False), encoding="utf-8")
    app.demo_lyric_snap(jid, str(d), open(os.devnull, "w"))
    got = [r["开始时间(秒)"] for r in csv.DictReader(open(d / "notes.csv", encoding="utf-8-sig"))]
    assert got == ["1.00", "1.70", "2.00", "5.00", "5.80", "6.00"]


def _job(tmp_path, jid, **kw):
    import json
    d = tmp_path / jid
    d.mkdir()
    (d / "job.json").write_text(json.dumps(dict(id=jid, **kw), ensure_ascii=False), encoding="utf-8")


def test_not_self_label_and_group(tmp_path, monkeypatch):
    """不是本人的录音（11-09）：显示"不是本人（备注）"；从练习组里拿出来，剩下不到两次就不算组"""
    import json
    monkeypatch.setattr(app, "JOBS", str(tmp_path))
    monkeypatch.setattr(app, "GROUPS", str(tmp_path / "groups"))
    a, b = "a" * 32, "b" * 32
    _job(tmp_path, a, group=a)
    _job(tmp_path, b, group=a, not_self="原唱，女声")
    (tmp_path / "groups").mkdir()
    (tmp_path / "groups" / (a + ".json")).write_text(json.dumps({"jobs": [a, b]}), encoding="utf-8")
    assert app.not_self_text(app.read_job(b)) == "不是本人（原唱，女声）"
    assert app.not_self_text(app.read_job(a)) == ""
    app.group_remove(b)
    assert app.read_job(a).get("group") is None and app.read_job(b).get("group") is None
    assert not (tmp_path / "groups" / (a + ".json")).exists()


def test_auto_join_skips_not_self(tmp_path, monkeypatch):
    """首页上传同一首歌：不接到"不是本人"的那一次后面"""
    monkeypatch.setattr(app, "JOBS", str(tmp_path))
    old, other, new = "a" * 32, "b" * 32, "c" * 32
    _job(tmp_path, old, status="done", created=1, title="394 到主前", owner="o")
    _job(tmp_path, other, status="done", created=2, title="394 到主前", owner="o", not_self="原唱，女声")
    _job(tmp_path, new, status="queued", created=3, title="394 到主前", owner="o")
    monkeypatch.setattr(app, "person_jobs", lambda sid: [old, other, new])
    monkeypatch.setattr(app, "song_key", lambda job: job.get("title"))
    app.auto_join(new)
    assert app.read_job(new).get("join_to") == old


def _peak_hz(path):
    import subprocess
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    y = np.frombuffer(raw, dtype=np.float32)
    seg = y[len(y) // 4: len(y) * 3 // 4]
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    return float(np.argmax(spec) * 16000 / len(seg)), len(y) / 16000


def test_transpose_up_two_semitones(tmp_path, monkeypatch):
    """音频工具·歌曲移调（11-09）：440 Hz 升高 2 个半音 → 493.9 Hz，长度不变；页面上的文件名、历史里的名字"""
    import shutil
    import subprocess
    if not shutil.which("ffmpeg"):
        import pytest
        pytest.skip("没有 ffmpeg")
    monkeypatch.setattr(app, "JOBS", str(tmp_path))
    jid = "d" * 32
    d = tmp_path / jid
    _job(tmp_path, jid, sep_only=True, tool="transpose", semis=2, file="input.wav", orig_name="到主前 原唱.mp3", audio_sec=4.0)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-ac", "2", str(d / "input.wav")], check=True)
    app.run_separate(jid)
    job = app.read_job(jid)
    assert job["status"] == "done", open(d / "log.txt", encoding="utf-8").read()
    hz, sec = _peak_hz(str(d / "shifted.mp3"))
    assert abs(hz - 440 * 2 ** (2 / 12)) < 3 and abs(sec - 4.0) < 0.2
    assert app.sep_file_name(job, "shift") == "到主前_原唱_升高2个半音.mp3"
    assert app.tool_label(job) == "到主前 原唱（升高 2 个半音）"


def test_transpose_bad_semis_is_error(tmp_path, monkeypatch):
    """半音数不对（0、超过 6）：不做，标出错"""
    monkeypatch.setattr(app, "JOBS", str(tmp_path))
    jid = "e" * 32
    _job(tmp_path, jid, sep_only=True, tool="transpose", semis=9, file="input.wav", orig_name="x.mp3")
    app.run_separate(jid)
    assert app.read_job(jid)["status"] == "error"
