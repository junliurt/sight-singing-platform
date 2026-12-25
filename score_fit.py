# -*- coding: utf-8 -*-
"""
录音和谱子对不对得上（10-26）：和"打乱小节顺序的同一份谱子"比。

是这首歌：谱子的正确顺序比打乱的对得好得多——哪怕唱得不准，旋律的起伏走向也跟着谱子；
唱的是别的歌、选错了谱子：正确顺序和打乱的差不多，反正都对不上。
不需要谱子库里有正确的谱子（新谱子、新录音也能判断），也基本不受唱得准不准影响。
以前只看唱准率（唱得差和选错谱子分不开），《到主前》的录音配《我心快乐》的谱子就没认出来（开发过程记录 7.149、7.150）。

做法：录音的音高（分析时存的 _pitch_cache.npz）和谱子对齐（analyze_singing 的 DTW，各自在 ±4 个半音里找最合适的调），
正确顺序一次、打乱小节顺序 N_SHUF 次，比对齐代价：gap = 1 − 正确顺序的代价 ÷ 打乱的平均代价。
10-26 用 70 段录音试：真唱这首歌的 gap 0.28–0.85（唱准只有 63% 的也有 0.42），配错谱的 −0.05–0.10。
假设从头唱到尾、速度大致均匀：带伴奏的录音（有前奏、间奏）不适用，网站不给它算。

用法：python score_fit.py <结果文件夹> <谱子文件> [--start 秒]
输出一行 JSON：{"gap": 0.62, "z": 12.8, "bars": 33}；算不了（小节太少、没有音高、谱子和这次分析的对不上）输出 {"gap": null, "why": …}
"""
import argparse
import json
import os
import re
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import analyze_singing as A  # noqa: E402

N_SHUF = 20          # 打乱几次
DOWN = 2             # 时间格放粗一倍（60 毫秒）：同一段录音内部比较，公平，快 4 倍
MIN_BARS = 6         # 小节太少，打乱了也和原来差不多，判断不了


def best_cost(bm, expanded, band):
    """这个顺序的谱子和录音对齐的代价（在 ±4 个半音里找最合适的调；越小越好）"""
    units, ubeats, total_beats, notes = A.build_expected(expanded)
    rel, nidx = A.expected_grid(notes, total_beats, len(bm))
    med = np.nanmedian(bm) - np.nanmedian(rel)
    return min(A.dtw_cost(bm, rel, k, band)[0] for k in np.arange(med - 4, med + 4.01, 0.5))


def matching_score(job_dir, score):
    """展开后音数和这次分析结果（notes.csv）一样的谱子：谱子库的谱子事后可能改过（加了反复），去掉反复再试一次；都对不上返回 None"""
    count = lambda ex: sum(1 for _, _, ns in ex for n in ns if n[1] is not None)
    expanded = A.parse_score(score)[2]
    try:
        with open(os.path.join(job_dir, "notes.csv"), encoding="utf-8-sig") as fh:
            n_csv = sum(1 for _ in fh) - 1
    except OSError:
        return expanded
    if count(expanded) == n_csv:
        return expanded
    with tempfile.NamedTemporaryFile("w", suffix=".score.txt", delete=False, encoding="utf-8") as fh:
        fh.write(re.sub(r"\|:|:\|", "", open(score, encoding="utf-8").read()))
    try:
        expanded = A.parse_score(fh.name)[2]
    finally:
        os.remove(fh.name)
    return expanded if count(expanded) == n_csv else None


