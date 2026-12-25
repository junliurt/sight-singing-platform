# -*- coding: utf-8 -*-
"""
AI 示范的后台程序（node3 上的 singing-svs 服务，用户 singing）：
网站分析完一段录音后，在结果文件夹里放一个 svs_request.json；这个程序每隔几秒扫一遍，看到就给这次结果做两个 AI 示范：
  demo_fixed.mp3  固定的声音：女声用绮萱（DiffSinger）；男声用 LUNAI 的 Liam（偏低）或 Keiro（偏高），按这个人唱的音域选
  demo_clone.mp3  克隆这个人自己的声音（SoulX-Singer，用录音开头十几秒做参考）
  demo_<其他>.mp3 更多普通 AI 声音（挚彬、云野、姜柯、洛希、Daisuke、Keiro/Liam 另一个；女声另有波音リツ）：排在后面给大家试听
都唱中文唱名（哆来咪），音高按这个人唱的"1"，速度按谱上的速度（网页上变速用播放器的变速）。
做完写 svs_status.json（给网页读），删掉 svs_request.json。整套示范一次做一个，先做主要的声音，其余的（每个声音的唱谱、唱词）接着在后台补做；现做的最后点的先做，同时最多两份（显卡上一份约 20 秒）。
  python svs_worker.py            循环运行（服务）
  python svs_worker.py --once 结果文件夹   只做这一个（测试）
svs_request.json：{"score": 谱子文件, "sung_one": 唱的"1"的 Hz 或 null, "key": 调号, "created": 时间}
换高度（10-23）：网页上给某个 AI 声音选了别的"1"的高度，网站放一个 svs_var_<声音>_<高度>[_lyr].json
  （{"id": 网页上的声音编号, "voice": 声音包或 clone, "one": mine|high|low, "one_midi": MIDI, "lyrics": 是否唱词, "score", "audio"}），
  这里只把这一个声音按这个高度重做一遍：demo_<声音>_<高度>[_lyr].mp3，记进 svs_status.json 的 variants。整套示范的请求优先。
"""
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
SVS = os.environ.get("SVS_ROOT", "/data/svs")
WEB = os.environ.get("WEB_DIR", "/opt/singing/app/网站")
JOBS = os.path.join(os.environ.get("SINGING_DATA", "/data/singing/data"), "jobs")
sys.path[:0] = [HERE, WEB]
import jianpu  # noqa: E402
import score_to_ds  # noqa: E402
import score_to_soulx  # noqa: E402
import pitch_fit  # noqa: E402

