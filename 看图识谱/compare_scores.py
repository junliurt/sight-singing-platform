# -*- coding: utf-8 -*-
"""把识别出的谱子和标准答案逐个音比较。用法：python compare_scores.py 标准答案.score.txt 识别结果.score.txt"""
import difflib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analyze_singing as A  # noqa: E402


def notes_of(path):
    """展开反复后的全部音（含休止），每个音 (相对 1 的半音数或 None, 拍数)"""
    title, bpb, expanded = A.parse_score(path)
    out = []
    for no, pas, ns in expanded:
        for lab, rel, beats in ns:
            out.append((rel, round(beats, 3)))
    return out, len(expanded), A.score_meta(path)


def compare(gt_path, pred_path):
    gt, gt_bars, gt_meta = notes_of(gt_path)
    try:
        pr, pr_bars, pr_meta = notes_of(pred_path)
    except Exception as e:
        return dict(error=str(e))
    tok = lambda s: [f"{r}:{b}" for r, b in s]
    full = difflib.SequenceMatcher(None, tok(gt), tok(pr), autojunk=False)
    pitch = difflib.SequenceMatcher(None, [str(r) for r, _ in gt], [str(r) for r, _ in pr], autojunk=False)
    m_full = sum(b.size for b in full.get_matching_blocks())
    m_pitch = sum(b.size for b in pitch.get_matching_blocks())
    # 分母取两者中较多的：漏掉的音和多出来的音都扣分（以前只除以标准答案的音数，多认出一堆垃圾也不扣分）
    denom = max(len(gt), len(pr))
    return dict(gt_notes=len(gt), pred_notes=len(pr), gt_bars=gt_bars, pred_bars=pr_bars,
                exact=m_full / denom, pitch_only=m_pitch / denom,
                meta={k: pr_meta.get(k) for k in ("key", "beats_per_bar", "tempo")})


if __name__ == "__main__":
    r = compare(sys.argv[1], sys.argv[2])
    if "error" in r:
        print("无法读取识别结果：", r["error"])
    else:
        print(f"标准答案 {r['gt_notes']} 个音 / {r['gt_bars']} 小节（展开后）；识别出 {r['pred_notes']} 个音 / {r['pred_bars']} 小节")
        print(f"音高+时值都对：{r['exact'] * 100:.1f}%　只看音高：{r['pitch_only'] * 100:.1f}%　调号/拍号/速度：{r['meta']}")
