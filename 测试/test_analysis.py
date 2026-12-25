# -*- coding: utf-8 -*-
"""
测分析算法本身（10-22）：用"标准答案已知的录音"（synth.py 按谱子合成，故意唱错几处）喂给 analyze_singing.py，
看它测出来的和我们故意放进去的是不是一样。

两种演唱（等价类：女声 / 男声，谱上的速度 / 慢一些），各放四类错误：
  - 一个音唱得明显不准（超过 1.2 个半音，谱上红色）
  - 一个音偏一点点（0.4：不到 0.55 个半音，应该算唱准；0.6：谱上黄色，10-28 起算唱偏）
  - 只有一个小节一起唱偏、前后都准（10-26 起算这几个音唱错了："扣掉小节整体偏移后"约等于偏的量）
  - 连着三个小节一起唱偏（心里的"1"变了："偏差"约等于偏的量，"扣掉小节整体偏移后"约等于 0）
每种演唱要分析一遍（约 75 秒），所以标成 slow；只想快快跑一遍时用 -m "not slow" 排除。
"""
import os
import re

import pytest

from synth import SCORE, analyse, num, synth

pytestmark = pytest.mark.slow

CASES = {
    # 名字: (唱的"1"多少 Hz, 速度, 唱错的音 {(小节, 第几遍, 第几个有音高的音): 半音},
    #        只有一个小节唱偏 {(小节, 第几遍): 半音}, 连着几个小节唱偏 {(小节, 第几遍): 半音})
    # 男声第 7 小节有 7 个音、前后两小节一共 5 个：音多的小节也不能自己就算成"附近的整体偏移"
    # 练习曲一第 5–12 小节反复：女声连着偏的 8–11 小节在第一遍里，时间上挨着；男声第 10 小节唱错的是第二遍
    # 连着几个小节唱偏是慢慢偏过去、慢慢回来（10-27 起）：一下子偏 1 个半音、几小节后又一下子回来，是"调突然变了又回来"，算唱错（key_slips）
    "女声": (392.00, 96, {(3, 1, 1): 1.0, (5, 1, 2): 0.4}, {(17, 1): -1.0}, {(8, 1): 0.5, (9, 1): 1.0, (10, 1): 1.0, (11, 1): 0.5}),
    "男声": (196.00, 80, {(10, 2, 0): -1.5, (2, 1, 3): 0.6}, {(7, 1): 1.0}, {(15, 1): -0.5, (16, 1): -1.0, (17, 1): -1.0, (18, 1): -0.5}),
}


@pytest.fixture(scope="module", params=list(CASES))
def analysed(request, tmp_path_factory):
    """合成一段演唱、跑一遍分析，把"标准答案"和分析结果一起交给测试（每种演唱只跑一次，几条测试共用）"""
    name = request.param
    one_hz, bpm, note_dev, bar_shift, drift = CASES[name]
    d = tmp_path_factory.mktemp(name)
    wav = os.path.join(d, "sing.wav")
    truth = synth(SCORE, wav, one_hz=one_hz, bpm=bpm, note_dev=note_dev, bar_shift={**bar_shift, **drift})
    rows, report = analyse(wav, os.path.join(d, "out"))
    return dict(name=name, one_hz=one_hz, bpm=bpm, truth=truth, rows=rows, report=report, out=os.path.join(d, "out"))


def test_every_note_is_found(analysed):
    """谱子上每个有音高的音，结果里都有一行"""
    assert len(analysed["rows"]) == len(analysed["truth"])


def test_the_key_is_found(analysed):
    """测出的"1"对：第一个音是 1，应唱的频率就是唱的"1" """
    expected = analysed["one_hz"]
    assert num(analysed["rows"][(1, 1, 0)]["应唱(Hz)"]) == pytest.approx(expected, rel=0.01)


def test_the_tempo_is_found(analysed):
    m = re.search(r"速度：约 \*\*每分钟 (\d+) 拍", analysed["report"])
    assert m and abs(int(m.group(1)) - analysed["bpm"]) <= 3, f"测出的速度不对：{m and m.group(1)}，应该约 {analysed['bpm']}"


def test_notes_sung_right_measure_near_zero(analysed):
    """没改过的音，偏差都应该接近 0（允许极个别的音因为切分不准差一点）"""
    good = [t for t in analysed["truth"] if t[3] == 0]
    bad = [t for t in good if abs(num(analysed["rows"][t[:3]]["偏差(半音)"]) or 0) > 0.25]
    assert len(bad) <= len(good) * 0.02, f"{len(bad)} 个本来唱准的音被测偏了：{bad[:5]}"