VENV_DS = os.path.join(SVS, "venv-ds", "bin", "python")
VENV_SOULX = os.path.join(SVS, "venv-soulx310", "bin", "python")
SOULX_DIR = os.path.join(SVS, "soulx")
SOULX_MODEL = os.path.join(SVS, "models", "SoulX-Singer", "model.pt")
# 克隆声音常驻（10-27，soulx_server.py）：模型载入一次、一直留在显卡上（1.4 GB）。以前每份都重新载入：1.4 + 8.3 秒，占一份 16–19 秒的一大半。
# SVS_SOULX_RESIDENT=0 改回每份单独启动
SOULX_RESIDENT = os.environ.get("SVS_SOULX_RESIDENT", "1") != "0"
SOULX_RUN = os.path.join(HERE, "home", "soulx")             # socket 和日志放这里（/data/svs 下别的文件夹是 root 的，后台程序写不了）
SOULX_SOCK = os.path.join(SOULX_RUN, "soulx.sock")
_soulx = {"proc": None}
_soulx_lock = threading.Lock()
VOICES = {
    "qixuan": dict(dir="voices/Qixuan_v2.7.0_DiffSinger_OpenUtau/Qixuan_v2.7.0_DiffSinger_OpenUtau", speaker=None,
                   label="普通 AI 声音 · 绮萱（女）", credit="绮萱 · DiffSinger · AI 合成"),
    "liam": dict(dir="voices/Liam_Thorne_v170/configs", speaker="standard",
                 label="普通 AI 声音 · Liam（男，偏低）", credit="Liam Thorne from LUNAI Project · AI 合成"),
    "keiro": dict(dir="voices/Keiro_Revenant_v170/configs", speaker="standard",
                  label="普通 AI 声音 · Keiro（男，偏高）", credit="Keiro Revenant from LUNAI Project · AI 合成"),
    "zhibin": dict(dir="voices/ZhiBin_DiffSinger_CE_26.07.16/ZhiBin_DiffSinger_CE_26.07.16", speaker="zhibin-base",
                   label="普通 AI 声音 · 挚彬（男）", credit="挚彬 · 挚彬Club · AI 合成"),
    "yunye": dict(dir="voices/YunYe_DiffSinger_CE_26.07.16/YunYe_DiffSinger_CE_26.07.16", speaker=None,
                  label="普通 AI 声音 · 云野（男）", credit="云野 · 挚彬Club · AI 合成"),
    "jiangke": dict(dir="voices/JiangKe_DiffSinger_CE_26.01.22/JiangKe_DiffSinger_CE_26.01.22", speaker=None,
                    label="普通 AI 声音 · 姜柯（男）", credit="姜柯 · 挚彬Club · AI 合成"),
    "luoxi": dict(dir="voices/LuoXi_DiffSinger_CE_26.07.16/LuoXi_DiffSinger_CE_26.07.16", speaker=None,
                  label="普通 AI 声音 · 洛希（男，低沉）", credit="洛希 · 挚彬Club · AI 合成"),
    "daisuke": dict(dir="voices/Daisuke_DS_v114.1.wavenet/Daisuke_DS_v114.1 wavenet", speaker="daisuke01standard",
                    label="普通 AI 声音 · Daisuke（男）", credit="Daisuke DS · AI 合成"),
    "ritsu": dict(dir="voices/NamineRitsu_DiffSinger/NamineRitsu_DiffSinger", speaker=None, lang="ja",
                  label="普通 AI 声音 · 波音リツ（女，唱 do re mi）", credit="波音リツ · カノン · AI 合成"),
}
EXTRA = {"male": ["jiangke", "zhibin", "yunye"], "female": ["ritsu"]}   # 主声音之后再做的"更多普通 AI 声音"
# 10-24：挚彬、云野和 Liam 太像（声纹比对：云野–Liam 0.75，和同一个声音隔两个八度自己比差不多；挚彬–云野 0.70），
# 负责人定：不去掉，网页上放到下面"更多普通 AI 声音"里（app.py 的 SVS_MORE），做的时候排在最后
# 洛希（92%）、Daisuke（94%）音准比别的差，不放进列表（声音包还在 voices/ 里，要用再加回来）
PC = {"C": 0, "C#": 1, "Db": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}
LEAD = 0.3            # 合成的声音前面留的空白（秒），和 score_to_ds / score_to_soulx 一致
OMP = os.environ.get("SVS_THREADS", "6")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def key_midi(key, octave):
    return 60 + PC.get(key, 0) + 12 * (octave - 4)


def hz_to_midi(hz):
    return 69 + 12 * math.log2(hz / 440.0)


def decide(req, score):
    """这个人唱的"1"→ 用哪个高度唱、先做哪种声音（女声 / 男声）、用哪个固定声音。
    返回 (one_midi, gender, voice, opp, unsure)：voice 是先做的主声音，opp 是另一种的；unsure = 拿不准，两个都先做。
    10-24 起不再用声纹的男女模型、也不看管理员标的男女（示范不分男女，所有声音都列出来）；男女只决定先做哪个：
    旋律在这个人唱的"1"上的中间（按时值加权，pitch_fit）60.5 以上是女声的音区，以下是男声的，和网页一样；离分界 3 个半音以内算拿不准"""
    key = req.get("key") or score_to_ds.read_meta(score).get("key") or "C"
    hz = req.get("sung_one")
    try:
        mel = pitch_fit.melody(score)
    except Exception:                                  # noqa: BLE001
        mel = None
    med = mel[2] if mel else 0
    if hz:
        one_midi = int(round(hz_to_midi(hz)))
        gender = pitch_fit.singer_kind(one_midi, mel) if mel else "female"
        unsure = abs(one_midi + med - 60.5) < 3
    else:                                              # 没有录音（只传了谱子）：走 all_voices，这里只给个默认
        one_midi, gender, unsure = key_midi(key, 4), "female", False
    male_mid = pitch_fit.voice_pitch(key, mel, "male", one_midi if hz else None)[1] + med if mel else one_midi
    male = "keiro" if male_mid >= 55 else "liam"      # 男声先做 Keiro 还是 Liam：男声那个八度上旋律中间在 G3 以上用偏高的 Keiro，否则 Liam
    voice, opp = ("qixuan", male) if gender == "female" else (male, "qixuan")
    return one_midi, gender, voice, opp, unsure


def extras(gender, voice, opp):
    """主声音之后再做的声音：先做另一种性别的那个（opp），再做"更多"；男声把 Keiro / Liam 里没用的那个也做上"""
    out = ([opp] if opp else []) + [v for v in EXTRA.get(gender, []) if v != opp]
    if gender == "male":
        out.insert(1 if opp else 0, "keiro" if voice == "liam" else "liam")
    return out


