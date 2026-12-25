# -*- coding: utf-8 -*-
"""
伴奏分离后台（node3 上的 singing-sep 服务）：盯着网站结果文件夹里的 sep_request.json，
用 BS-RoFormer（audio-separator）把录音分成人声和伴奏，判断录音里有没有伴奏，写 sep_status.json。
  有伴奏：留下 vocals.wav / accomp.wav（分析用，网站分析完会删）、vocals.mp3（AI 克隆声音用）
         和 play.mp3（人声 + 35% 的钢琴："听我唱的"放这个：人声清楚，前奏、伴奏也听得见）
  没伴奏：什么都不留，网站照常用原录音分析
请求里写了 "mode": "full" 的（11-01，网站首页"只分离伴奏和人声"）：不判断、不为分析准备，保留立体声，
  人声、伴奏各出一个 mp3（sep_vocals.mp3 / sep_accomp.mp3，码率跟原曲）。这种排在分析的请求后面（分析那边最多等 4 分钟）
模型常驻显存（约 2 GB），一段两分钟的录音几秒钟。运行环境 /data/sep/venv-as（audio-separator + torch CUDA）。
  python sep_worker.py            一直跑（服务）
  python sep_worker.py --once 目录  只处理这一个结果文件夹（测试）
"""
import glob
import json
import logging
import os
import shutil
import subprocess
import sys
import time

import librosa
import numpy as np
import soundfile as sf

DATA = os.environ.get("SINGING_DATA", "/data/singing/data")
JOBS = os.path.join(DATA, "jobs")
MODEL_DIR = os.environ.get("SEP_MODEL_DIR", "/data/sep/models/as")
MODEL = os.environ.get("SEP_MODEL", "model_bs_roformer_ep_317_sdr_12.9755.ckpt")
TMP = os.environ.get("SEP_TMP", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tmp"))
# 判断有没有伴奏：看 200–4000 Hz 这一段（人声和钢琴都在这里；低频的嗡嗡声不算）伴奏那一路比人声那一路响多少。
# 实测：清唱录音 −15 dB（"伴奏"里只有噪声），钢琴伴奏下的人声 +11 dB。门槛取 −8，两边都有 7 dB 以上的余量
THRESH_DB = float(os.environ.get("SEP_THRESH_DB", "-8"))
FLOOR_DB = -25.0      # 伴奏那一路本身太轻（近乎无声）就不算
INTRO_DB = float(os.environ.get("SEP_INTRO_DB", "-16"))   # 谱子上有前奏（不唱的小节）时放宽到这里（10-27，见 process）
GAP_DB = float(os.environ.get("SEP_GAP_DB", "-20"))   # 人声停下来的地方，伴奏那一路比唱的时候的人声轻不到这么多，算"有音乐"（10-28，见 gap_accomp）


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def band_db(y, sr, lo=200, hi=4000):
    """一段声音在 lo–hi Hz 之间的平均能量（dB）"""
    S = np.abs(librosa.stft(y, n_fft=2048)) ** 2
    fr = librosa.fft_frequencies(sr=sr, n_fft=2048)
    e = S[(fr >= lo) & (fr < hi)].mean(axis=0)
    return float(10 * np.log10(np.mean(e) + 1e-12))


def frame_db(y, sr, lo=200, hi=4000, hop=2048):
    """每一帧（约 46 毫秒）lo–hi Hz 之间的能量（dB），和每帧几秒"""
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop)) ** 2
    fr = librosa.fft_frequencies(sr=sr, n_fft=2048)
    return 10 * np.log10(S[(fr >= lo) & (fr < hi)].mean(axis=0) + 1e-12), hop / sr