def test_wrong_notes_are_measured_right(analysed):
    """故意唱偏的音：测出的偏差和放进去的一样（±0.25 个半音）"""
    for t in analysed["truth"]:
        if t[3]:
            got = num(analysed["rows"][t[:3]]["偏差(半音)"])
            assert got == pytest.approx(t[3], abs=0.25), f"第 {t[0]} 小节第 {t[1]} 遍第 {t[2] + 1} 个音：放了 {t[3]:+}，测出 {got}"


def test_small_slips_still_count_as_right(analysed):
    """偏不到 0.55 个半音的音（0.4）算唱准：报告里不该把它列成唱错（10-28 起门槛 0.55，和"唱准"扣分、谱上的黄色一样）"""
    note_dev = CASES[analysed["name"]][2]
    for (no, pas, k), dev in note_dev.items():
        if abs(dev) < 0.55:
            idev = num(analysed["rows"][(no, pas, k)]["扣掉小节整体偏移后(半音)"])
            assert abs(idev) < 0.55, f"第 {no} 小节第 {k + 1} 个音只偏了 {dev}，不该算唱错（测出 {idev}）"


def bar_rows(analysed, no, pas):
    rows = [r for (b, p, k), r in analysed["rows"].items() if (b, p) == (no, pas)]
    assert rows
    return rows


def test_single_bar_shift_counts_as_wrong(analysed):
    """只有一个小节一起唱偏、前后的小节都准（10-26 起）：这几个音就是唱错了——
    扣掉附近（这一小节和前后各一小节）的整体偏移后，偏差还约等于偏的量。
    以前只扣这一小节自己的偏移，约等于 0，《我心快乐》第 12 小节两个 5 唱低了就没算错，准的 3 反倒成了"偏高" """
    for (no, pas), shift in CASES[analysed["name"]][3].items():
        for r in bar_rows(analysed, no, pas):
            assert num(r["偏差(半音)"]) == pytest.approx(shift, abs=0.25)
            assert num(r["扣掉小节整体偏移后(半音)"]) == pytest.approx(shift, abs=0.3)


def test_drift_over_bars_is_taken_out(analysed):
    """连着几个小节一起唱偏（心里的"1"变了）：每个音的"偏差"约等于偏的量，"扣掉小节整体偏移后"约等于 0——
    这样网站才能分清"这一段整体跑调了"和"这个音唱错了" """
    for (no, pas), shift in CASES[analysed["name"]][4].items():
        for r in bar_rows(analysed, no, pas):
            assert num(r["偏差(半音)"]) == pytest.approx(shift, abs=0.25)
            assert abs(num(r["扣掉小节整体偏移后(半音)"])) <= 0.25


def test_score_fit_tells_right_and_wrong_score(analysed):
    """录音和谱子对不对得上（score_fit.py，10-26）：对的谱子，正确顺序比打乱小节顺序的好得多；
    拿练习曲二的谱子去配练习曲一的录音，和打乱的差不多（网站上 gap < 0.20 就提示"录音和谱子好像对不上"）"""
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import score_fit
    right = score_fit.fit(analysed["out"], SCORE)["gap"]
    assert right > 0.3, f"对的谱子 gap 只有 {right}"
    # 配错的谱子：notes.csv 是按练习曲一分析的，音数对不上，不能走"和这次分析一样的谱子"那道检查，直接比
    wrong_score = os.path.join(os.path.dirname(os.path.abspath(__file__)), "练习曲二.score.txt")
    import numpy as np
    import analyze_singing as A
    z = np.load(os.path.join(analysed["out"], "_pitch_cache.npz"))
    bm = A.observed_grid(z["t"], z["f0"], z["prob"], 0.02)[1][::score_fit.DOWN]
    band = int(A.BAND / (A.GRID_T * score_fit.DOWN))
    ex = A.parse_score(wrong_score)[2]
    rng = np.random.default_rng(0)
    real = score_fit.best_cost(bm, ex, band)
    shuf = np.mean([score_fit.best_cost(bm, [ex[i] for i in rng.permutation(len(ex))], band) for _ in range(10)])
    assert 1 - real / shuf < 0.2, f"配错的谱子 gap 是 {1 - real / shuf:.2f}"