def timeline(score, bpm):
    """每个音在示范里从第几秒开始：[[小节号, 第几遍, 小节里第几个有音高的音, 秒], ...]（和网页上录音的 timeline 同一种格式）"""
    spb, t, out, seen = 60.0 / bpm, LEAD, [], {}
    for i, b, _ps in score_to_ds.expand(jianpu.parse(score)):
        seen[i] = seen.get(i, 0) + 1
        k = 0
        for acc, d, octv, beats in b["notes"]:
            if d != "0":
                out.append([i + 1, seen[i], k, round(t, 3)])
                k += 1
            t += beats * spb
    return out


def run(cmd, cwd=None, env=None, timeout=1800, nice=10):
    env = dict(os.environ, **(env or {}))
    env.setdefault("OMP_NUM_THREADS", OMP)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    p = subprocess.run(["nice", "-n", str(nice)] + cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"{os.path.basename(cmd[0])} 退出 {p.returncode}：{(p.stderr or p.stdout)[-800:]}")
    return p.stdout


def to_mp3(wav, mp3):
    """统一音量（最响 -1 dB）再压成单声道 96 kbps"""
    import numpy as np
    import soundfile as sf
    y, sr = sf.read(wav)
    y = np.asarray(y, dtype=np.float32)
    if y.ndim > 1:
        y = y.mean(axis=1)
    y *= 0.89 / max(1e-6, float(np.abs(y).max()))
    sf.write(wav, y, sr)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-ac", "1", "-b:a", "96k", mp3], check=True, timeout=300, capture_output=True)


def make_fixed(score, one_midi, bpm, voice, work, out_mp3, lyrics=False):
    v = VOICES[voice]
    lang = v.get("lang", "zh")
    tag = f"{voice}_lyr" if lyrics else voice
    ds = os.path.join(work, f"{tag}.ds")
    json.dump(score_to_ds.build(score, lang, one_midi, bpm, lyrics=lyrics, voice_dir=os.path.join(SVS, v["dir"])),
              open(ds, "w", encoding="utf-8"), ensure_ascii=False)
    wav = os.path.join(work, f"{tag}.wav")
    cmd = [VENV_DS, os.path.join(HERE, "render.py"), ds, os.path.join(SVS, v["dir"]), wav, "--lang", lang, "--steps", "20"]
    if v["speaker"]:
        cmd += ["--speaker", v["speaker"]]
    run(cmd, cwd=work)
    to_mp3(wav, out_mp3)


def has_lyrics(score):
    try:
        return any(b.get("lyrics") for b in jianpu.parse(score))
    except Exception:  # noqa: BLE001
        return False


def soulx_server():
    """常驻的 SoulX：没开着就启动（用 SoulX 自己的 Python），等它载入好模型（socket 出现，最多 120 秒）。起不来返回 False"""
    with _soulx_lock:
        p = _soulx["proc"]
        if p is not None and p.poll() is None and os.path.exists(SOULX_SOCK):
            return True
        if p is not None and p.poll() is None:
            p.kill()
        if os.path.exists(SOULX_SOCK):
            os.remove(SOULX_SOCK)
        os.makedirs(SOULX_RUN, exist_ok=True)
        logf = open(os.path.join(SOULX_RUN, "server.log"), "a", encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=SOULX_DIR, HF_HUB_OFFLINE="1", PYTHONIOENCODING="utf-8", OMP_NUM_THREADS=OMP,
                   SOULX_DIR=SOULX_DIR, SOULX_MODEL=SOULX_MODEL)
        t0 = time.time()
        p = _soulx["proc"] = subprocess.Popen(["nice", "-n", "5", VENV_SOULX, os.path.join(HERE, "soulx_server.py"), SOULX_SOCK],
                                              cwd=SOULX_DIR, env=env, stdout=logf, stderr=subprocess.STDOUT)
        while time.time() - t0 < 120 and p.poll() is None:
            if os.path.exists(SOULX_SOCK):
                log(f"  克隆声音常驻程序启动好了（{time.time() - t0:.0f} 秒）")
                return True
            time.sleep(0.5)
        log("  克隆声音常驻程序没起来（见 home/soulx/server.log），这次照旧单独启动")
        return False


def soulx_request(req, timeout=900):
    """发给常驻的 SoulX 做一份，等它做完：{"ok": True, ...} 或 {"ok": False, "error": ...}；连不上抛 OSError"""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(SOULX_SOCK)
        s.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
        line = s.makefile("r", encoding="utf-8").readline()
    if not line:
        raise OSError("常驻程序没有回话（可能退出了）")
    return json.loads(line)