def gap_accomp(yv, ya, sr):
    """人声停下来的地方（前奏、间奏、句子之间）伴奏那一路有多响（10-28）：audio.mp3 那段《主，我邀请你》钢琴只在前奏、间奏响，
    唱的时候很轻，整段平均比人声轻 24 dB，和清唱分不开；可人声一停钢琴就出来了。清唱录音人声停的地方"伴奏"那一路只有底噪。
    返回 (人声停的地方伴奏比唱的时候的人声轻多少 dB（90% 分位）, 其中比唱的时候轻不到 GAP_DB 的加起来几秒)"""
    ev, step = frame_db(yv, sr)
    ea, _ = frame_db(ya, sr)
    n = min(len(ev), len(ea))
    ev, ea = ev[:n], ea[:n]
    sing = ev > np.percentile(ev, 90) - 25                   # 在唱的帧
    if sing.sum() < 10 or (~sing).sum() < 10:
        return -99.0, 0.0
    gap = ea[~sing] - float(np.median(ev[sing]))
    return float(np.percentile(gap, 90)), float((gap > GAP_DB).sum() * step)


def to_mono(path):
    y, sr = sf.read(path, dtype="float32", always_2d=True)
    return y.mean(axis=1), sr


def write_status(job_dir, **fields):
    tmp = os.path.join(job_dir, "sep_status.json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(fields, fh, ensure_ascii=False)
    os.replace(tmp, os.path.join(job_dir, "sep_status.json"))


def rms_db(y):
    """整段的响度（dBFS，0 = 满幅）"""
    return float(20 * np.log10(np.sqrt(np.mean(np.square(y))) + 1e-12))


def band_db_long(y, sr, sec=60):
    """很长的音频（整首歌，最长 20 分钟）每 sec 秒算一次 band_db，再按长度平均：一次做整首的 STFT 要占好几百 MB 内存"""
    n = int(sec * sr)
    parts = [(10 ** (band_db(y[i:i + n], sr) / 10), len(y[i:i + n])) for i in range(0, len(y), n) if len(y[i:i + n]) >= 2048]
    total = sum(w for _, w in parts) or 1
    return float(10 * np.log10(sum(e * w for e, w in parts) / total + 1e-12))


def bitrate_k(path):
    """原曲的码率（kbps）：转 mp3 时跟原曲一样，128–320 之间；读不出来按 192"""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=bit_rate", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=30)
        return max(128, min(320, round(int(r.stdout.strip()) / 1000)))
    except (ValueError, OSError, subprocess.SubprocessError):
        return 192


def process_full(job_dir, sep, req, req_path):
    """只分离、不分析（11-01）：立体声，人声、伴奏各一个 mp3，码率跟原曲。sep_status.json 里记两路在 200–4000 Hz 差多少
    （ratio_db，伴奏减人声），网站用它提示"伴奏 / 人声那一路几乎没有声音\""""
    audio = req.get("audio") or ""
    t0 = time.time()
    write_status(job_dir, status="working", mode="full", started=t0)
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP, exist_ok=True)
    try:
        outs = [o if os.path.isabs(o) else os.path.join(TMP, o) for o in sep.separate(audio)]
        voc = next(o for o in outs if "(Vocals)" in os.path.basename(o))
        acc = next(o for o in outs if "(Instrumental)" in os.path.basename(o))
        kb = bitrate_k(audio)
        for src, name in ((voc, "sep_vocals.mp3"), (acc, "sep_accomp.mp3")):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-b:a", f"{kb}k", os.path.join(job_dir, name + ".tmp.mp3")],
                           check=True, timeout=900)
            os.replace(os.path.join(job_dir, name + ".tmp.mp3"), os.path.join(job_dir, name))
        yv, sr = to_mono(voc)
        ya, _ = to_mono(acc)
        dv, da = band_db_long(yv, sr), band_db_long(ya, sr)
        write_status(job_dir, status="done", mode="full", ratio_db=round(da - dv, 1), vocals_rms=round(rms_db(yv), 1),
                     accomp_rms=round(rms_db(ya), 1), kbps=kb, model=MODEL, seconds=round(time.time() - t0, 1), created=time.time())
        log(f"{os.path.basename(job_dir)[:8]}：整首分离（只要伴奏和人声），{len(yv) / sr:.0f} 秒的音频，伴奏−人声 {da - dv:+.1f} dB，"
            f"{kb} kbps，{time.time() - t0:.1f} 秒")
    except Exception as e:  # noqa: BLE001
        log(f"{os.path.basename(job_dir)[:8]}：整首分离失败 {e}")
        write_status(job_dir, status="failed", mode="full", error=str(e)[:300], created=time.time())
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
        if os.path.exists(req_path):
            os.remove(req_path)


