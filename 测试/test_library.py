# -*- coding: utf-8 -*-
"""
谱子库（网站/library.py）同一首歌被不同人多次上传时怎么合（10-26）：
已核对的版本为准、一张图片一票（10-27 以前一人一票）、歌词只补空缺、按旋律认是不是同一首、同名不同曲另存"另一版"。不用连网站。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "看图识谱"))
import library  # noqa: E402
import score_ocr  # noqa: E402


def to_score(t, k, b, tp, v):
    return score_ocr.visual_to_score(t, k, b, tp, v)[0]


# 《我心快乐》前 8 小节（核对页格式）和一段完全不同的旋律
JOY = ["1 3", "5/1 5/1 5/1 3/1", "1/1 3/1 2", "1/1 3/1 2", "1 3", "5/1 5/1 5/1 3/1", "1/1 3/1 2/1 2/1", "1 -"]
OTHER = ["6 6", "7 1'", "2' 1'", "7 6", "3 3", "4 5", "6 5", "3 -"]


def visual(bars, lyrics=None):
    out = []
    for i, b in enumerate(bars):
        out.append(b)
        out += (lyrics or {}).get(i, [])
    return "\n".join(out)


def version(bars, person="", verified=False, t=0, lyrics=None):
    return dict(bars=list(bars), key="D", beats_per_bar=2.0, tempo=0, source=f"s{t}", time=t, person=person,
                verified=verified, lyrics={str(i): v for i, v in (lyrics or {}).items()})


def test_verified_version_wins():
    """有人核对过的版本为准：后来的识谱结果（哪怕好几份）改不动它"""
    good, bad = JOY, JOY[:-1] + ["1 - :|"]
    vs = [version(bad, "a", t=1), version(good, "b", verified=True, t=2), version(bad, "c", t=3), version(bad, "d", t=4)]
    assert library.vote(vs)[0] == good


def test_one_image_one_vote():
    """一张图片一票（10-27；以前一人一票）：同一张图（指纹一样）传三次只算一票；同一个人拍的两张不同照片算两票"""
    x, y = JOY, JOY[:2] + ["1/1 3/1 3"] + JOY[3:]
    same = [dict(version(y, "p", t=i), image="img-A") for i in (1, 2, 3)]
    assert library.vote(same + [dict(version(x, "q", t=4), image="img-B"), dict(version(x, "r", t=5), image="img-C")])[0] == x
    two_photos = [dict(version(y, "p", t=1), image="img-A"), dict(version(y, "p", t=2), image="img-D")]
    assert library.vote(two_photos + [dict(version(x, "q", t=4), image="img-B")])[0] == y


def test_lyrics_later_versions_only_fill_gaps():
    """歌词逐段挑：早的、核对过的优先；后来的识谱结果只补没有的那一段，不盖掉已有的"""
    first = version(JOY, "a", t=1, lyrics={0: ["// 词1: 我 心", "// 词2: 我 心"]})
    later = version(JOY, "b", t=2, lyrics={0: ["// 词1: 我 心", "// 词2: 灵 赞", "// 词3: 圣 灵"]})
    text = library.with_lyrics(JOY, [first, later])
    assert "// 词2: 我 心" in text and "灵 赞" not in text and "// 词3: 圣 灵" in text
    checked = version(JOY, "c", verified=True, t=3, lyrics={0: ["// 词2: 赞 美"]})
    assert "// 词2: 赞 美" in library.with_lyrics(JOY, [first, later, checked])


def test_same_melody_wrong_title_goes_to_same_song(tmp_path):
    """曲名识错了（我心快活），旋律一样：归到同一首；同名、旋律完全不同：另存"另一版"，不混在一起投票"""
    data = str(tmp_path)
    a = library.add_version(data, "我心快乐", "", "D", 2, 0, visual(JOY), "j1", to_score, person="p1")
    b = library.add_version(data, "我心快活", "", "D", 2, 0, visual(JOY[:-1] + ["1 1"]), "j2", to_score, person="p2")
    assert a == b
    c = library.add_version(data, "我心快乐", "", "D", 2, 0, visual(OTHER), "j3", to_score, person="p3")
    assert c != a
    song = json.load(open(os.path.join(data, "library", "songs", c + ".json"), encoding="utf-8"))
    assert song["title"] == "我心快乐（另一版）"
    d = library.add_version(data, "我心快乐", "", "D", 2, 0, visual(OTHER), "j4", to_score, person="p4")
    assert d == c                                            # 再传一次另一版：归到另一版


def test_verified_visual_for_reuse(tmp_path):
    """谱子库有核对过的版本时，新识谱可以直接用它（带歌词）"""
    data = str(tmp_path)
    sid = library.add_version(data, "我心快乐", "", "D", 2, 0, visual(JOY, {0: ["// 词1: 我 心"]}), "edit-j1", to_score,
                              person="p1", verified=True)
    song = json.load(open(os.path.join(data, "library", "songs", sid + ".json"), encoding="utf-8"))
    v = library.verified_visual(song)
    assert v.splitlines()[:2] == ["1 3", "// 词1: 我 心"]
    _, s2, sim, _ = library.match(data, "随便什么名字", "", visual(JOY), to_score)
    assert s2["id"] == sid and sim >= library.SAME_SONG


def test_hymn_number_is_part_of_title_but_not_of_identity():
    """诗歌本里的歌名前带编号（10-26）："387 主是我的诗歌"和"主是我的诗歌"是同一首（谱子库编号、练习记录不变）；识谱读到编号就加在歌名前"""
    assert library.song_id("387 主是我的诗歌", "") == library.song_id("主是我的诗歌", "")
    assert library.norm_title("404我心快乐") == library.norm_title("我心快乐")
    assert library.norm_title("2024") == "2024"                    # 只有数字的不当编号
    assert score_ocr.numbered_title("0394", "到主前") == "394 到主前"
    assert score_ocr.numbered_title("", "到主前") == "到主前"
    assert score_ocr.numbered_title("387", "387 主是我的诗歌") == "387 主是我的诗歌"   # 不重复加
    assert score_ocr.numbered_title("12345", "到主前") == "到主前"              # 五位数不是诗歌编号


def test_part_suffix_in_title_goes_back_to_the_same_song(tmp_path):
    """谱子库给歌名后面加了声部（"主，我邀请你（第一声部）"），编辑器保存时带回来：要认成同一首（第一声部），不另建一首（10-27）；
    11-03 以前叫"（第一行）"，以前存下的歌名带回来也认得。合唱谱来的歌一律显示声部（11-03：以前库里只有一个声部时不显示，唱别的声部的人选错）"""
    data = str(tmp_path)
    a = library.add_version(data, "主，我邀请你", "V1", "F", 4, 84, visual(JOY), "j1", to_score, person="p1")
    b = library.add_version(data, "主，我邀请你（第一声部）", "", "F", 4, 84, visual(JOY), "edit-j2", to_score, person="p2", verified="admin")
    c = library.add_version(data, "主，我邀请你（第一行）", "", "F", 4, 84, visual(JOY), "edit-j4", to_score, person="p4")
    assert a == b == c
    song = json.load(open(os.path.join(data, "library", "songs", a + ".json"), encoding="utf-8"))
    assert song["title"] == "主，我邀请你" and song["part"] == "V1" and len(song["versions"]) == 3
    d = os.path.join(data, "library", "songs")
    assert library.display_name(d, song) == "主，我邀请你（第一声部）"   # 库里只有这一个声部也标上
    other = {"id": "x" * 12, "title": "主，我邀请你（反复版）", "part": ""}
    with open(os.path.join(d, other["id"] + ".json"), "w", encoding="utf-8") as fh:
        json.dump(other, fh, ensure_ascii=False)
    assert library.display_name(d, other) == "主，我邀请你（反复版）"     # 不是合唱谱来的：不加声部
    library.add_version(data, "主，我邀请你", "V2", "F", 4, 84, visual(JOY), "j3", to_score, person="p3")
    assert sorted(n for _, n in library.songs(data)) == ["主，我邀请你（第一声部）", "主，我邀请你（第二声部）"]
    assert library.display_name(d, {"title": "盼望不熄", "part": "S"}) == "盼望不熄（女高音）"


def test_admin_confirmed_version_wins_over_later_edits():
    """管理员确认的版本（verified == "admin"，10-27）压过别人后来改过保存的版本；没有管理员确认时还是最后核对的那一版"""
    good, other = JOY, JOY[:2] + ["1/1 3/1 3"] + JOY[3:]
    vs = [version(good, "admin-p", verified="admin", t=1), version(other, "b", verified=True, t=2)]
    assert library.vote(vs)[0] == good
    assert library.vote([version(good, "a", verified=True, t=1), version(other, "b", verified=True, t=2)])[0] == other


def test_score_doubt_needs_three_people_singing_the_same_other_note(tmp_path):
    """谱子可能写错（score_doubt.py，10-27）：三个不同的人在同一个音上都唱成了同一个别的音才标；两个人不标"""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "网站"))
    import score_doubt

    def job(name, errs):                                     # errs：第 2 小节三个音扣掉偏移后的偏差
        d = tmp_path / name
        d.mkdir()
        rows = ["小节,第几遍,谱子上的音,扣掉小节整体偏移后(半音)", "1,1,1,+0.1", "1,1,3,-0.2"]
        rows += [f"2,1,{lab},{e:+.1f}" for lab, e in zip(("5", "3", "低6"), errs)]
        (d / "notes.csv").write_text("\n".join(rows), encoding="utf-8-sig")
        return str(d)
    people = [("p1", job("a", (0.1, 1.1, 0.2))), ("p2", job("b", (0.0, 0.9, -0.1))), ("p3", job("c", (0.2, 1.0, -2.1))),
              ("p4", job("d", (0, 0, 0)))]
    found = score_doubt.find(people)
    assert [(x["bar"], x["k"], x["label"], x["like"], x["n"], x["of"]) for x in found] == [(2, 2, "3", "4", 3, 4)]
    assert score_doubt.find(people[:2] + people[3:]) == []        # 只有两个人唱成 4
    more = people + [(f"q{i}", job(f"e{i}", (0, 0, 0))) for i in range(3)]
    assert score_doubt.find(more) == []                          # 7 个人里 3 个：不到一半，是难唱不是写错
    assert score_doubt.name_of(score_doubt.semitone("低6") - 2) == "低5"