def test_accompanied_start_after_spoken_intro():
    """有伴奏时从伴奏的哪一拍开始唱（10-27）：《到主前》原唱开头先报幕、再弹前奏，约 20 秒才开始唱；
    以前只在第一次出声的地方前后几拍里找，报幕被当成开始唱，整份谱子早了 21 秒。现在停顿以后又出声的地方也当可能的开头"""
    import sys
    import numpy as np
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import analyze_singing as A
    _, bpb, ex = A.parse_score(os.path.join(os.path.dirname(os.path.abspath(__file__)), "练习曲二.score.txt"))
    _, _, total, notes = A.build_expected(ex)
    step, start = 0.6, 30                                    # 每拍 0.6 秒；从伴奏的第 31 拍（18 秒）开始唱
    beats = np.arange(0, (start + total + 8) * step, step)
    bt = np.arange(0, beats[-1], A.GRID_T)
    rel, _ = A.beat_grid(notes, total, A.beat_positions(bt, beats), start)
    bm = rel + 62                                            # 唱得准，"1" = MIDI 62；休止的格子是 nan
    talk = (bt >= 0.5) & (bt < 7)                            # 报幕：说话也测得出"音高"，乱跳
    bm[talk] = 57 + np.random.default_rng(1).normal(0, 3, talk.sum())
    key = A.align_beats(bt, bm, notes, total, None, beats, bpb, log=lambda *a: None)
    assert A.align_beats.info["start_beat"] == start
    assert key == pytest.approx(62, abs=0.2)


def test_whole_song_sung_twice_unaccompanied(tmp_path):
    """整首清唱了两遍、中间停 4 秒（10-27）：谱子头加 passes: 2，一遍一遍地对，第二遍从谱子第 1 小节重新对起。
    第二遍第 5 小节第一个音唱高 2 个半音：要记在"第 2 遍"上，第一遍同一个音是准的；速度不被中间的停顿拉慢"""
    import re
    import numpy as np
    import soundfile as sf
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "练习曲二.score.txt")
    synth(src, str(tmp_path / "one.wav"), one_hz=293.66, bpm=80)
    synth(src, str(tmp_path / "two.wav"), one_hz=293.66, bpm=80, note_dev={(5, 1, 0): 2.0})
    a, sr = sf.read(str(tmp_path / "one.wav"))
    b, _ = sf.read(str(tmp_path / "two.wav"))
    sf.write(str(tmp_path / "both.wav"), np.concatenate([a, np.zeros(4 * sr), b]), sr)
    sc = tmp_path / "twice.score.txt"
    sc.write_text("passes: 2\n" + open(src, encoding="utf-8").read(), encoding="utf-8")
    rows, report = analyse(str(tmp_path / "both.wav"), str(tmp_path / "out"), str(sc))
    assert {k[1] for k in rows} == {1, 2}
    assert abs(num(rows[(5, 1, 0)]["偏差(半音)"])) <= 0.3
    assert num(rows[(5, 2, 0)]["偏差(半音)"]) == pytest.approx(2.0, abs=0.3)
    assert num(rows[(1, 2, 0)]["开始时间(秒)"]) > len(a) / sr + 3        # 第二遍从停顿以后开始
    assert int(re.search(r"每分钟 (\d+) 拍", report).group(1)) == pytest.approx(80, abs=4)


def test_whole_song_sung_twice_with_accompaniment_interlude():
    """有伴奏、整首唱了两遍、中间间奏 8 拍（10-27）：第二遍要从间奏以后的第 1 小节重新找开头"""
    import sys
    import numpy as np
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import analyze_singing as A
    sc = os.path.join(os.path.dirname(os.path.abspath(__file__)), "练习曲二.score.txt")
    _, bpb, ex = A.parse_score(sc)
    _, _, total, notes1 = A.build_expected(ex)
    step, s1 = 0.6, 6
    s2 = s1 + int(total) + 8                                 # 第二遍：唱完第一遍、间奏 8 拍以后
    beats = np.arange(0, (s2 + total + 6) * step, step)
    bt = np.arange(0, beats[-1], A.GRID_T)
    pos = A.beat_positions(bt, beats)
    bm = np.full(len(bt), np.nan)
    for s in (s1, s2):
        rel, _ = A.beat_grid(notes1, total, pos, s)
        bm[~np.isnan(rel)] = rel[~np.isnan(rel)] + 62
    _, _, total2, notes = A.build_expected(ex + [(no, 2, ns) for no, _, ns in ex])
    key, infos = A.align_beats_passes(bt, bm, notes, total2, None, beats, bpb, 2)
    assert [i["start_beat"] for i in infos] == [s1, s2]
    assert key == pytest.approx(62, abs=0.2)
    assert all(n["beat"] == m["beat"] for n, m in zip(notes, A.build_expected(ex + [(no, 2, ns) for no, _, ns in ex])[3]))   # 拍子位置挪回来了
