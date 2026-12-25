"""一次性：给以前分析的结果补算音高曲线数据 curve.json（10-17 起网页默认由浏览器画曲线，不再用分析程序画的图片）。

一般的结果 curve_data.load() 打开页面时会自己算；这里另外处理两种和图片对不上的情况：
- 有伴奏（has_accomp）：分析程序画图前，把分离出来的人声里比最响处低 26 dB 以上的帧去掉（那是钢琴残渣），
  缓存里存的是去之前的音高。这里照样算一遍（用 vocals.mp3，低频滤波按 log.txt 里记的）。
- 指定了开始时间（job.json 的 start）：段外的音高去掉。
已经有新版 curve.json（分析程序写的，或这里补过的）就跳过。用法（node3，以 singing 用户运行）：
    /opt/singing/venv/bin/python backfill_curves.py /data/singing/data/jobs
"""
import json
import os
import re
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))                 # analyze_singing.py 在上一层
import curve_data  # noqa: E402


def accomp_f0(d, f0):
    """有伴奏：按分析程序的办法去掉分离人声里的钢琴残渣；读不到人声文件就原样返回"""
    import analyze_singing as A
    import librosa
    vocals = next((os.path.join(d, f) for f in ("vocals.wav", "vocals.mp3") if os.path.exists(os.path.join(d, f))), None)
    if not vocals:
        return f0, "没有人声文件"
    hp = 0.0
    try:
        m = re.search(r"低频滤波：([\d.]+) Hz", open(os.path.join(d, "log.txt"), encoding="utf-8", errors="replace").read())
        hp = float(m.group(1)) if m else 0.0
    except OSError:
        pass
    with tempfile.TemporaryDirectory() as tmp:
        y = A.load_audio(vocals, A.find_ffmpeg(None), hp, tmp)
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=A.HOP)[0][:len(f0)]
    if len(rms) != len(f0):
        return f0, f"长度对不上（{len(rms)} / {len(f0)}）"
    gate = 0.05 * np.percentile(rms, 95)
    return np.where(rms < gate, np.nan, f0), f"去掉 {int(np.sum((rms < gate) & ~np.isnan(f0)))} 帧"


def main(jobs):
    done = skip = fail = 0
    for jid in sorted(os.listdir(jobs)):
        d = os.path.join(jobs, jid)
        try:
            job = json.load(open(os.path.join(d, "job.json"), encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if job.get("status") != "done" or not os.path.exists(os.path.join(d, "notes.csv")) \
                or not os.path.exists(os.path.join(d, "_pitch_cache.npz")):
            continue
        out = os.path.join(d, "curve.json")
        special = job.get("has_accomp") or job.get("start")   # 这两种打开页面时现算的不对，总是重算（分析程序写的除外）
        if os.path.exists(out) and special:
            try:
                if json.load(open(out, encoding="utf-8")).get("src") in ("analyze", "backfill"):
                    skip += 1
                    continue
            except ValueError:
                pass
        elif os.path.exists(out):
            try:
                if json.load(open(out, encoding="utf-8")).get("v") == curve_data.VERSION and \
                        os.path.getmtime(out) >= os.path.getmtime(os.path.join(d, "notes.csv")):
                    skip += 1
                    continue
            except ValueError:
                pass
        try:
            f0, why = None, ""
            if job.get("has_accomp"):
                f0, why = accomp_f0(d, np.load(os.path.join(d, "_pitch_cache.npz"))["f0"])
            data = curve_data.build(d, f0=f0, start=float(job["start"]) if job.get("start") else None)
            if data:
                data["src"] = "backfill"
                curve_data.save(d, data)
                done += 1
                print(jid[:8], "ok", "有伴奏：" + why if job.get("has_accomp") else "", f"从 {job['start']} 秒" if job.get("start") else "")
            else:
                fail += 1
                print(jid[:8], "算不出来")
        except Exception as e:                               # noqa: BLE001
            fail += 1
            print(jid[:8], "出错", e)
    print(f"补算 {done}，已有 {skip}，失败 {fail}")


if __name__ == "__main__":
    main(sys.argv[1])