def fit(job_dir, score, start=None):
    expanded = matching_score(job_dir, score)
    if expanded is None:
        return {"gap": None, "why": "谱子和这次分析用的对不上"}
    # 清唱对齐另选了开头、带了间奏（analyze_singing 写的 align.json，10-28）：这里也按同样的开头、同样带间奏的音比，
    # 不然又从第一次出声（开头很轻的钢琴）铺、间奏不占时间，正确顺序也对不上（audio.mp3 只有 15%，结果页说"录音和谱子好像对不上"）
    try:
        info = json.load(open(os.path.join(job_dir, "align.json"), encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    if info.get("start") is not None:
        start = max(float(start or 0), float(info["start"]) - 0.5)
    if info.get("inner"):
        full = A.parse_score(score, mute_notes=True)[2]
        expanded = [e for e, c in zip(full, A.parse_score.mute_cat) if c in (None, "inner")]
    if len(expanded) < MIN_BARS:
        return {"gap": None, "why": f"只有 {len(expanded)} 个小节"}
    z = np.load(os.path.join(job_dir, "_pitch_cache.npz"))
    t, f0, prob = z["t"], z["f0"].copy(), z["prob"]
    if start:
        f0[t < float(start)] = np.nan
    bm = A.observed_grid(t, f0, prob, 0.02)[1][::DOWN]
    if np.sum(~np.isnan(bm)) < 20:
        return {"gap": None, "why": "几乎没测到音高"}
    band = int(A.BAND / (A.GRID_T * DOWN))
    real = best_cost(bm, expanded, band)
    rng = np.random.default_rng(0)                         # 固定的随机数：同一段录音每次算出来一样
    shuf = []
    for _ in range(N_SHUF):
        perm = rng.permutation(len(expanded))
        if (perm == np.arange(len(expanded))).all():
            perm = perm[::-1]
        shuf.append(best_cost(bm, [expanded[i] for i in perm], band))
    shuf = np.array(shuf)
    return {"gap": round(float(1 - real / shuf.mean()), 3), "z": round(float((shuf.mean() - real) / (shuf.std() + 1e-9)), 1),
            "bars": len(expanded)}


def part_costs(job_dir, scores, start=None, bars=None):
    """合唱谱唱的是哪个声部（11-03）：录音和每个声部的谱子各对齐一次（和 best_cost 一样，在 ±4 个半音里找最合适的调），
    返回 {声部: 代价}，越小越像在唱这个声部。scores = {声部: 谱子文件}（各声部小节一一对应）；bars = (从第几小节, 到第几小节)：只唱了一段时只比这一段。
    《感谢诗》唱第二声部的录音：第二声部 4870、第一声部 5323（高 9%）；《盼望不熄》唱女高音的前 30 小节：女高 2008、女低 2022（这一段两个声部几乎一样）、
    男高 2316、男低 2334。不需要伴奏、不需要唱准，只看旋律的起伏跟着哪个声部"""
    try:
        info = json.load(open(os.path.join(job_dir, "align.json"), encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    if info.get("start") is not None:
        start = max(float(start or 0), float(info["start"]) - 0.5)
    z = np.load(os.path.join(job_dir, "_pitch_cache.npz"))
    t, f0, prob = z["t"], z["f0"].copy(), z["prob"]
    if start:
        f0[t < float(start)] = np.nan
    bm = A.observed_grid(t, f0, prob, 0.02)[1][::DOWN]
    if np.sum(~np.isnan(bm)) < 20:
        return {}
    band = int(A.BAND / (A.GRID_T * DOWN))
    out = {}
    for part, score in scores.items():
        if info.get("inner"):
            full = A.parse_score(score, mute_notes=True)[2]
            expanded = [e for e, c in zip(full, A.parse_score.mute_cat) if c in (None, "inner")]
        else:
            expanded = A.parse_score(score)[2]
        if bars:
            expanded = [e for e in expanded if bars[0] <= e[0] <= bars[1]]
        if len(expanded) >= 2:
            out[part] = round(float(best_cost(bm, expanded, band)), 2)
    return out


def main():
    ap = argparse.ArgumentParser(description="录音和谱子对不对得上：和打乱小节顺序的同一份谱子比")
    ap.add_argument("job_dir", help="分析结果文件夹（里面有 _pitch_cache.npz、notes.csv）")
    ap.add_argument("score", nargs="?", default="", help="谱子文件（算 --part 时不用）")
    ap.add_argument("--start", type=float, help="从第几秒开始分析（和 analyze_singing.py 的 --start 一样）")
    ap.add_argument("--part", action="append", default=[], help="合唱谱各声部：声部=谱子文件（可以写几次；写了就改算 part_costs，score 不用）")
    ap.add_argument("--bars", help="只唱了一段：从第几小节-到第几小节")
    args = ap.parse_args()
    if args.part:
        bars = tuple(int(x) for x in args.bars.split("-")) if args.bars else None
        print(json.dumps(part_costs(args.job_dir, dict(p.split("=", 1) for p in args.part), args.start, bars), ensure_ascii=False))
        return
    print(json.dumps(fit(args.job_dir, args.score, args.start), ensure_ascii=False))


if __name__ == "__main__":
    main()