SW_IDLE = float(os.environ.get("SW_IDLE", "900"))      # SW 模型闲着这么多秒就从显卡里卸掉（第一次用到才载入）
_sw = {"m": None, "t": 0.0}


def sw_model():
    if _sw["m"] is None:
        import sw_separate
        t0 = time.time()
        _sw["m"] = sw_separate.SW()
        log(f"载入 SW 6 轨模型（分钢琴用）：{time.time() - t0:.1f} 秒")
    _sw["t"] = time.time()
    return _sw["m"]


def sw_maybe_unload():
    if _sw["m"] is not None and time.time() - _sw["t"] > SW_IDLE:
        _sw["m"].close()
        _sw["m"] = None
        log(f"SW 模型闲了 {SW_IDLE:.0f} 秒，卸掉")


def process_piano(job_dir, req, req_path):
    """分离钢琴和其他乐器（11-09，网站"音频工具"的第三个工具）：BS-RoFormer SW 6 轨里的钢琴一轨 → sep_piano.mp3；
    原声减去钢琴（小提琴、人声、别的乐器都在里面）→ sep_rest.mp3。码率跟原曲。sep_status.json 里记两路的音量"""
    import sw_separate
    audio = req.get("audio") or ""
    t0 = time.time()
    write_status(job_dir, status="working", mode="piano", started=t0)
    try:
        mix, stems = sw_model().separate(audio)
        piano = stems["piano"]
        n = min(mix.shape[1], piano.shape[1])
        rest = mix[:, :n] - piano[:, :n]
        kb = bitrate_k(audio)
        for x, name in ((piano, "sep_piano.mp3"), (rest, "sep_rest.mp3")):
            sw_separate.save_mp3(x, os.path.join(job_dir, name + ".tmp.mp3"), kb)
            os.replace(os.path.join(job_dir, name + ".tmp.mp3"), os.path.join(job_dir, name))
        dp, dr = rms_db(piano.mean(0)), rms_db(rest.mean(0))
        write_status(job_dir, status="done", mode="piano", ratio_db=round(dp - dr, 1), piano_rms=round(dp, 1), rest_rms=round(dr, 1),
                     kbps=kb, model="BS-Rofo-SW-Fixed", seconds=round(time.time() - t0, 1), created=time.time())
        log(f"{os.path.basename(job_dir)[:8]}：分离钢琴，{n / sw_separate.SR:.0f} 秒的音频，钢琴−其他 {dp - dr:+.1f} dB，{kb} kbps，"
            f"{time.time() - t0:.1f} 秒")
    except Exception as e:  # noqa: BLE001
        log(f"{os.path.basename(job_dir)[:8]}：分离钢琴失败 {e}")
        write_status(job_dir, status="failed", mode="piano", error=str(e)[:300], created=time.time())
    finally:
        if os.path.exists(req_path):
            os.remove(req_path)


