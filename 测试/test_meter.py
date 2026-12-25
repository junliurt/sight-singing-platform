# -*- coding: utf-8 -*-
"""6/8、9/8、12/8 拍（12-15，《76 马槽圣婴》9/8 拍，每小节 4.5 拍都标红）：每小节几拍算得对、编辑器保存不改成 4 拍，不用连网站"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "看图识谱"), os.path.join(ROOT, "网站"), ROOT]
import analyze_singing as A  # noqa: E402
import score_edit  # noqa: E402
import score_ocr  # noqa: E402

NINE = "1/1 3/1 5/1 1'. 2'.\n7/1 6/1 5/1 6. 5.\n1/1 2/1 3/1 5. 6.\n2/1 3/1 2/1 1. 1."


@pytest.mark.parametrize("meter, beats", [(2, 2), (3, 3), (4, 4), (6, 3), (9, 4.5), (12, 6)])
def test_bar_beats(meter, beats):
    assert A.bar_beats(meter) == beats


def test_nine_eight_score_has_no_beat_problems(tmp_path):
    text, problems, beats = score_ocr.visual_to_score("马槽圣婴", "C", 9.0, 0, NINE)
    assert problems == [] and all(ok for _, _, ok in beats)
    assert "beats_per_bar: 9\n" in text                       # 谱子里照写拍号，用的时候再换算
    p = tmp_path / "s.score.txt"
    p.write_text(text, encoding="utf-8")
    assert A.parse_score(str(p))[1] == 4.5


def test_wrong_bar_is_still_reported_in_nine_eight():
    _, problems, _ = score_ocr.visual_to_score("x", "C", 9.0, 0, NINE.replace("7/1 6/1 5/1 6. 5.", "7/1 6/1 6. 5."))
    assert problems == ["第2小节一共 4 拍，应该是 4.5 拍"]


@pytest.mark.parametrize("meter", [6, 9, 12])
def test_editor_keeps_compound_meter(tmp_path, meter):
    p = tmp_path / "s.score.txt"
    p.write_text(score_ocr.visual_to_score("x", "C", meter, 0, NINE)[0], encoding="utf-8")
    data, err = score_edit.clean(score_edit.score_json(str(p)))
    assert not err and data["meta"]["beats_per_bar"] == meter
    assert f"beats_per_bar: {meter}\n" in score_edit.data_to_score(data)