def make_clone(job_dir, score, one_midi, bpm, work, out_mp3, audio=None, lyrics=False):
    cfg = os.path.join(SOULX_DIR, "soulxsinger", "config", "soulxsinger.yaml")
    score_to_soulx.prompt(job_dir, os.path.join(work, "prompt"), 12, cfg, audio=audio)
    target = os.path.join(work, "target.json")
    json.dump(score_to_soulx.target(score, one_midi, bpm, lyrics=lyrics), open(target, "w", encoding="utf-8"), ensure_ascii=False)
    save = os.path.join(work, "clone_lyr" if lyrics else "clone")
    if SOULX_RESIDENT and soulx_server():
        req = dict(prompt_wav_path=os.path.join(work, "prompt.wav"), prompt_metadata_path=os.path.join(work, "prompt.json"),
                   target_metadata_path=target, save_dir=save, pitch_shift=0, control="score")
        try:
            r = soulx_request(req)
        except (OSError, ValueError) as e:                   # 连不上、半路断了：这次照旧单独启动
            log("  克隆声音常驻程序连不上，这次照旧单独启动：", e)
        else:
            if not r.get("ok"):                              # 合成本身出错（和单独启动时一样算失败）
                raise RuntimeError(f"克隆声音：{r.get('error')}")
            to_mp3(os.path.join(save, "generated.wav"), out_mp3)
            return
    run([VENV_SOULX, "-m", "cli.inference", "--device", "cuda", "--model_path", SOULX_MODEL,
         "--config", "soulxsinger/config/soulxsinger.yaml", "--prompt_wav_path", os.path.join(work, "prompt.wav"),
         "--prompt_metadata_path", os.path.join(work, "prompt.json"), "--target_metadata_path", target,
         "--phoneset_path", "soulxsinger/utils/phoneme/phone_set.json", "--save_dir", os.path.join(work, "clone_lyr" if lyrics else "clone"),
         "--pitch_shift", "0", "--control", "score", "--fp16"],
        cwd=SOULX_DIR, env={"PYTHONPATH": SOULX_DIR, "HF_HUB_OFFLINE": "1"}, timeout=900, nice=5)
    to_mp3(os.path.join(work, "clone_lyr" if lyrics else "clone", "generated.wav"), out_mp3)


class Stale(Exception):
    """做到一半谱子改了：网站删掉了做好的文件、放了新的 svs_request.json。这一趟作废，新请求下一轮再做"""