def process(job_dir, sep):
    req_path = os.path.join(job_dir, "sep_request.json")
    try:
        req = json.load(open(req_path, encoding="utf-8"))
    except (OSError, ValueError):
        req = {}
    if req.get("mode") == "full":
        return process_full(job_dir, sep, req, req_path)
    if req.get("mode") == "piano":
        return process_piano(job_dir, req, req_path)
    audio = req.get("audio") or os.path.join(job_dir, "recording.mp3")
    t0 = time.time()
    write_status(job_dir, status="working", started=t0)
    for f in ("vocals.wav", "accomp.wav", "vocals.mp3", "play.mp3"):
        if os.path.exists(os.path.join(job_dir, f)):
            os.remove(os.path.join(job_dir, f))
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP, exist_ok=True)
    try:
        outs = sep.separate(audio)
        outs = [o if os.path.isabs(o) else os.path.join(TMP, o) for o in outs]
        voc = next(o for o in outs if "(Vocals)" in os.path.basename(o))
        acc = next(o for o in outs if "(Instrumental)" in os.path.basename(o))
        yv, sr = to_mono(voc)
        ya, _ = to_mono(acc)
        dv, da = band_db(yv, sr), band_db(ya, sr)
        ratio = da - dv
        # 谱子上有前奏时放宽（10-27）：钢琴很轻的原唱录音（《主，我邀请你》伴奏比人声轻 11.4 dB）和背景噪声大的清唱分不开，
        # 但到 10-27 为止谱子有前奏的录音全都有伴奏、清唱的谱子都没有前奏（清唱最高 −9.7 dB，都没有前奏）
        intro = bool(req.get("intro"))
        has = (ratio > THRESH_DB or (intro and ratio > INTRO_DB)) and da > FLOOR_DB
        gap_db, gap_sec = gap_accomp(yv, ya, sr)
        fields = dict(status="done", has_accomp=bool(has), intro=intro, ratio_db=round(ratio, 1), vocals_db=round(dv, 1),
                      accomp_db=round(da, 1), gap_db=round(gap_db, 1), gap_sec=round(gap_sec, 1),
                      model=MODEL, seconds=round(time.time() - t0, 1), created=time.time())
        if has:
            sf.write(os.path.join(job_dir, "vocals.wav"), yv, sr, subtype="PCM_16")
            sf.write(os.path.join(job_dir, "accomp.wav"), ya, sr, subtype="PCM_16")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", os.path.join(job_dir, "vocals.wav"), "-b:a", "96k",
                            os.path.join(job_dir, "vocals.mp3")], check=False)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", os.path.join(job_dir, "vocals.wav"),
                            "-i", os.path.join(job_dir, "accomp.wav"),
                            "-filter_complex", "[1:a]volume=0.35[a];[0:a][a]amix=inputs=2:normalize=0,alimiter=limit=0.95",
                            "-b:a", "96k", os.path.join(job_dir, "play.mp3")], check=False)
        write_status(job_dir, **fields)
        log(f"{os.path.basename(job_dir)[:8]}：伴奏−人声 {ratio:+.1f} dB，人声停的地方伴奏 {gap_db:+.1f} dB、{gap_sec:.0f} 秒"
            f" → {'有伴奏' if has else '清唱'}，{time.time() - t0:.1f} 秒")
    except Exception as e:  # noqa: BLE001
        log(f"{os.path.basename(job_dir)[:8]}：分离失败 {e}")
        write_status(job_dir, status="failed", error=str(e)[:300], created=time.time())
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
        if os.path.exists(req_path):
            os.remove(req_path)


def order(req_path):
    """排队的先后：分析用的请求在前（网站分析时最多等 SEP_TIMEOUT 秒，等不到就用原录音分析），只分离的（mode=full，
    一首歌半分钟到几分钟；11-09 起还有 mode=piano 分钢琴）在后；同一种按先来后到。文件刚被删掉的排最后（下一轮就没了）"""
    try:
        with open(req_path, encoding="utf-8") as fh:
            full = json.load(fh).get("mode") in ("full", "piano")
        return (full, os.path.getmtime(req_path))
    except (OSError, ValueError):
        return (True, float("inf"))


def pending():
    reqs = glob.glob(os.path.join(JOBS, "*", "sep_request.json"))
    reqs.sort(key=order)
    return [os.path.dirname(p) for p in reqs]


def load_separator():
    from audio_separator.separator import Separator
    sep = Separator(log_level=logging.WARNING, model_file_dir=MODEL_DIR, output_dir=TMP, output_format="WAV")
    sep.load_model(model_filename=MODEL)
    return sep


def main():
    os.makedirs(TMP, exist_ok=True)
    t0 = time.time()
    sep = load_separator()
    log(f"伴奏分离后台启动，模型 {MODEL}（载入 {time.time() - t0:.0f} 秒），盯着 {JOBS}")
    if len(sys.argv) >= 3 and sys.argv[1] == "--once":
        process(os.path.abspath(sys.argv[2]), sep)
        return
    while True:
        ds = pending()          # 每做完一个重新排一次（11-01）：正在分一首整歌时新来的分析请求，下一个就轮到它，不用等这一轮的整歌都分完
        if ds:
            process(ds[0], sep)
        else:
            sw_maybe_unload()
            time.sleep(1)


if __name__ == "__main__":
    main()
