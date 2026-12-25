# -*- coding: utf-8 -*-
"""录音和谱子对不上（app.score_mismatch），不用连网站：唱准率低于门槛就算对不上，门槛平时 50%，
另有迹象（没测到的音超过 12%，或比这首歌以前那一次低了 30 个百分点以上）时放宽到 65%。
10-26：《到主前》的录音配了《我心快乐》的谱，唱准 37%、没测到只有 2%，以前只认"不到 65% 且没测到多"，就没提示"""
import os
import tempfile

os.environ.setdefault("SINGING_DATA", tempfile.mkdtemp())   # import app 之前：别在本机网站文件夹里建 data
import app  # noqa: E402
import pytest  # noqa: E402


@pytest.mark.parametrize("pct, miss, prev, warn", [
    (0.37, 0.02, None, True),     # 到主前的录音配我心快乐的谱：对齐铺满了，没测到的很少
    (0.24, 0.24, None, True),     # 快嘴的录音配主是我的诗歌（10-19）
    (0.60, 0.25, None, True),     # 没测到的多：门槛放宽到 65%
    (0.70, 0.30, None, False),    # 没测到的多，但唱准超过 65%
    (0.55, 0.05, 0.95, True),     # 比以前那一次低了 40 个百分点：门槛放宽到 65%
    (0.60, 0.05, 0.80, False),    # 只低了 20 个百分点：门槛还是 50%
    (0.63, 0.11, None, False),    # 真唱主是我的诗歌、唱得吃力：不能误伤
    (0.97, 0.01, None, False),
    (None, None, None, False),    # 一个音都没测到：不判断
])
def test_score_mismatch(pct, miss, prev, warn):
    assert app.score_mismatch(pct, miss, prev) is warn


def test_same_rule_as_before():
    """新写法（一个门槛，按迹象取 50% 或 65%）和改之前两处的判断逐点一样（只多了"唱准不到一半"）"""
    for p in range(0, 101):
        for m in range(0, 101, 2):
            for prev in (None, 0.2, 0.5, 0.8, 1.0):
                pct, miss = p / 100, m / 100
                old_page = pct < 0.5 or (pct < 0.65 and miss > 0.12)
                old_same = old_page or (pct < 0.65 and prev is not None and prev - pct >= 0.30)
                assert app.score_mismatch(pct, miss) == old_page
                assert app.score_mismatch(pct, miss, prev) == old_same


@pytest.mark.parametrize("gap, pct, miss, warn", [
    (0.05, 0.37, 0.02, True),     # 到主前的录音配我心快乐的谱：正确顺序和打乱的差不多
    (0.05, 0.94, 0.03, True),     # 唱准率看着高，旋律走向对不上也算（主要看 fit）
    (0.42, 0.63, 0.11, False),    # 唱得吃力的真唱：正确顺序明显好，不误伤
    (0.25, 0.45, 0.05, True),     # 拿不准（20%–30%）：唱准率也低才算
    (0.25, 0.90, 0.05, False),
    (None, 0.37, 0.02, True),     # 没有 fit（带伴奏、以前的结果）：照旧只看唱准率
    (None, 0.97, 0.01, False),
])
def test_recording_mismatch(gap, pct, miss, warn):
    """录音和谱子对不上（10-26）：主要看和打乱顺序的谱子比（score_fit.py 的 gap），唱准率是辅助"""
    assert app.recording_mismatch(None if gap is None else {"gap": gap}, pct, miss) is warn


def test_demo_wait_estimate_follows_measured_times(tmp_path):
    """AI 示范"大约还要几秒"（10-27）：按卷积算法改了以后的实测估（80 秒的歌：普通声音单独 8–9 秒，克隆 16–19 秒），
    同时做几份时每份变慢；以前一律"15 秒 + 歌长 × 0.2"，《到主前》写 28 秒、实际 15 秒就好"""
    assert 8 <= app.svs_one_secs("fixed_d3", 83) <= 12
    assert app.svs_one_secs("fixed_d3_lyr", 83) > app.svs_one_secs("fixed_d3", 83)
    assert 16 <= app.svs_one_secs("clone_mine_lyr", 83) <= 24
    assert app.svs_crowd(1) == 1 and 1.5 <= app.svs_crowd(2) <= 2
    d = tmp_path / "job"
    d.mkdir()
    (d / "svs_var_fixed_d3.json").write_text("{}", encoding="utf-8")
    old_jobs, app.JOBS = app.JOBS, str(tmp_path)
    try:
        e = app.svs_eta(str(d), ["fixed_d3"], [[34, 1, 0, 80.0]])["fixed_d3"]
    finally:
        app.JOBS = old_jobs
    assert 8 <= e["est"] <= 15, e


def test_singing_left_outside_the_score_means_wrong_score(tmp_path, monkeypatch):
    """录音里唱的地方有一大段不在分析到的音附近（app.uncovered_singing，10-28）：学员甲照反复版唱了 212 秒，选的是原谱，
    只对上第 9–14 小节（35–53 秒）——这样的超过门槛；整段都对上的是 0。同一个录音文件按别的谱子对上了的，找得到（same_recording_results）"""
    import json

    def job(name, note_times, sung=(8.5, 210.0), md5="m1", title="主，我邀请你"):
        d = tmp_path / name
        d.mkdir()
        (d / "notes.csv").write_text("小节,第几遍,谱子上的音,开始时间(秒)\n" + "".join(f"1,1,1,{t:.2f}\n" for t in note_times), encoding="utf-8-sig")
        frames = [f"{sung[0] + k * 0.0058:.3f},400.0,G4,0.9\n" for k in range(int((sung[1] - sung[0]) / 0.0058))]
        (d / "pitch.csv").write_text("时间(秒),频率(Hz),音名,置信度\n" + "".join(frames), encoding="utf-8-sig")
        (d / "job.json").write_text(json.dumps(dict(id=name, status="done", audio_md5=md5, custom_score=True, title=title, score_title=title, created=1.0),
                                               ensure_ascii=False), encoding="utf-8")
        return str(d)
    wrong = job("wrong", [35.5 + 0.6 * k for k in range(30)])
    sec, frac = app.uncovered_singing(wrong)
    assert frac > app.UNCOVERED_FRAC and sec > app.UNCOVERED_SEC and frac > 0.85
    right = job("right", [8.6 + 0.68 * k for k in range(295)], title="主，我邀请你（老师乙录音转谱反复版）")
    assert app.uncovered_singing(right)[1] == 0.0
    monkeypatch.setattr(app, "JOBS", str(tmp_path))
    assert [(a, s) for a, s, _ in app.same_recording_results("wrong", {"audio_md5": "m1"})] == [("right", "主，我邀请你（老师乙录音转谱反复版）")]


def test_trial_copy_stays_out_of_lists(tmp_path, monkeypatch):
    """试算的副本（app.TRIALS，10-30）：同一个录音文件也不算"同一段录音按别的谱子分析的结果"；管理员页按原结果找得到它（trial_copies）"""
    import json
    for name, extra in (("orig", {}), ("copy", {"trial_of": "orig", "trial": "vibrato"})):
        d = tmp_path / name
        d.mkdir()
        (d / "job.json").write_text(json.dumps(dict(id=name, status="done", audio_md5="m1", uncovered=[0, 0.0], **extra)), encoding="utf-8")
    monkeypatch.setattr(app, "JOBS", str(tmp_path))
    app._trials.clear()
    assert app.same_recording_results("orig", {"audio_md5": "m1"}) == []
    assert app.trial_copies() == {"orig": [("copy", "vibrato")]}