def write_status(job_dir, status):
    # 10-23：你改谱保存时后台正在做，网站删了先做好的 3 个文件，后台却照记在 svs_status.json 里（网页上列着、点了没声）。
    # 现在写状态前先看：请求换了就作废（Stale）；文件不在的不记
    req_p = os.path.join(job_dir, "svs_request.json")
    if status.get("created"):
        try:
            now = json.load(open(req_p, encoding="utf-8")).get("created")
        except (OSError, ValueError):
            now = status["created"]                      # 请求文件没了（整套做完时正常）：不算换了
        if now != status["created"]:
            raise Stale()
    status["voices"] = [v for v in status.get("voices", []) if os.path.exists(os.path.join(job_dir, v.get("file", "")))]
    for v in status["voices"]:
        if v.get("lyr") and not os.path.exists(os.path.join(job_dir, v["lyr"])):
            del v["lyr"]
    tmp = os.path.join(job_dir, "svs_status.json.tmp")
    json.dump(status, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    os.replace(tmp, os.path.join(job_dir, "svs_status.json"))


def process(job_dir):
    req_p = os.path.join(job_dir, "svs_request.json")
    req = json.load(open(req_p, encoding="utf-8"))
    status = {"status": "working", "voices": [], "errors": [], "started": time.time(), "created": req.get("created")}
    score = req.get("score")
    try:
        _process(job_dir, req, status, score)
    except Stale:
        log("  做到一半谱子改了，这一趟作废，按新的请求重做")
        return status
    status["status"] = "done" if status["voices"] else "failed"
    status["finished"] = time.time()
    try:
        write_status(job_dir, status)
        os.remove(req_p)
    except (Stale, FileNotFoundError):
        pass
    return status


def _process(job_dir, req, status, score):
    """整套示范的正文（见 process）。写状态时发现请求换了会抛 Stale"""
    if not score or not os.path.exists(score):
        status["errors"].append("没有谱子")
    else:
        meta = score_to_ds.read_meta(score)
        bpm = float(meta.get("tempo") or 0) or 75.0
        one_midi, gender, voice, opp, unsure = decide(req, score)
        status.update(one_midi=one_midi, gender=gender, gender_unsure=unsure, bpm=bpm, timeline=timeline(score, bpm))
        work = os.path.join(job_dir, "svs_work")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        write_status(job_dir, status)
        # 先做最要紧的两个：克隆本人的声音（GPU，快）、主 AI 歌手；再做"更多 AI 歌手"。每做好一个就更新状态，网页上马上能选
        t0 = time.time()
        lyr = has_lyrics(score)                      # 谱子里有歌词：克隆声音和主 AI 歌手各多做一版唱歌词的
        # no_clone（11-09）：示范的原声（往往是合唱、别人唱的）不克隆；"1"的高度照样按原声，AI 和原唱同一个调
        if req.get("sung_one") and not req.get("no_clone") and os.path.exists(os.path.join(job_dir, "recording.mp3")) and os.path.exists(os.path.join(job_dir, "notes.csv")):
            try:
                make_clone(job_dir, score, one_midi, bpm, work, os.path.join(job_dir, "demo_clone.mp3"), audio=req.get("audio"))
                status["voices"].append({"id": "clone", "file": "demo_clone.mp3", "label": "克隆我自己的 AI 声音",
                                         "credit": "SoulX-Singer · 用我的录音开头十几秒克隆 · AI 合成", "voice": "clone", "rank": 0})
                log(f"  克隆声音 用时 {time.time() - t0:.0f} 秒")
                write_status(job_dir, status)
                if lyr:
                    t0 = time.time()
                    make_clone(job_dir, score, one_midi, bpm, work, os.path.join(job_dir, "demo_clone_lyr.mp3"), audio=req.get("audio"), lyrics=True)
                    status["voices"][-1]["lyr"] = "demo_clone_lyr.mp3"
                    log(f"  克隆声音（唱词）用时 {time.time() - t0:.0f} 秒")
            except Exception as e:                   # noqa: BLE001
                status["errors"].append(f"克隆声音：{e}")
                log("  克隆声音失败", e)
            write_status(job_dir, status)
        if req.get("all_voices"):                      # 只传了谱子（10-20）：不分男女，所有普通声音都做；女声绮萱、男声主声音都放主列表（都做唱词版）
            kk = req.get("key") or meta.get("key") or "C"
            degs = sorted(score_to_ds.DEG[d] + 12 * o for it in score_to_ds.expand(jianpu.parse(score)) for _a, d, o, _b in it[1]["notes"] if d != "0")
            male = "keiro" if key_midi(kk, 3) + (degs[len(degs) // 2] if degs else 0) >= 55 else "liam"
            other = "liam" if male == "keiro" else "keiro"
            plan = [("qixuan", 1), (male, 1), (other, 2), ("jiangke", 3), ("zhibin", 4), ("yunye", 5), ("ritsu", 6)]
            status["gender"] = "all"
        else:
            plan = []
            for k, vid in enumerate([voice] + extras(gender, voice, opp), 1):
                plan.append((vid, 1 if vid == opp and unsure else k))   # 男女拿不准：另一种性别的也放进主列表（也做唱词版）
        try:
            mel = pitch_fit.melody(score)
        except Exception:                            # noqa: BLE001
            mel = None
        for k, (vid, rank) in enumerate(plan, 1):
            t0 = time.time()
            fid = "fixed" if k == 1 else vid
            # 没有录音（只传了谱子）：每个声音按旋律音域算出的推荐高度唱（10-24，pitch_fit：旋律整首落在这种声音舒服的音区里，
            # 谱上的调放得进去优先）；以前是女声一律调号第 4 组、男声第 3 组，旋律偏高的歌（《Hi-Ne-Ni》）两种都太高。有录音就都按这个人唱的"1"
            # 10-24 起"调共用、八度跟声音走"：有录音的，和唱的人同一种（女 / 男）的照他唱的"1"，另一种的同一个调、换到它合适的八度；
            # 只有谱子的，男女同一个调、各自合适的八度（pitch_fit.voice_pitch，网页换声音时也按这个换八度，做好的就能直接听）
            kk = req.get("key") or meta.get("key") or "C"
            g = "female" if "（女" in VOICES[vid]["label"] else "male"
            one_name, om = pitch_fit.voice_pitch(kk, mel, g, one_midi if req.get("sung_one") else None)
            if rank > 1:                             # 不是主要的声音（10-23）：先不做，列在 lazy 里，网页上有人选到再做（svs_var_<声音>_base.json）
                status.setdefault("lazy", []).append({"id": fid, "voice": vid, "label": VOICES[vid]["label"],
                                                      "credit": VOICES[vid]["credit"], "rank": rank, "one_midi": om, "one": one_name})
                continue
            try:
                make_fixed(score, om, bpm, vid, work, os.path.join(job_dir, f"demo_{fid}.mp3"))
                status["voices"].append({"id": fid, "file": f"demo_{fid}.mp3", "label": VOICES[vid]["label"],
                                         "credit": VOICES[vid]["credit"], "voice": vid, "rank": rank, "one": one_name, "one_midi": om})
                log(f"  {vid} 用时 {time.time() - t0:.0f} 秒")
                if lyr and rank == 1 and VOICES[vid].get("lang", "zh") == "zh":   # 主 AI 歌手再唱一版歌词
                    write_status(job_dir, status)
                    t0 = time.time()
                    make_fixed(score, om, bpm, vid, work, os.path.join(job_dir, f"demo_{fid}_lyr.mp3"), lyrics=True)
                    status["voices"][-1]["lyr"] = f"demo_{fid}_lyr.mp3"
                    log(f"  {vid}（唱词）用时 {time.time() - t0:.0f} 秒")
            except Exception as e:                   # noqa: BLE001
                status["errors"].append(f"{vid}：{e}")
                log(f"  {vid} 失败", e)
            write_status(job_dir, status)
        shutil.rmtree(work, ignore_errors=True)
        # 示范不分男女（10-24 负责人定）：有录音的结果也把其余的普通声音都列上（先不做，选了再做）
        add_missing_voices(status, score, req.get("key") or meta.get("key") or "C", req.get("sung_one"), one_midi, len(plan) + 1)
        write_status(job_dir, status)                    # 请求换了就在这里作废，别再放后台补做的请求
        try:                                             # 主要的声音做好了：其余的在后台接着做（10-23 你改的规则）
            prefill(job_dir, status, score, req.get("sung_one"), req.get("audio"))
        except Exception as e:                       # noqa: BLE001
            log("  后台补做的请求没放成", e)


def process_var(job_dir, req_p):
    """一个声音换一个"1"的高度重做（见开头的说明）。做完或做不成都删掉请求文件；做不成记进 svs_status.json 的 var_failed，网页就不再等"""
    st_p = os.path.join(job_dir, "svs_status.json")
    name = os.path.basename(req_p)[len("svs_var_"):-len(".json")]
    work = os.path.join(job_dir, f"svs_work_var_{name}")     # 同一首歌可能同时做两份：各用各的文件夹
    req = midi = lyr = base = None
    out, err = None, None
    try:
        req = json.load(open(req_p, encoding="utf-8"))
        status = json.load(open(st_p, encoding="utf-8"))
        vid, midi, lyr, base = req["voice"], int(req["one_midi"]), bool(req.get("lyrics")), bool(req.get("base"))
        bpm = float(status.get("bpm") or 0) or float(score_to_ds.read_meta(req["score"]).get("tempo") or 0) or 75.0
        # base：一开始没做的声音（lazy）按它原来的高度做，就是它本来的 demo_<声音>.mp3
        out = os.path.join(job_dir, f"demo_{req['id']}.mp3" if base else f"demo_{name}.mp3")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        t0 = time.time()
        if vid == "clone":
            make_clone(job_dir, req["score"], midi, bpm, work, out, audio=req.get("audio"), lyrics=lyr)
        else:
            make_fixed(req["score"], midi, bpm, vid, work, out, lyrics=lyr)
        log(f"  {name}（MIDI {midi}）用时 {time.time() - t0:.0f} 秒")
    except Exception as e:                           # noqa: BLE001
        err = str(e)[:300]
        log("  换高度失败", name, err)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    # 做的时候谱子改了（网站删掉了请求和 svs_status.json）：做出来的作废
    if not (os.path.exists(req_p) and os.path.exists(st_p)):
        if out and os.path.exists(out):
            os.remove(out)
        if os.path.exists(req_p):                    # 没有 svs_status.json 了：请求也不要了，免得一直重做
            os.remove(req_p)
        return
    with STATUS_LOCK:                                  # 两份同时做完时，别让一份把另一份记的盖掉
        _finish_var(job_dir, req_p, st_p, name, req, out, err, midi if err is None else None, lyr if err is None else None, base if err is None else None)


def _finish_var(job_dir, req_p, st_p, name, req, out, err, midi, lyr, base):
    status = json.load(open(st_p, encoding="utf-8"))
    if err is None and base:
        lz = next((x for x in status.get("lazy", []) if x["id"] == req["id"]), None)
        status["lazy"] = [x for x in status.get("lazy", []) if x["id"] != req["id"]]
        if lz and not any(v["id"] == req["id"] for v in status["voices"]):
            status["voices"].append({k: lz[k] for k in ("id", "voice", "label", "credit", "rank")} | {"file": os.path.basename(out)})
        status["var_failed"] = [x for x in status.get("var_failed", []) if x != name]
    elif err is None:
        status["variants"] = [x for x in status.get("variants", []) if x.get("name") != name] + [
            {"name": name, "id": req["id"], "one": req["one"], "one_midi": midi, "lyr": lyr, "file": os.path.basename(out)}]
        status["var_failed"] = [x for x in status.get("var_failed", []) if x != name]
    else:
        status["var_failed"] = [x for x in status.get("var_failed", []) if x != name] + [name]
    write_status(job_dir, status)
    os.remove(req_p)


def pending_vars():
    out = []
    for jid in os.listdir(JOBS):
        d = os.path.join(JOBS, jid)
        try:
            names = [f for f in os.listdir(d) if f.startswith("svs_var_") and f.endswith(".json")]
        except OSError:
            continue
        out += [(os.path.getmtime(os.path.join(d, f)), d, os.path.join(d, f)) for f in names]
    return [(d, p) for _, d, p in sorted(out)]


ALL_FIXED = ["qixuan", "keiro", "liam", "jiangke", "zhibin", "yunye", "ritsu"]
MORE_VOICES = {"zhibin", "yunye", "ritsu"}   # 网页上"更多普通 AI 声音"里的（app.py 的 SVS_MORE）：不预制，选了再做   # 每份结果都列出来的普通 AI 声音（10-24：不分男女）


def add_missing_voices(status, score, key, sung_one, one_midi, start_rank):
    """还没列出来的普通声音补进 lazy（先不做，网页上选了再做）：有录音的按这个人唱的"1"，只有谱子的按旋律算出的推荐高度。
    以前有录音的结果只按男女配声音（女声的人没有 Liam、姜柯……），10-24 负责人定示范不分男女，都放上"""
    have = {v.get("voice") for v in status.get("voices", []) + status.get("lazy", [])}
    try:
        mel = pitch_fit.melody(score)
    except Exception:                                # noqa: BLE001
        mel = None
    r = start_rank
    for vid in ALL_FIXED:
        if vid in have:
            continue
        g = "female" if "（女" in VOICES[vid]["label"] else "male"
        one, om = pitch_fit.voice_pitch(key, mel, g, one_midi if sung_one else None)
        status.setdefault("lazy", []).append({"id": vid, "voice": vid, "label": VOICES[vid]["label"], "credit": VOICES[vid]["credit"],
                                              "rank": r, "one_midi": om, "one": one})
        r += 1


def prefill(job_dir, status, score, sung_one, audio):
    """主要的声音做好以后，把常备的其余几份排上（10-23 你定"都准备好"，10-24 改成只准备用得上的）：
    没做的声音（lazy）按它的推荐高度做一份；能唱中文、谱子有歌词的，每个声音再做一份唱词版；
    只传了谱子的：主要的一女一男再做推荐高度 ±1、±2 个半音的唱词版（"稍微低一点、高一点"最常用）。其他高度有人选了再做。
    放成 svs_var_ 请求，和网页上点了现做的一样；有人点了哪个，网站会把那个请求挪到最前面"""
    lyr_ok = has_lyrics(score)
    key = score_to_ds.read_meta(score).get("key") or "C"
    todo = []                                         # (声音 id, 声音, 高度名, MIDI, 请求名, 是不是 base, 唱词)
    # 有录音的：只先做排在前面的两个，其余的（不分男女补上的）选了再做；"更多"里的波音リツ、挚彬、云野都是选了再做（10-24 负责人定）
    near = lambda v: v.get("voice") not in MORE_VOICES and (not sung_one or v.get("rank", 9) <= 2)
    for v in [v for v in status.get("lazy", []) if near(v)]:
        one = "mine" if sung_one else (v.get("one") or ("high" if "（女" in VOICES[v["voice"]]["label"] else "low"))
        todo.append((v["id"], v["voice"], one, v["one_midi"], f"{v['id']}_base", True, False))
    for v in status.get("voices", []) + status.get("lazy", []):
        vid = v.get("voice")
        if not vid or vid == "clone" or not near(v):
            continue
        one = "mine" if sung_one else (v.get("one") or ("high" if "（女" in VOICES[vid]["label"] else "low"))
        midi = v.get("one_midi") or (int(round(hz_to_midi(sung_one))) if sung_one else key_midi(key, 4) + pitch_fit.name_shift(one))
        zh = lyr_ok and VOICES[vid].get("lang", "zh") == "zh"
        if zh and not v.get("lyr"):
            todo.append((v["id"], vid, one, midi, f"{v['id']}_{one}_lyr", False, True))
        if zh and not sung_one and v.get("rank", 9) <= 1:
            for d in (-1, 1, -2, 2):                  # 近的后写：后台最后写的先做
                s2 = pitch_fit.name_shift(one) + d
                if -24 <= s2 <= 5:
                    o2 = pitch_fit.shift_name(s2)
                    todo.append((v["id"], vid, o2, key_midi(key, 4) + s2, f"{v['id']}_{o2}_lyr", False, True))
    for fid, vid, one, midi, name, base, lyrics in reversed(todo):
        p = os.path.join(job_dir, f"svs_var_{name}.json")
        if os.path.exists(p) or os.path.exists(os.path.join(job_dir, f"demo_{fid}.mp3" if base else f"demo_{name}.mp3")):
            continue
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"id": fid, "voice": vid, "one": one, "one_midi": midi, "lyrics": lyrics, "base": base, "score": score,
                       "audio": audio, "created": time.time(), "prefill": True}, fh, ensure_ascii=False)
        os.replace(p + ".tmp", p)
        time.sleep(0.01)
    try:
        job = json.load(open(os.path.join(job_dir, "job.json"), encoding="utf-8"))
    except (OSError, ValueError):
        job = {}
    if job.get("all_ones"):
        prefill_all_ones(job_dir, status, score, lyr_ok)


ALL_ONES = ["high", "low"] + [f"u{i}" for i in range(1, 6)] + [f"d{i}" for i in range(1, 25) if i != 12]   # 网页上"1="的全部选项（d12 = low）


def prefill_all_ones(job_dir, status, score, lyr_ok):
    """job.json 里 all_ones 为真的结果（10-23 负责人要《Hi-Ne-Ni》所有高度都做好）：每个声音、每个"1="的高度，唱谱和唱词各一份，
    整套示范做完就排上；改谱重新保存后也自动再排。离原高度近的后写（后台最后写的先做）。只传了谱子的结果才这样（有录音的按唱的"1"）"""
    key = score_to_ds.read_meta(score).get("key") or "C"
    shift = lambda o: 0 if o == "high" else -12 if o == "low" else int(o[1:]) * (1 if o[0] == "u" else -1)
    for v in status.get("voices", []) + status.get("lazy", []):
        vid = v.get("voice")
        if not vid or vid == "clone":
            continue
        default = "high" if "（女" in VOICES[vid]["label"] else "low"
        todo = [(o, lyr) for o in ALL_ONES if o != default for lyr in ((False, True) if lyr_ok and VOICES[vid].get("lang", "zh") == "zh" else (False,))]
        todo.sort(key=lambda t: -abs(shift(t[0]) - shift(default)))
        for o, lyr in todo:
            name = f"{v['id']}_{o}" + ("_lyr" if lyr else "")
            p = os.path.join(job_dir, f"svs_var_{name}.json")
            if os.path.exists(p) or os.path.exists(os.path.join(job_dir, f"demo_{name}.mp3")):
                continue
            with open(p + ".tmp", "w", encoding="utf-8") as fh:
                json.dump({"id": v["id"], "voice": vid, "one": o, "one_midi": key_midi(key, 4) + shift(o), "lyrics": lyr, "base": False,
                           "score": score, "created": time.time(), "prefill": True}, fh, ensure_ascii=False)
            os.replace(p + ".tmp", p)
            time.sleep(0.01)


STATUS_LOCK = threading.Lock()
# 现做的同时做几份。一份 2 分半的歌显卡上约 20–47 秒、显存约 5.5 GB；显卡大头是两个识谱模型（约 110 GB），剩下 20 多 GB，4 份正好
# （10-23 你问为什么要排队：原来 2 份；改成 4 份，环境变量 SVS_VAR_SLOTS 可调）
VAR_SLOTS = int(os.environ.get("SVS_VAR_SLOTS", "4") or 4)
_running = {}              # 请求文件 → 线程


def run_var(job_dir, req_p):
    """在线程里做一份；开始时留个 .run 记号（网站据此知道哪份在做、估还要多久），做完删掉"""
    mark = req_p[:-len(".json")] + ".run"
    try:
        open(mark, "w").close()
        log("换高度", os.path.basename(job_dir), os.path.basename(req_p))
        process_var(job_dir, req_p)
    except Exception:                                # noqa: BLE001
        traceback.print_exc()
    finally:
        try:
            os.remove(mark)
        except OSError:
            pass


def pending():
    out = []
    for jid in os.listdir(JOBS):
        p = os.path.join(JOBS, jid, "svs_request.json")
        if os.path.exists(p):
            out.append((os.path.getmtime(p), os.path.join(JOBS, jid)))
    return [d for _, d in sorted(out)]


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--once":
        print(json.dumps(process(sys.argv[2]), ensure_ascii=False, indent=1))
        return
    log("AI 示范后台程序启动", JOBS)
    while True:
        try:
            todo = pending()
            for d in todo:
                log("开始", os.path.basename(d))
                st = process(d)
                log("完成" if st["status"] == "done" else "失败", os.path.basename(d), st.get("errors") or "")
            for p in [p for p, th in _running.items() if not th.is_alive()]:
                del _running[p]
            if not todo:                              # 整套示范都做完了，才做现做的：最后点的先做（最想听的是它），同时最多 VAR_SLOTS 份
                for d, p in reversed(pending_vars()):
                    if len(_running) >= VAR_SLOTS:
                        break
                    if p not in _running:
                        th = threading.Thread(target=run_var, args=(d, p), daemon=True)
                        _running[p] = th
                        th.start()
        except Exception:                           # noqa: BLE001
            traceback.print_exc()
        time.sleep(3)


if __name__ == "__main__":
    main()
