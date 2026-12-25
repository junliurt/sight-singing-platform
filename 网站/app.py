# -*- coding: utf-8 -*-
"""
视唱分析网站：上传练习录音 → 自动分析音准、速度、节奏 → 网页查看结果

运行（本机试用）：
    cd 视唱网站\\网站
    python -m uvicorn app:app --host 127.0.0.1 --port 8090
然后浏览器打开 http://localhost:8090/

设计（约 20 人使用）：
  - 不用账号：上传后得到一个随机链接，只有拿到链接的人能看结果
  - 曲目可以从谱子库里选，也可以上传谱子截图：系统自动识谱（看图识谱/score_ocr.py），识谱完直接分析
  - 一次分析一个，其余排队；识谱单独排队（主要是等大模型回答，不占 CPU）
  - 录音分析完压缩成 MP3，和结果一起保留 RETENTION_DAYS 天（0 = 一直保留，现在的设置：留着做历史和对比）；合唱谱一直没选声部的，CONFIRM_DAYS 天后删除
  - 识谱每天最多 OCR_DAILY_LIMIT 次（网站不用登录，防止费用失控）

识谱用的大模型（兼容 OpenAI 接口），用环境变量设置：
  OCR_BASE_URL   默认 http://127.0.0.1:8101/v1（node3 本机 H200 上用 vLLM 部署的 Qwen3.8-27B-FP8）
                 也可以用阿里云百炼 https://dashscope.aliyuncs.com/compatible-mode/v1
  OCR_MODEL      默认 qwen3.8-27b-fp8
  OCR_KEY_FILE   存放密钥的文件，默认 /etc/singing/ocr.key（本机模型不需要；外部服务没有密钥就关闭识谱功能）
  OCR_SECOND_BASE_URL / OCR_SECOND_MODEL   第二个模型（可选），认标题/调号、复核没把握的行
"""
import asyncio
import glob
import hashlib
import html
import json
import math
import mimetypes
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import markdown

import jianpu
import score_edit
import pitch_fit
import prosection
import history
import secrets
import library
import i18n
from i18n import T, quote_title
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                   # 视唱网站\
ANALYZE = os.path.join(ROOT, "analyze_singing.py")
RHYTHM = os.path.join(ROOT, "速度节奏分析", "rhythm_analysis.py")
FIT = os.path.join(ROOT, "score_fit.py")                       # 录音和谱子对不对得上（10-26）
SCORES = os.path.join(HERE, "scores")                          # 谱子库：*.score.txt
DATA = os.environ.get("SINGING_DATA", os.path.join(HERE, "data"))
JOBS = os.path.join(DATA, "jobs")
RETENTION_DAYS = int(os.environ.get("SINGING_RETENTION_DAYS", "0"))   # 0 = 一直保留（2026-10-15 起：留着做历史和对比）
def keep_text():
    """结果保留多久的说法（随当前语言）"""
    return T("保留 {n} 天后自动删除", n=RETENTION_DAYS) if RETENTION_DAYS > 0 else T("会一直保留")
CONFIRM_DAYS = 2
MAX_MB = 40
MAX_IMAGE_MB = 20      # 谱子截图或 PDF
MAX_PDF_PAGES = 10
# 页面上"保存好你的历史链接"里给的网址（网站对外的地址，结尾不要 /）
SITE_URL = os.environ.get("SITE_URL", "http://localhost:8090").rstrip("/")

# 手机录音常见格式：iPhone 语音备忘录 .m4a（老版本 .qta/.caf）；安卓录音机 .m4a .mp3 .amr .aac .3gp .3ga .awb .ogg 等
ALLOWED = {".m4a", ".mp3", ".wav", ".aac", ".ogg", ".flac", ".amr", ".wma", ".mp4", ".3gp", ".3ga", ".awb", ".opus",
           ".webm", ".caf", ".qta", ".aif", ".aiff", ".mpga", ".mpeg", ".mov", ".m4b"}
AUDIO_TYPES = {"audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/m4a": ".m4a", "audio/aac": ".aac", "audio/x-aac": ".aac",
               "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/wave": ".wav",
               "audio/amr": ".amr", "audio/3gpp": ".3gp", "video/3gpp": ".3gp", "audio/ogg": ".ogg", "audio/opus": ".opus",
               "audio/webm": ".webm", "audio/flac": ".flac", "audio/x-caf": ".caf", "video/mp4": ".mp4", "video/quicktime": ".mov"}
# 谱子：截图、照片（iPhone 照片是 .heic）或 PDF
IMAGE_ALLOWED = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".heic", ".heif", ".pdf"}
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic", "image/heif": ".heif",
               "image/gif": ".gif", "image/bmp": ".bmp", "application/pdf": ".pdf"}
PARTS = [("", "全部（只有一个声部的谱子选这个）"), ("S", "女高音（S.）"), ("A", "女低音（A.）"),
         ("T", "男高音（T.）"), ("B", "男低音（B.）"),
         # 没有 S.A.T.B. 标记、上下几行一组的多声部谱：按行组里第几行
         ("V1", "第一声部，一般是主旋律（上面一行）"), ("V2", "第二声部，和声（下面一行）"), ("V3", "第三声部（最下面一行）")]   # 11-03 以前叫"第一行"……
os.makedirs(JOBS, exist_ok=True)

OCR_BASE_URL = os.environ.get("OCR_BASE_URL", "http://127.0.0.1:8101/v1")
OCR_MODEL = os.environ.get("OCR_MODEL", "qwen3.8-27b-fp8")
OCR_LOCAL = OCR_BASE_URL.startswith(("http://127.0.0.1", "http://localhost"))
# 第二个模型（可选）：认标题/调号、复核主模型没把握的行。本机 Qwen3.8：http://127.0.0.1:8101/v1、qwen3.8-27b-fp8
OCR_SECOND_BASE_URL = os.environ.get("OCR_SECOND_BASE_URL", "")
OCR_SECOND_MODEL = os.environ.get("OCR_SECOND_MODEL", "")
OCR_KEY_FILE = os.environ.get("OCR_KEY_FILE", "/etc/singing/ocr.key")
OCR_DAILY_LIMIT = int(os.environ.get("OCR_DAILY_LIMIT", "300"))
QUEUE_MAX = int(os.environ.get("QUEUE_MAX", "60"))            # 排队（等分析 + 等识谱）超过这么多就请人稍后再试，免得被刷爆
MIN_FREE_GB = float(os.environ.get("MIN_FREE_GB", "20"))      # 数据盘剩余空间少于这么多 GB 就暂停接收上传
OCR_WORKERS = int(os.environ.get("OCR_WORKERS", "24"))         # 一次识谱同时发几个请求
OCR_MAX_TOKENS = int(os.environ.get("OCR_MAX_TOKENS", "6000"))  # 每次回答最多多少 token（本机 Gemma 每个请求最长 16384）
OCR_THINK_MAX_TOKENS = int(os.environ.get("OCR_THINK_MAX_TOKENS", "12000"))  # 思考模式的回答上限（要写很长的推理）
COUNT_FILE = os.path.join(DATA, "ocr_count.json")

app = FastAPI(title="视唱分析", docs_url=None, redoc_url=None, openapi_url=None)
SID_COOKIE = "sid"


@app.middleware("http")
async def ensure_sid(request: Request, call_next):
    """每个浏览器发一个私密编号（十年有效）："我的历史"按它记人，不用登录"""
    sid = request.cookies.get(SID_COOKIE, "")
    fresh = not history.SID.match(sid)
    if fresh:
        sid = secrets.token_hex(16)
    request.state.sid = sid
    # 这个请求用中文还是英文（10-22）：右上角点过"English / 中文"的按 cookie，没点过的按浏览器语言（i18n.pick）
    i18n.LANG.set(i18n.pick(request.cookies.get(i18n.COOKIE), request.headers.get("accept-language")))
    response = await call_next(request)
    # 页面自己已经写了编号（/me?key=… 接上别的手机的历史）就不再发新的：以前两条都写，后写的新编号把钥匙盖掉，
    # 新手机、无痕窗口打开钥匙链接永远接不上（10-19 发现）
    own = any(k.lower() == b"set-cookie" and v.startswith(SID_COOKIE.encode() + b"=") for k, v in response.raw_headers)
    if fresh and not own and not request.url.path.startswith("/static/"):
        response.set_cookie(SID_COOKIE, sid, max_age=10 * 365 * 86400, samesite="lax", httponly=True)
    return response
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static"), html=True), name="static")   # html=True：打开文件夹时给 index.html（试听页）   # Vue、简谱组件、编辑器
SEP_ENABLED = os.environ.get("SINGING_SEP", "") == "1"     # node3 上有伴奏分离服务（singing-sep，见 伴奏分离/sep_worker.py）
SEP_TIMEOUT = int(os.environ.get("SEP_TIMEOUT", "240"))     # 等分离结果最多多少秒（模型常驻时一段录音几秒；服务刚启动要载模型）
# 只分离伴奏和人声（11-01，首页第 1 步选"分离伴奏和人声"）：音频最长 20 分钟（你定的；一首歌 3–5 分钟，分一次约半分钟）。
# 分离服务先做分析用的请求，前面可能还有别人的整首歌，所以最多等 30 分钟
SEP_ONLY_MAX_SEC = int(os.environ.get("SEP_ONLY_MAX_SEC", str(20 * 60)))
SEP_ONLY_TIMEOUT = int(os.environ.get("SEP_ONLY_TIMEOUT", "1800"))
SEP_QUIET_DB = 20                                            # 伴奏、人声有一路比另一路轻这么多（dB）：页面上说"这一路几乎没有声音"
ANALYZE_WORKERS = int(os.environ.get("ANALYZE_WORKERS", "6"))  # 同时分析几段录音（每段约 1.3 个核、600 MB 内存、20–40 秒）
OCR_JOBS = int(os.environ.get("OCR_JOBS", "4"))                # 同时识几份谱子（主要在显卡上算）
pool = ThreadPoolExecutor(max_workers=ANALYZE_WORKERS)
ocr_pool = ThreadPoolExecutor(max_workers=OCR_JOBS)
TRANSPOSE_MAX, TRANSPOSE_TIMEOUT = 6, 600   # 歌曲移调（11-09）：最多升高 / 降低几个半音；ffmpeg 最多做多久（秒）
sep_pool = ThreadPoolExecutor(max_workers=4)                    # 只分离伴奏和人声：线程只是等分离服务的结果，不占分析的位置
parts_pool = ThreadPoolExecutor(max_workers=1)                  # 合唱谱的其余声部：一次认一个，在后台慢慢做（11-03）
lock = threading.Lock()
queue_order = []                                                # 排队中的任务 id
ocr_waiting = set()                                             # 已交给识谱、还没识完的任务 id


def ocr_key():
    if OCR_LOCAL:
        return "local"  # 本机模型不需要密钥
    try:
        with open(OCR_KEY_FILE, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def ocr_enabled():
    return bool(ocr_key())


# ---------------------------------------------------------------- 任务
def job_dir(jid):
    if not re.fullmatch(r"[0-9a-f]{32}", jid):
        raise HTTPException(404, "没有这个结果")
    d = os.path.join(JOBS, jid)
    if not os.path.isdir(d):
        raise HTTPException(404, "没有这个结果（可能已经过期删除了）")
    return d


def read_job(jid):
    with open(os.path.join(job_dir(jid), "job.json"), encoding="utf-8") as fh:
        return json.load(fh)


def write_job(jid, **kw):
    d = os.path.join(JOBS, jid)
    path = os.path.join(d, "job.json")
    with lock:
        job = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
        job.update(kw)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(job, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    return job


def score_path(jid, job):
    """这次分析用的谱子文件：自己核对过的（任务文件夹里的 score.txt）或谱子库里的"""
    if job.get("custom_score"):
        return os.path.join(JOBS, jid, "score.txt")
    if job.get("score", "").startswith("lib:"):
        return library.score_file(DATA, job["score"])
    return os.path.join(SCORES, job["score"]) if job.get("score") else None


def freeze_library_score(jid):
    """用谱子库谱子的：开始分析时把谱子库那一份存进这次结果（score.txt，lib_score 记着从哪首来，10-26）。以后结果页、AI 示范、
    改谱都用这一份——谱子库以后再变（别人又传、又改），这次的结果不跟着变。以前结果页读的是谱子库"现在"那份：10-26 21:20
    谱子库《我心快乐》被改成 32 小节，按 16 小节分析的十几次结果页上的谱子就对不上了"""
    job = read_job(jid)
    if job.get("custom_score") or not str(job.get("score", "")).startswith("lib:"):
        return job
    src = library.score_file(DATA, job["score"])
    if not src:
        return job
    data = score_edit.score_json(src)
    m = data["meta"]
    shutil.copy(src, os.path.join(JOBS, jid, "score.txt"))
    return write_job(jid, custom_score=True, lib_score=job["score"], visual=score_edit.data_to_visual(data), title=m.get("title") or "",
                     key=m.get("key") or "C", beats_per_bar=m.get("beats_per_bar") or 4, tempo=m.get("tempo") or 0)


PART_ORDER = ["S", "A", "T", "B", "V1", "V2", "V3"]          # 总谱上从上到下的顺序
PART_SHORT = {"S": "S.", "A": "A.", "T": "T.", "B": "B.", "V1": "Ⅰ", "V2": "Ⅱ", "V3": "Ⅲ"}   # 总谱左边的声部记号（和原谱一样写 S. A. T. B.，合在一行写成 S.A.；第一、二、三声部 Ⅰ Ⅱ Ⅲ）
PART_SUB = {"V1": "上面一行，一般是主旋律", "V2": "下面一行，一般是和声", "V3": "最下面一行"}   # 首页选声部时的说明


def sung_part(job):
    """这次唱的是合唱谱的哪个声部（S/A/T/B/V1…）；不是合唱谱返回 ""。识谱的看选的声部，用谱子库的看那首歌记着的声部"""
    if job.get("part") in PART_ORDER:
        return job["part"]
    song = library.song_by_value(DATA, job.get("lib_score") or job.get("score") or "")
    return song["part"] if song and song.get("part") in PART_ORDER else ""


def part_scores(jid, job):
    """合唱谱同一首歌的各个声部（11-03 结果页的总谱）：{声部: 谱子文件}，自己的声部是这次的谱子。
    别的声部第一次用到时存一份进结果文件夹（parts/声部.score.txt），以后谱子库再变也不跟着变（和 freeze_library_score 一样）。
    哪里来：上传图片识谱的 → 同一张图其余声部的识谱缓存（后台 run_other_parts 认的，还没认完的下次打开再补）；用谱子库的 → 库里同名的其余声部"""
    mine = sung_part(job)
    me = score_path(jid, job)
    if not mine or not me or not os.path.exists(me):
        return {}
    out, pdir = {mine: me}, os.path.join(JOBS, jid, "parts")
    if os.path.isdir(pdir):
        for f in os.listdir(pdir):
            if f.endswith(".score.txt") and f[:-10] in PART_ORDER:
                out.setdefault(f[:-10], os.path.join(pdir, f))
    new = {}
    if job.get("score_hash") and job.get("found_parts"):
        sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
        import score_ocr  # noqa: E402
        for p in job["found_parts"]:
            got = library.cache_get(DATA, job["score_hash"], p) if p not in out else None
            if got and got.get("visual"):
                new[p] = score_ocr.visual_to_score(got["title"], got["key"], got["beats_per_bar"], got["tempo"], got["visual"])[0]
    lib = job.get("lib_score") or job.get("score") or ""
    if not str(lib).startswith("lib:"):                      # 识谱的：谱子库里同名、同声部的那首（识谱缓存换了版本号就找不到了）
        lib = "lib:" + library.song_id(job.get("title") or "", mine)
    for p, f in library.other_parts(DATA, library.song_by_value(DATA, lib)).items():
        if p not in out and p not in new and p in PART_ORDER:
            new[p] = open(f, encoding="utf-8").read()
    for p, text in new.items():
        os.makedirs(pdir, exist_ok=True)
        with open(os.path.join(pdir, p + ".score.txt"), "w", encoding="utf-8") as fh:
            fh.write(text)
        out[p] = os.path.join(pdir, p + ".score.txt")
    return out


PART_GAIN = 0.05   # 别的声部和录音对齐的代价低这么多（5%）才算"唱的是另一个声部"


def part_check(jid, log):
    """合唱谱：录音更像在唱哪个声部（11-03）。第一遍分析测完音高以后调：各声部的谱子都和录音对齐一次（score_fit.py --part，几秒），
    代价最低的比现在的低 5% 以上就返回那个声部，否则返回 None。几个声部在唱到的这段差不多一样时代价也差不多，不换。
    选了"让电脑判断"、谱子是刚识谱的：其余声部还在后台认（run_other_parts），最多等 4 分钟"""
    job = read_job(jid)
    for _ in range(48):
        if not (job.get("part_auto") and other_parts_todo(job)):
            break
        time.sleep(5)
        job = read_job(jid)
    mine, files = sung_part(job), part_scores(jid, job)
    if len(files) < 2 or mine not in files:
        return None
    n = len(score_edit.score_json(files[mine])["bars"])
    files = {p: f for p, f in files.items() if p == mine or len(score_edit.score_json(f)["bars"]) == n}
    cmd = [sys.executable, FIT, os.path.join(JOBS, jid)] + [a for p, f in files.items() for a in ("--part", f"{p}={f}")]
    if job.get("start"):
        cmd += ["--start", str(job["start"])]
    if job.get("bar_to"):
        cmd += ["--bars", f'{int(job.get("bar_from") or 1)}-{int(job["bar_to"])}']
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                             env=dict(os.environ, PYTHONIOENCODING="utf-8", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2",
                                      MKL_NUM_THREADS="2", NUMBA_NUM_THREADS="2"))
        costs = json.loads(out.stdout.strip().splitlines()[-1])
    except Exception as e:                                   # noqa: BLE001
        log.write(f"\n唱的是哪个声部：没算成（{str(e)[:120]}）\n")
        return None
    if mine not in costs:
        return None
    write_job(jid, part_costs=costs)
    best = min(costs, key=costs.get)
    log.write("\n唱的是哪个声部（和各声部对齐的代价，越小越像）：" + "，".join(
        f"{library.PART_NAMES.get(p, p)} {c:g}" for p, c in sorted(costs.items(), key=lambda kv: PART_ORDER.index(kv[0]))) + "\n")
    return best if best != mine and costs[best] < costs[mine] * (1 - PART_GAIN) else None


def switch_part(jid, new):
    """这次结果换成合唱谱的另一个声部（11-03）：谱子换成那个声部的，原来的声部存进 parts/（总谱照样排得出来）。
    用谱子库的，同时记成谱子库里那个声部（练习记录按这首歌的这个声部归）。不重新分析，调用的人自己排队"""
    job = read_job(jid)
    files, old = part_scores(jid, job), sung_part(job)
    if new not in files or new == old:
        return False
    d, pdir = os.path.join(JOBS, jid), os.path.join(JOBS, jid, "parts")
    text = open(files[new], encoding="utf-8").read()
    os.makedirs(pdir, exist_ok=True)
    shutil.copy(score_path(jid, job), os.path.join(pdir, old + ".score.txt"))
    if os.path.exists(os.path.join(pdir, new + ".score.txt")):
        os.remove(os.path.join(pdir, new + ".score.txt"))
    with open(os.path.join(d, "score.txt"), "w", encoding="utf-8") as fh:
        fh.write(text)
    data = score_edit.score_json(os.path.join(d, "score.txt"))
    fields = dict(part=new, custom_score=True, visual=score_edit.data_to_visual(data), part_hint=None,
                  part_from=job.get("part_from") or old)
    lib = library.other_parts(DATA, library.song_by_value(DATA, job.get("lib_score") or job.get("score") or ""))
    if new in lib:                                           # 谱子库里那个声部的编号
        sid = "lib:" + os.path.basename(lib[new])[:-len(".score.txt")]
        fields["lib_score"] = sid
        if str(job.get("score", "")).startswith("lib:"):
            fields["score"] = sid
    write_job(jid, **fields)
    return True


def drop_old_results(d):
    """重新分析之前，旧的总评、示范、PDF、和以前比作废（编辑器保存、换声部时用）"""
    for f in os.listdir(d):
        if f.startswith("contour_") or (f.startswith("demo_") and f.endswith(".mp3")) or f.startswith("svs_var_") or \
                f in ("summary.json", "summary.md", "report.pdf", "svs_status.json", "svs_request.json", "pair.json", "progress.json",
                      "summary_en.json", "progress_en.json", "report_en.pdf"):
            os.remove(os.path.join(d, f))


def from_image(job):
    """谱子是看图识谱来的（上传了图片 / PDF）；谱子库的谱子存在这次结果里的那一份（lib_score）不算"""
    return bool(job.get("custom_score")) and not job.get("lib_score")


def person_key(sid):
    """一个人的标识（谱子库记是谁传的、谱子可能写错时每人只算一次用）：网站认出的同一个人的所有浏览器编号里最小的那个"""
    if not sid:
        return ""
    try:
        return min(linked_sids(sid))
    except Exception:                                        # noqa: BLE001
        return sid


def reuse_library(fields, part):
    """识谱结果的旋律和谱子库里有人核对过的某一首一样（≥ library.SAME_SONG，曲名识错也算）：直接用核对过的那一版，
    调号、速度用这次图上的（简谱换调不改唱名）。返回 (要写进这次结果的字段, 那首歌的编号或 None)（10-26）"""
    sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
    import score_ocr  # noqa: E402
    to_score = lambda t, k, b, tp, v: score_ocr.visual_to_score(t, k, b, tp, v)[0]
    try:
        sid, song, sim, _ = library.match(DATA, fields.get("title") or "", part, fields.get("visual") or "", to_score)
        # 曲名完全一样（括号里的说明也一样）、旋律到 SAME_TITLE_OK 的也用（10-28：反复版 PDF 识谱丢了很多低音点，旋律只有 0.79，
        # 曲名一样、谱子库里有核对过的，却用了错一半的识谱结果）。曲名一样、旋律差得多的是另一版，match 已经分开了
        same_title = song is not None and library.name_key(fields.get("title") or "") == library.name_key(song.get("title") or "")
        vis = library.verified_visual(song) if song is not None and (sim >= library.SAME_SONG or same_title and sim >= library.SAME_TITLE_OK) else None
    except Exception:                                        # noqa: BLE001  出问题就照旧用识谱结果
        vis = None
    if not vis:
        return fields, None
    return dict(fields, visual=vis, title=song["title"]), sid


def enqueue(jid):
    write_job(jid, status="queued", queued=time.time())      # queued → started = 在分析排队里等了多久（显卡监控/summary.py 统计）
    with lock:
        queue_order.append(jid)
    pool.submit(run_job, jid)


def score_has_intro(jid):
    """这次的谱子开头有没有不唱的小节（前奏）"""
    try:
        p = score_path(jid, read_job(jid))
        bars = jianpu.parse(p) if p and os.path.exists(p) else []
        return bool(bars) and bool(bars[0].get("mute"))
    except Exception:                                        # noqa: BLE001
        return False


def separate_wait(jid, d, audio, log):
    """有伴奏分离服务时：请它把录音分成人声和伴奏（sep_request.json → sep_status.json），等结果。
    返回 sep_status 的内容；没有服务、超时或失败返回 None（照常用原录音分析）"""
    if not SEP_ENABLED:
        return None
    for f in ("sep_status.json", "vocals.wav", "accomp.wav", "vocals.mp3"):
        if os.path.exists(os.path.join(d, f)):
            os.remove(os.path.join(d, f))
    tmp = os.path.join(d, "sep_request.json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"audio": os.path.abspath(audio), "created": time.time(), "intro": score_has_intro(jid)}, fh)   # 谱子有前奏：伴奏轻也算有伴奏（10-27）
    os.replace(tmp, os.path.join(d, "sep_request.json"))
    write_job(jid, stage="sep")
    t0 = time.time()
    while time.time() - t0 < SEP_TIMEOUT:
        time.sleep(1)
        try:
            with open(os.path.join(d, "sep_status.json"), encoding="utf-8") as fh:
                st = json.load(fh)
        except (OSError, ValueError):
            continue
        if st.get("status") == "done":
            why = "（谱子有前奏，伴奏轻也算）" if st.get("has_accomp") and st.get("intro") and (st.get("ratio_db") or 0) <= -8 else ""
            log.write(f"伴奏分离：伴奏比人声 {st.get('ratio_db'):+} dB → {'有伴奏' + why + '，用分离出的人声分析、按伴奏的拍子计时' if st.get('has_accomp') else '清唱，用原录音分析'}（{st.get('seconds')} 秒）\n")
            log.flush()
            return st
        if st.get("status") == "failed":
            log.write(f"伴奏分离没有成功（{st.get('error')}），用原录音分析\n")
            return None
    log.write(f"伴奏分离超过 {SEP_TIMEOUT} 秒没有结果，用原录音分析\n")
    if os.path.exists(os.path.join(d, "sep_request.json")):
        os.remove(os.path.join(d, "sep_request.json"))
    return None


# 失败了自动再试一次（10-30，第 21 讲）：分析、识谱、AI 示范偶尔因为一时的原因失败（内存紧、显卡忙、模型服务刚重启），
# 隔 RETRY_DELAY 秒再试；只试一次，还不行才算失败。识谱"没认出谱子"是图本身的问题，再试结果一样，不重试
RETRY_DELAY = 60
OCR_NO_RETRY = ("没有找到", "图上没有找到", "没有认出")


def retry_later(jid, flag, fn):
    """还没自动重试过的：job.json 里记下 flag（重试的时间），RETRY_DELAY 秒后交给 fn(jid)，返回 True；重试过的返回 False。
    等的时候网站重启了也不要紧：启动时按状态（排队、识谱中）重新排上"""
    if read_job(jid).get(flag):
        return False
    write_job(jid, **{flag: time.time()})
    t = threading.Timer(RETRY_DELAY, lambda: os.path.isdir(os.path.join(JOBS, jid)) and fn(jid))   # 等的时候被管理员删了就不排
    t.daemon = True
    t.start()
    return True


def analysis_failed(jid, err, log):
    """分析出错：第一次自动再排一次队（返回 True，log 已经关了）；重试过的标"失败"（返回 False）"""
    if retry_later(jid, "retried", enqueue):
        log.write(f"\n分析出错：{err[:300]}\n{RETRY_DELAY} 秒后自动再试一次\n")
        log.close()
        write_job(jid, status="queued", stage=None, first_error=err[:500])
        return True
    write_job(jid, status="error", error=err, finished=time.time())
    return False


# ---------------------------------------------------------------- 只分离伴奏和人声（11-01）
def submit_sep(jid):
    write_job(jid, status="queued", stage=None, queued=time.time())
    sep_pool.submit(run_separate, jid)


def run_separate(jid):
    """首页选了"分离伴奏和人声"：请分离服务做整首分离（mode=full：立体声，人声、伴奏各一个 mp3），等结果。
    不分析、不算声纹、不听唱谱唱词、不进练习记录——录音多半是别人唱的歌（见第 22 讲）"""
    d = os.path.join(JOBS, jid)
    if not os.path.isdir(d):                                 # 排队时被删除了
        return
    job = read_job(jid)
    if job.get("tool") == "transpose":                       # 音频工具·歌曲移调（11-09）：不用分离服务，本机 ffmpeg 做
        return run_transpose(jid)
    piano = job.get("tool") == "piano"                       # 分离钢琴和其他乐器（11-09）：分离服务的 mode=piano（BS-RoFormer SW 6 轨）
    outs = ("sep_piano.mp3", "sep_rest.mp3") if piano else ("sep_vocals.mp3", "sep_accomp.mp3")
    for f in ("sep_status.json",) + outs:
        if os.path.exists(os.path.join(d, f)):
            os.remove(os.path.join(d, f))
    write_job(jid, status="running", started=time.time(), stage="sep")
    st, err = {}, None
    with open(os.path.join(d, "log.txt"), "a" if job.get("retried") else "w", encoding="utf-8") as log:
        if not SEP_ENABLED:
            err = "伴奏分离服务没有开（SINGING_SEP）"
        else:
            tmp = os.path.join(d, "sep_request.json.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"audio": os.path.abspath(os.path.join(d, job["file"])), "mode": "piano" if piano else "full",
                           "created": time.time()}, fh)
            os.replace(tmp, os.path.join(d, "sep_request.json"))
            log.write(f"{'分离钢琴和其他乐器' if piano else '只分离伴奏和人声'}：{job.get('orig_name')}，{job.get('audio_sec')} 秒\n")
            t0 = time.time()
            while time.time() - t0 < SEP_ONLY_TIMEOUT:
                time.sleep(1)
                try:
                    with open(os.path.join(d, "sep_status.json"), encoding="utf-8") as fh:
                        st = json.load(fh)
                except (OSError, ValueError):
                    continue
                if st.get("status") in ("done", "failed"):
                    break
            ok = st.get("status") == "done" and all(os.path.exists(os.path.join(d, f)) for f in outs)
            if ok:
                log.write(f"分好了：{'钢琴比其他' if piano else '伴奏比人声'} {st.get('ratio_db'):+} dB，{st.get('kbps')} kbps，{st.get('seconds')} 秒\n")
                write_job(jid, status="done", finished=time.time(), stage=None, sep_ratio=st.get("ratio_db"), sep_kbps=st.get("kbps"))
                return
            err = st.get("error") or ("分离没有成功" if st.get("status") in ("done", "failed") else f"等了 {SEP_ONLY_TIMEOUT} 秒还没有结果")
            if os.path.exists(os.path.join(d, "sep_request.json")):
                os.remove(os.path.join(d, "sep_request.json"))
        log.write(f"出错：{err}\n")
    if SEP_ENABLED and retry_later(jid, "retried", submit_sep):     # 和分析一样：一时的原因（服务刚重启、显卡忙）自动再试一次
        write_job(jid, status="queued", stage=None, first_error=err[:500])
        return
    write_job(jid, status="error", error=err, finished=time.time(), stage=None)


KEY_NAMES = ["C", "♭D", "D", "♭E", "E", "F", "♯F", "G", "♭A", "A", "♭B", "B"]


def transpose_word(n):
    """升高 2 个半音 / 降低 3 个半音"""
    return T("升高 {n} 个半音", n=n) if n > 0 else T("降低 {n} 个半音", n=-n)


def run_transpose(jid):
    """音频工具·歌曲移调（11-09 你定的）：整首歌（伴奏和人声一起）升高或降低几个半音，速度不变，结果放"我的历史"，不是练习。
    ffmpeg 的 rubberband 滤镜（node3 上 librubberband 3.3）：pitchq=quality 音质优先；formant=preserved 人声音色不变
    （升高了不像小孩、降低了不像变声）；channels=together 立体声两路一起处理，左右不错位。127 秒的歌 3 秒做完，长度不变。
    存成 shifted.mp3（192 kbps）"""
    d = os.path.join(JOBS, jid)
    job = read_job(jid)
    n = int(job.get("semis") or 0)
    out, tmp = os.path.join(d, "shifted.mp3"), os.path.join(d, "shifted.tmp.mp3")
    write_job(jid, status="running", started=time.time(), stage="transpose")
    err = ""
    with open(os.path.join(d, "log.txt"), "a" if job.get("retried") else "w", encoding="utf-8") as log:
        log.write(f"歌曲移调：{job.get('orig_name')}，{job.get('audio_sec')} 秒，{transpose_word(n)}\n")
        try:
            if not 1 <= abs(n) <= TRANSPOSE_MAX:
                raise ValueError(f"移调的半音数不对：{n}")
            for f in (out, tmp):
                if os.path.exists(f):
                    os.remove(f)
            t0 = time.time()
            r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", os.path.join(d, job["file"]), "-vn",
                                "-af", f"rubberband=pitch={2 ** (n / 12):.6f}:pitchq=quality:formant=preserved:channels=together",
                                "-c:a", "libmp3lame", "-b:a", "192k", tmp], capture_output=True, text=True, timeout=TRANSPOSE_TIMEOUT)
            if r.returncode or not os.path.exists(tmp) or os.path.getsize(tmp) < 1000:
                raise RuntimeError((r.stderr or "")[-400:] or f"ffmpeg 返回 {r.returncode}")
            os.replace(tmp, out)
            log.write(f"移好了：{time.time() - t0:.1f} 秒\n")
            write_job(jid, status="done", finished=time.time(), stage=None)
            return
        except Exception as e:                               # noqa: BLE001
            err = str(e)[:500] or type(e).__name__
            log.write(f"出错：{err}\n")
    write_job(jid, status="error", error=err, finished=time.time(), stage=None)


def run_job(jid):
    d = os.path.join(JOBS, jid)
    with lock:
        if jid in queue_order:
            queue_order.remove(jid)
    if not os.path.isdir(d):  # 排队时被删除了
        return
    if read_job(jid).get("sep_only"):                        # 只分离伴奏和人声（11-01）：不分析（管理员"重新分析"之类走到这里时）
        return run_separate(jid)
    if read_job(jid).get("score_only"):                      # 只传了谱子、没有录音（10-20）：不分析，直接请 AI 示范
        if read_job(jid).get("demo_rec"):                    # 示范带原声（11-09）：先把原声和谱子对上（竖线跟着走），不打分
            demo_align(jid)
        write_job(jid, status="done", finished=time.time(), stage=None)
        try:
            svs_request(jid)
        except Exception as e:                               # noqa: BLE001
            print("AI 示范请求没写成：", e)
        return
    write_job(jid, status="running", started=time.time())
    job = freeze_library_score(jid)
    audio = os.path.join(d, job["file"])
    log = open(os.path.join(d, "log.txt"), "a" if job.get("retried") else "w", encoding="utf-8")   # 自动重试的接着写：第一次为什么出错留着
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",  # 不缓冲：进度条要边分析边读输出
               OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2", NUMBA_NUM_THREADS="2")  # 每段最多 2 个核，几段同时分析时不互相抢
    try:
        sep = separate_wait(jid, d, audio, log)
        has_accomp = bool(sep and sep.get("has_accomp") and os.path.exists(os.path.join(d, "vocals.wav")))
        write_job(jid, stage=None, has_accomp=has_accomp, sep_ratio=sep.get("ratio_db") if sep else None)
        ana_audio = os.path.join(d, "vocals.wav") if has_accomp else audio   # 有伴奏：人声定音高，伴奏定时间
        cmd = [sys.executable, ANALYZE, ana_audio, "--out", d, "--highpass", "auto"]
        if has_accomp:
            cmd += ["--accomp", os.path.join(d, "accomp.wav")]
        if job.get("start"):
            cmd += ["--start", str(job["start"])]
        score = score_path(jid, job)
        cmd += ["--score", score] if score else ["--no-score"]
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, check=True, timeout=900)
        if score and not read_job(jid).get("part_checked"):    # 合唱谱：录音更像哪个声部（11-03，part_check）
            new = part_check(jid, log)
            write_job(jid, part_checked=True)
            if new and read_job(jid).get("part_auto") and switch_part(jid, new):   # 选了"让电脑判断"：换过来，音高不用重测，再对齐一遍
                log.write(f"\n听出来唱的是{library.PART_NAMES.get(new, new)}：换成这个声部，重新对齐一遍\n")
                job = read_job(jid)
                score = score_path(jid, job)
                cmd[cmd.index("--score") + 1] = score
                subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, check=True, timeout=900)
            elif new:                                        # 自己选了声部：结果页提示，人决定换不换
                write_job(jid, part_hint=new)
        voice_embed_job(jid, ana_audio, log)                 # 声纹：认人用（有伴奏时 ana_audio 是分离出的人声）
        kind_detect_job(jid, ana_audio, score, log)          # 唱谱还是唱词：听出来（要在写"和以前比"之前）
        if job.get("custom_score") or str(job.get("score", "")).startswith("lib:"):
            # 10-24：谱子库的谱子以前不判断（try_partial 要识谱时的 visual），整首唱一遍、谱上有反复的录音被按"唱两遍"硬对，
            # 速度算成 200 拍/分、竖线跑得比声音快（《我心快乐》第 2、3 次）
            score = try_partial(jid, cmd, log, env) or score
        if score:
            write_job(jid, stage="rhythm")
            cmd = [sys.executable, RHYTHM, ana_audio, "--score", score, "--result-dir", d]
            if job.get("start"):
                cmd += ["--start", str(job["start"])]
            try:
                subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, check=True, timeout=600)
            except subprocess.CalledProcessError as e:
                if e.returncode < 0:                         # 被停掉（网站重启）：交给外面重新排队
                    raise
                log.write("\n速度节奏分析没有成功，只给出音准的结果\n")
            fit_job(jid, d, score, log)                      # 要在归进练习记录（auto_join / join_group）之前：它们也看这个
            write_job(jid, uncovered=uncovered_singing(d))   # 唱的地方有多少不在分析到的音附近（10-28，结果页看它）
            try:
                dup = dup_of_earlier(jid)
            except Exception:                                # noqa: BLE001
                dup = None
            if dup:                                          # 同一个录音文件又传了一次（文件被微信重新打包过，上传时没认出来）
                write_job(jid, duplicate_of=dup, join_to=None, join_auto=None)
                log.write(f"\n和 {dup[:8]} 是同一个录音（音高数据一模一样）：不加进练习记录，不写和以前比\n")
            try:
                if not dup:
                    auto_join(jid, log)
                    join_group(jid, log)
            except Exception as e:                           # noqa: BLE001
                log.write(f"\n加进练习记录没有成功：{e}\n")
            write_job(jid, score_doubt=score_doubt(d, read_job(jid))[0])   # 谱子可能选错：先不给分，总评里也不写分数（10-28）
            if ocr_enabled():
                write_job(jid, stage="summary")
                try:  # 简评写不出来不影响结果，详细数据照样有
                    import summary
                    summary.write_summary(d, score, OCR_BASE_URL, OCR_MODEL, ocr_key())
                except Exception as e:                       # noqa: BLE001
                    log.write(f"\n简评没有写成：{e}\n")
                try:  # 同一首歌以前交过：和以前比（同一个录音重复传的不写）
                    if not read_job(jid).get("duplicate_of"):
                        progress_review(jid, score, log)
                except Exception as e:                       # noqa: BLE001
                    log.write(f"\n和以前比的点评没有写成：{e}\n")
        write_job(jid, status="done", finished=time.time())
    except subprocess.CalledProcessError as e:
        if e.returncode < 0:  # 分析程序被停掉（多半是网站重启）：不算失败，留着录音，重启后接着分析
            write_job(jid, status="queued", stage=None)
            log.close()
            return
        if analysis_failed(jid, str(e), log):
            return
    except Exception as e:                                   # noqa: BLE001
        if analysis_failed(jid, str(e), log):
            return
    log.close()
    keep_recording(jid, audio)
    if read_job(jid).get("status") == "done":
        try:
            svs_request(jid)
        except Exception as e:                                   # noqa: BLE001
            print("AI 示范请求没写成：", e)
        import ai_en                                             # AI 评语的英文版：Gemma 在后台翻（10-22，见 ai_en.py），不耽误出结果
        threading.Thread(target=ai_en.ensure_en, args=(d,), daemon=True).start()
    for f in ("vocals.wav", "accomp.wav"):                   # 分析用的分离文件（每个十几 MB）用完就删，vocals.mp3 留给 AI 克隆
        if os.path.exists(os.path.join(d, f)):
            os.remove(os.path.join(d, f))


SVS_PENDING_MAX = 1800   # 请求发出 30 分钟还没结果，就当没有（后台程序没开或者卡住了）


GENDER_MODEL = os.environ.get("GENDER_MODEL", "/data/voice/models/gender_lr_eres2netv2.json")   # 男女分类器（声纹/gender_train.py 训练的，和声纹同一个模型）
_gender_model = {}


def voice_gender(sid):
    """没标男女的人：用分类器看这个人所有录音的声纹，平均"是女声的把握"。返回 (把握, 几段) 或 None（没有分类器、没有声纹）。
    一段一段地看会摇摆（10-20：一位学员两段《主是我的诗歌》0.97、0.98，两段练习曲 0.51、0.38），所以按人平均"""
    if not sid or not history.SID.match(sid):
        return None
    try:
        mt = os.path.getmtime(GENDER_MODEL)
        if _gender_model.get("mtime") != mt:
            _gender_model.update(json.load(open(GENDER_MODEL, encoding="utf-8")), mtime=mt)
    except (OSError, ValueError):
        return None
    w, b = _gender_model["w"], _gender_model["b"]
    ps = []
    for x in {sid} | linked_sids(sid):
        for j in history.load(DATA, x).get("jobs", []):
            v = voice_of(j)
            if not v or len(v) != len(w):
                continue
            z = sum(a * c for a, c in zip(w, v)) + b
            ps.append(1 / (1 + math.exp(-max(-30.0, min(30.0, z)))))
    return (sum(ps) / len(ps), len(ps)) if ps else None


def person_gender(sid):
    """管理员给这个人标的男女（这个人用过的任何一个浏览器上标的都算）："male" / "female" / ""（没标）"""
    if not sid or not history.SID.match(sid):
        return ""
    for x in {sid} | linked_sids(sid):
        g = history.load(DATA, x).get("gender")
        if g in ("male", "female"):
            return g
    return ""


def svs_request(jid):
    """请后台程序（node3 上的 singing-svs 服务，见 歌声合成/svs_worker.py）给这次结果做 AI 示范：
    在结果文件夹放一个 svs_request.json，后台做完写 svs_status.json 和 demo_fixed.mp3 / demo_clone.mp3"""
    job = read_job(jid)
    d = os.path.join(JOBS, jid)
    score = score_path(jid, job)
    if not score or not os.path.exists(score):
        return
    for f in os.listdir(d):
        if f == "svs_status.json" or (f.startswith("demo_") and f.endswith(".mp3")) or f.startswith("svs_var_"):
            os.remove(os.path.join(d, f))
    req = {"score": os.path.abspath(score), "sung_one": score_edit.sung_one(d),
           "key": job.get("key") or score_edit.read_meta(score).get("key"), "created": time.time()}
    if job.get("score_only"):
        req["all_voices"] = True
        req["no_clone"] = True                               # 示范的原声不克隆（11-09：457 原唱以前按练习做过克隆）                             # 只传了谱子（10-20）：不分男女，所有普通 AI 声音都做（没有录音，没有克隆）
    # 有录音的：10-24 起也不分男女（所有普通声音都列出来，选了再做）；先做哪种声音由示范程序按这个人唱的"1"定，
    # 不再用声纹的男女模型、也不看管理员标的男女
    if job.get("has_accomp") and os.path.exists(os.path.join(d, "vocals.mp3")) and not job.get("score_only"):
        req["audio"] = os.path.join(d, "vocals.mp3")        # 有伴奏：克隆声音用分离出的人声，别把钢琴也克隆进去（示范的原声不克隆，11-09）
    tmp = os.path.join(d, "svs_request.json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(req, fh, ensure_ascii=False)
    os.replace(tmp, os.path.join(d, "svs_request.json"))


def voice_label(lbl):
    """AI 示范声音的名字（10-19 改名：克隆的叫"克隆你自己的 AI 声音"，其他叫"普通 AI 声音 · 名字（男/女）"）；
    以前做好的 svs_status.json 里存的是旧名字，显示时换成新的"""
    if lbl == "我自己的声音（AI 克隆）":
        return "克隆你自己的 AI 声音"
    m = re.fullmatch(r"([^（]+)（AI (男|女)声(，.+)?）", lbl)
    return f"普通 AI 声音 · {m[1]}（{m[2]}{m[3] or ''}）" if m else lbl

def svs_info(jid):
    """结果页和 /job/<ID>/svs 用：AI 示范做好了没有、有哪几种声音、每个音在示范里的时间"""
    d = os.path.join(JOBS, jid)
    p = os.path.join(d, "svs_status.json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as fh:
                st = json.load(fh)
        except (OSError, ValueError):
            return {"status": "none", "voices": []}
        sung = score_edit.sung_one(d)
        sp = score_path(jid, read_job(jid))
        has_lyr = bool(score_lyrics(sp or "").strip("-_ "))
        kind = svs_singer_kind(sp, sung)                     # 唱的人像女声还是男声：声音列表先列同一种的（10-25）
        # 换了"1"的高度重做的（10-23）：{"high": 地址, "high_lyr": 地址, ...}；还在做的（var_pending）、做不成的（var_failed）网页据此显示
        made = {}
        for x in st.get("variants", []):
            if os.path.exists(os.path.join(d, x.get("file", ""))):
                made.setdefault(x["id"], {})[x["one"] + ("_lyr" if x.get("lyr") else "")] = f"/job/{jid}/demo/{x['name']}"
        def one_voice(v, lazy):
            return {"id": v["id"], "label": i18n.voice_text(voice_label(v["label"])), "credit": i18n.voice_text(v.get("credit", "")), "rank": svs_display_rank(v, kind),
                    "url": None if lazy else f"/job/{jid}/demo/{v['id']}", "lazy": lazy, "male": "（男" in v["label"], "one": svs_default_one(v, sung),
                    "vars": made.get(v["id"], {}), "can_one": bool(v.get("voice")),
                    # 能唱歌词：中文声音包、谱子有歌词。原来只给排第一的声音做唱词版（省时间），别的选了"唱词"再现做（10-23）
                    "can_lyr": bool(v.get("voice")) and v.get("voice") not in SVS_ONLY_SOLFEGE and has_lyr,
                    **({"lyr_url": f"/job/{jid}/demo/{v['id']}_lyr"} if v.get("lyr") and os.path.exists(os.path.join(d, v["lyr"])) else {})}
        # lazy：一开始只做主要的声音，别的先列出来、有人选到再做（10-23）
        voices = [one_voice(v, False) for v in st.get("voices", []) if os.path.exists(os.path.join(d, v.get("file", "")))] + \
                 [one_voice(v, True) for v in st.get("lazy", [])]
        working = st.get("status") == "working" and time.time() - st.get("started", 0) < SVS_PENDING_MAX
        var_pending = [f[len("svs_var_"):-5] for f in os.listdir(d) if f.startswith("svs_var_") and f.endswith(".json")
                       and time.time() - os.path.getmtime(os.path.join(d, f)) < SVS_PENDING_MAX]
        return {"status": "working" if working else ("done" if any(v["url"] for v in voices) else "failed"), "voices": voices,
                "timeline": st.get("timeline", []), "bpm": st.get("bpm"), "gender": st.get("gender"),
                "var_pending": var_pending, "var_eta": svs_eta(d, var_pending, st.get("timeline", [])), "var_failed": st.get("var_failed", [])}
    rp = os.path.join(d, "svs_request.json")
    if os.path.exists(rp):
        return {"status": "pending" if time.time() - os.path.getmtime(rp) < SVS_PENDING_MAX else "failed", "voices": []}
    return {"status": "none", "voices": []}


SVS_SLOTS = int(os.environ.get("SVS_VAR_SLOTS", "4") or 4)   # 后台同时做几份（和 svs_worker.VAR_SLOTS 一样，10-23 起 4 份）


def svs_one_secs(name, length):
    """现做的一份单独做大约几秒（10-27 卷积算法改成按经验挑以后实测，80 秒的歌）：普通声音 7.9 秒、唱词版 8.7 秒；克隆 16–19 秒。宁可说长一点"""
    if name.startswith("clone"):
        return 10 + 0.12 * length
    return (5 + 0.06 * length) * (1.1 if name.endswith("_lyr") else 1)


def svs_crowd(n):
    """几份同时做时互相抢显卡和 CPU：每份慢多少（10-27 实测两份同时做各 14–15 秒，单独 8–9 秒；三份克隆同时 31 秒，单独 17 秒）"""
    return min(2.5, 1 + 0.6 * max(0, n - 1))


def svs_eta(d, names, timeline):
    """现做的每一份大约要多久（网页上的进度条用，10-23）：{名字: {"elapsed": 已经等了几秒, "est": 一共大约几秒}}。
    后台程序最后点的先做、同时做 SVS_SLOTS 份；已经在做的有 .run 记号；整套示范在做时，现做的要等它做完（再加 60 秒）。
    10-27 以前按"15 秒 + 歌长 × 0.2、同时 2 份"估，《到主前》写"大约还要 28 秒"，实际 15 秒就好；显卡设置改了以后一份只要 8 秒左右"""
    if not names:
        return {}
    length = (timeline[-1][3] + 3) if timeline else 60
    slots = SVS_SLOTS
    now = time.time()
    running, waiting, main = {}, [], False                   # 所有结果里：在做的 {(文件夹, 名字): 开始时间}、排着的 [(请求时间, 文件夹, 名字)]
    for jid in os.listdir(JOBS):
        jd = os.path.join(JOBS, jid)
        try:
            fs = set(os.listdir(jd))
        except OSError:
            continue
        main = main or "svs_request.json" in fs
        for f in fs:
            if f.startswith("svs_var_") and f.endswith(".json"):
                n = f[len("svs_var_"):-5]
                try:
                    t_req = os.path.getmtime(os.path.join(jd, f))
                except OSError:
                    continue
                if f"svs_var_{n}.run" in fs:
                    running[(jd, n)] = os.path.getmtime(os.path.join(jd, f"svs_var_{n}.run"))
                else:
                    waiting.append((t_req, jd, n))
    waiting.sort(reverse=True)                               # 最后点的先做
    free = max(0, slots - len(running))
    busy = min(slots, len(running) + len(waiting))           # 马上会有几份同时在做
    out = {}
    for n in names:
        try:
            t0 = os.path.getmtime(os.path.join(d, f"svs_var_{n}.json"))
        except OSError:
            continue
        own = svs_one_secs(n, length) * svs_crowd(busy)
        if (d, n) in running:
            est = (running[(d, n)] - t0) + own
        else:
            pos = next((i for i, w in enumerate(waiting) if w[1] == d and w[2] == n), 0)
            wait = 0 if pos < free else ((pos - free) // slots + 1) * own
            est = (now - t0) + wait + own + (60 if main else 0)
        out[n] = {"elapsed": round(now - t0, 1), "est": round(max(est, now - t0 + 3))}
    return out


SVS_PC = {"C": 0, "C#": 1, "Db": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}
SVS_MORE = {"zhibin", "yunye", "ritsu"}   # 10-24 负责人定：挚彬、云野和 Liam 太像，波音リツ只会唱 do re mi，放到下面"更多普通 AI 声音"里；别的普通声音都放上面


# 声音列表的固定次序（10-25 负责人定）：男声 姜柯、Liam、Keiro；女声 绮萱；"更多"里男声 挚彬、云野，女声 波音リツ。
# 唱的人是女声：先女后男；是男声、或者只传了谱子（AI 示范页，负责人定的姜柯在最上面）：先男后女
SVS_TOP = {"male": ["jiangke", "liam", "keiro"], "female": ["qixuan"]}
SVS_MORE_BY = {"male": ["zhibin", "yunye"], "female": ["ritsu"]}


def svs_singer_kind(score, sung_hz):
    """唱的人这首歌的音区像女声还是男声（和示范后台、网页上的一样：pitch_fit.singer_kind）；只传了谱子的算男声（先列男声）"""
    if not sung_hz or not score or not os.path.exists(score):
        return "male"
    try:
        mel = pitch_fit.melody(score)
    except Exception:                                        # noqa: BLE001
        return "male"
    return pitch_fit.singer_kind(69 + 12 * math.log2(sung_hz / 440.0), mel) if mel else "male"


def svs_display_rank(v, kind="male"):
    """网页上声音的排序和分组（rank ≤ 1 在上面一组，> 1 在"更多普通 AI 声音"）：克隆 0；然后和唱的人同一种的普通声音、另一种的；
    "更多"里也是同一种的在前。后台的 rank 还管"先做哪个"，这里只管显示"""
    r = v.get("rank", 9)
    if v.get("id") == "clone" or r == 0:
        return 0
    kinds = [kind, "female" if kind == "male" else "male"]
    vid = v.get("voice")
    if vid in SVS_MORE:
        order = SVS_MORE_BY[kinds[0]] + SVS_MORE_BY[kinds[1]]
        return 2 + (order.index(vid) if vid in order else 9)
    order = SVS_TOP[kinds[0]] + SVS_TOP[kinds[1]]
    return (order.index(vid) + 1) / 10 if vid in order else 0.9


SVS_VAR_MAX = 40   # 一次结果最多换高度重做几份（防止被刷：每份要半分钟左右的显卡）
SVS_ONLY_SOLFEGE = {"ritsu", "daisuke"}   # 日语声音包：唱不了中文歌词，只唱唱名


def svs_default_one(v, sung):
    """这个 AI 声音的示范原来是按哪个"1"做的（和 svs_worker 一致）：有唱的"1"就都按它（mine）；
    没有（只传了谱子）：后台记下的推荐高度（10-24 起按旋律音域算，pitch_fit）；更早做的按调号——女声第 4 组（high）、男声第 3 组（low）"""
    if v.get("one"):                                         # 后台记下的（10-24 起有录音的另一种声音是同一个调、换了八度，不是 mine）
        return v["one"]
    if sung:
        return "mine"
    return "low" if "（男" in v.get("label", "") else "high"


SVS_ONE = re.compile(r"mine|high|low|u[1-5]|d([1-9]|1[0-9]|2[0-4])")   # "1"的高度：我唱的 / 谱上（女声）/ 低一组，或比谱上高 1–5、低 1–24 个半音（10-23）


def svs_one_midi(jid, job, one):
    """网页上选的"1"的高度 → MIDI 音高（和 svs_worker 的 key_midi 一样：调号第 4 组的"1"= 60 + 调号）；算不出返回 None。
    u3 = 比谱上（第 4 组）高 3 个半音，d14 = 低 14 个半音（低一组再低 2 个半音）"""
    if one == "mine":
        hz = score_edit.sung_one(os.path.join(JOBS, jid))
        return int(round(69 + 12 * math.log2(hz / 440.0))) if hz else None
    key = job.get("key") or score_edit.read_meta(score_path(jid, job) or "").get("key") or "C"
    shift = 0 if one == "high" else -12 if one == "low" else int(one[1:]) * (1 if one[0] == "u" else -1)
    return 60 + SVS_PC.get(key, 0) + shift


def keep_recording(jid, audio):
    """录音压缩成 MP3（单声道 64 kbps，每分钟约 0.5 MB）留着：改了谱子要重新分析，以后也要能回放。和结果一起 30 天后删除"""
    out = os.path.join(JOBS, jid, "recording.mp3")
    if os.path.abspath(audio) == os.path.abspath(out) or not os.path.exists(audio):
        return
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", audio, "-vn", "-ac", "1", "-b:a", "64k", out],
                       check=True, timeout=300, capture_output=True)
        write_job(jid, file="recording.mp3")
        os.remove(audio)
    except Exception:                                        # noqa: BLE001  压缩不成功就留着原文件
        pass


# ---------------------------------------------------------------- 识谱
def take_ocr_quota():
    """今天还能识谱吗？能就记一次。"""
    today = time.strftime("%Y-%m-%d")
    with lock:
        try:
            cnt = json.load(open(COUNT_FILE, encoding="utf-8"))
        except (OSError, ValueError):
            cnt = {}
        n = cnt.get(today, 0)
        if n >= OCR_DAILY_LIMIT:
            return False
        cnt = {today: n + 1}
        with open(COUNT_FILE, "w", encoding="utf-8") as fh:
            json.dump(cnt, fh)
    return True


def submit_ocr(jid):
    write_job(jid, ocr_queued=time.time())                   # ocr_queued → ocr_started = 在识谱排队里等了多久
    with lock:
        ocr_waiting.add(jid)
    ocr_pool.submit(run_ocr, jid)


def run_ocr(jid):
    try:
        _run_ocr(jid)
    finally:
        with lock:
            ocr_waiting.discard(jid)


def _run_ocr(jid):
    d = os.path.join(JOBS, jid)
    if not os.path.isdir(d):
        return
    try:
        sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
        import score_ocr  # noqa: E402  （用到时才导入）
        job = read_job(jid)
        part = job.get("part") or ""
        cached = library.cache_get(DATA, job.get("score_hash"), part)
        if cached and cached.get("need_part") and not job.get("part_asked"):
            write_job(jid, status="need_part", found_parts=cached["need_part"])
            return
        if cached and cached.get("visual"):                  # 同一个谱子文件以前识过：直接用
            audio_seconds(jid, job)
            fields, used = reuse_library({k: cached[k] for k in ("visual", "title", "key", "beats_per_bar", "tempo")}, part)
            start_analysis(jid, write_job(jid, ocr_cached=True, lib_used=used, **fields))
            if other_parts_todo(read_job(jid)):
                submit_other_parts(jid)
            return
        prog = {"page": 1, "pages": 1, "phase": "layout"}

        def ocr_log(msg):
            if msg.startswith("@page "):
                prog["page"], prog["pages"] = (int(x) for x in msg[6:].split("/"))
                prog["phase"] = "layout"
            elif msg.startswith("@"):
                prog["phase"] = msg[1:]
            else:
                return
            prog["t"] = time.time()                          # 这个阶段开始的时间（进度条在阶段里按时间慢慢走）
            write_job(jid, ocr_progress=dict(prog))
        write_job(jid, ocr_progress=dict(prog), ocr_started=time.time())
        res = score_ocr.recognize(os.path.join(d, job.get("score_src") or "score_image.png"), OCR_BASE_URL, OCR_MODEL, ocr_key(),
                                  part=job.get("part") or None,
                                  second=(OCR_SECOND_BASE_URL, OCR_SECOND_MODEL, ocr_key()) if OCR_SECOND_MODEL else None,
                                  max_tokens=OCR_MAX_TOKENS, think_max_tokens=OCR_THINK_MAX_TOKENS,
                                  timeout=300, workers=OCR_WORKERS, log=ocr_log, ask_part=not job.get("part_asked"))
        with open(os.path.join(d, "ocr_raw.txt"), "w", encoding="utf-8") as fh:
            fh.write(res["raw"])
        h = res["header"]
        fields = dict(ocr_seconds=round(res["seconds"]), ocr_usage=res.get("usage"), ocr_problems=res["problems"],
                      visual=res["visual"], title=h["title"], key=h["key"], beats_per_bar=h["beats_per_bar"], tempo=h["tempo"])
        library.cache_put(DATA, job.get("score_hash"), part, {k: fields[k] for k in
                                                           ("visual", "title", "key", "beats_per_bar", "tempo")})
        # 谱子库里有人核对过的同一首（按旋律认）：这次直接用核对过的那一版（识谱可能有错）；识谱结果照样作为一个候选进谱子库
        fields, used = reuse_library(fields, part)
        try:  # 加进谱库（同一首歌多次上传时一张图片一票；有核对过的版本时只作候选）；出问题不影响这次分析
            library.add_version(DATA, h["title"], part, h["key"], h["beats_per_bar"], h["tempo"], res["visual"], jid,
                                lambda t, k, b, tp, v: score_ocr.visual_to_score(t, k, b, tp, v)[0], person=person_key(job.get("owner")),
                                image=job.get("score_hash"))
        except Exception:                                    # noqa: BLE001
            pass
        audio_seconds(jid, job)                              # 记下录音长度（判断是不是只唱了一部分时要用）
        start_analysis(jid, write_job(jid, lib_used=used, **fields))
        if other_parts_todo(read_job(jid)):
            submit_other_parts(jid)
    except Exception as e:                                   # noqa: BLE001
        if type(e).__name__ == "NeedPart":                   # 合唱谱，先问声部
            library.cache_put(DATA, read_job(jid).get("score_hash"), "", {"need_part": e.parts})
            write_job(jid, status="need_part", found_parts=e.parts)
            return
        if not str(e).startswith(OCR_NO_RETRY) and retry_later(jid, "ocr_retried", submit_ocr):   # 模型超时、服务刚重启这类：自动再识一次
            write_job(jid, ocr_first_error=str(e)[:500])
            return
        write_job(jid, status="error", ocr_failed=True, ocr_error=str(e)[:500], finished=time.time())


def other_parts_todo(job):
    """合唱谱：上传的人选了一个声部以后，其余还没认、没进谱子库的声部（选了"谱子只有一行旋律"的不算）"""
    found, part = job.get("found_parts") or [], job.get("part") or ""
    if len(found) < 2 or part not in found or not job.get("score_hash") or not job.get("visual"):
        return []
    return [p for p in found if p != part and p not in (job.get("parts_done") or [])]


def submit_other_parts(jid):
    parts_pool.submit(run_other_parts, jid)


def run_other_parts(jid):
    """合唱谱的其余声部（11-03 你要的）：上传的人只选了自己唱的声部，谱子库里就只有这一个声部，唱别的声部的人来了找不到自己的。
    选的声部认完、开始分析以后，在后台把其余声部一个个认出来，各存一首进谱子库（"感谢诗（第一声部）"）。
    让上传的人先：有人在等识谱时不做；同一张图以前认过的声部直接用缓存。认不出的声部记下原因，不再重试"""
    try:
        sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
        import score_ocr  # noqa: E402
        to_score = lambda t, k, b, tp, v: score_ocr.visual_to_score(t, k, b, tp, v)[0]
        for p in other_parts_todo(read_job(jid)):
            while True:
                with lock:
                    busy = bool(ocr_waiting)
                if not busy:
                    break
                time.sleep(15)
            job = read_job(jid)
            err = ""
            try:
                got = library.cache_get(DATA, job.get("score_hash"), p)
                if not (got and got.get("visual")):
                    res = score_ocr.recognize(os.path.join(JOBS, jid, job.get("score_src") or "score_image.png"), OCR_BASE_URL, OCR_MODEL, ocr_key(),
                                              part=p, second=(OCR_SECOND_BASE_URL, OCR_SECOND_MODEL, ocr_key()) if OCR_SECOND_MODEL else None,
                                              max_tokens=OCR_MAX_TOKENS, think_max_tokens=OCR_THINK_MAX_TOKENS, timeout=300,
                                              workers=OCR_WORKERS, ask_part=False)
                    h = res["header"]
                    got = dict(visual=res["visual"], title=h["title"], key=h["key"], beats_per_bar=h["beats_per_bar"], tempo=h["tempo"])
                    library.cache_put(DATA, job.get("score_hash"), p, got)
                library.add_version(DATA, got["title"], p, got["key"], got["beats_per_bar"], got["tempo"], got["visual"], jid, to_score,
                                    person=person_key(job.get("owner")), image=job.get("score_hash"))
            except Exception as e:                           # noqa: BLE001  这个声部认不出：记下，接着认别的
                err = f"{p}: {e}"[:300]
            job = read_job(jid)
            write_job(jid, parts_done=(job.get("parts_done") or []) + [p],
                      **({"parts_errors": (job.get("parts_errors") or []) + [err]} if err else {}))
    except (HTTPException, OSError, ValueError):             # 这次结果删掉了
        pass


def start_analysis(jid, job):
    """识谱结果直接拿来分析（不再请人核对：那种文字写法一般人看不懂）"""
    sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
    import score_ocr  # noqa: E402
    visual = job.get("visual") or ""
    score_text, problems, _ = score_ocr.visual_to_score(job.get("title") or "", job.get("key") or "C",
                                                        float(job.get("beats_per_bar") or 4), int(job.get("tempo") or 0), visual)
    if not bar_lines(visual) or any(p.startswith(("格式错误", "没有任何小节")) for p in problems):
        write_job(jid, status="error", ocr_failed=True, ocr_error="没有认出音符", finished=time.time())
        return
    with open(os.path.join(JOBS, jid, "score.txt"), "w", encoding="utf-8") as fh:
        fh.write(score_text)
    write_job(jid, score_title=job.get("title") or "未命名", confirmed=time.time())
    enqueue(jid)


KIND_NAME = {"solfege": "唱谱", "lyrics": "唱词"}


def kind_of(job):
    return "lyrics" if job.get("kind") == "lyrics" else "solfege"      # 以前没标的当唱谱


def song_name(job):
    """按钮、提示里用的歌名（不带"来自谱子截图""第几小节"这些附注）"""
    if job.get("custom_score"):
        t = job.get("title") or job.get("score_title") or T("这首歌")
        return re.sub(r"（第[\d–-]+小节）$", "", t)
    return dict(score_list()).get(job.get("score"), T("这首歌"))


GROUPS = os.path.join(DATA, "groups")
group_lock = threading.Lock()


def group_members(jid, job):
    """同一首歌的练习记录（结果页上"再交一段"交进来的、首页上传同一首自动归进来的）：[(编号, job), ...]，按上传时间；不在组里就只有自己"""
    gid = job.get("group")
    ids = []
    if gid and re.fullmatch(r"[0-9a-f]{32}", gid):
        try:
            with open(os.path.join(GROUPS, gid + ".json"), encoding="utf-8") as fh:
                ids = json.load(fh).get("jobs", [])
        except (OSError, ValueError):
            ids = []
    out = []
    for x in ids:
        if x == jid:
            out.append((x, job))
        elif re.fullmatch(r"[0-9a-f]{32}", x) and os.path.exists(os.path.join(JOBS, x, "job.json")):
            try:
                out.append((x, read_job(x)))
            except (HTTPException, OSError, ValueError):
                pass
    if jid not in [x for x, _ in out]:
        out.append((jid, job))
    out.sort(key=lambda t: t[1].get("created", 0))
    return out


def group_add(ref, nid):
    """把 nid 加进 ref 所在的组（ref 还不在组里就新建一组，组的编号用 ref 的编号）"""
    gid = read_job(ref).get("group") or ref
    os.makedirs(GROUPS, exist_ok=True)
    p = os.path.join(GROUPS, gid + ".json")
    with group_lock:
        try:
            with open(p, encoding="utf-8") as fh:
                g = json.load(fh)
        except (OSError, ValueError):
            g = {"jobs": [], "created": time.time()}
        for x in (ref, nid):
            if x not in g["jobs"]:
                g["jobs"].append(x)
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(g, fh, ensure_ascii=False)
        os.replace(p + ".tmp", p)
    write_job(ref, group=gid)
    write_job(nid, group=gid)
    return gid


def group_remove(jid):
    """从练习组里拿出来（剩下不到两次就不算组了）"""
    gid = read_job(jid).get("group")
    if gid:
        p = os.path.join(GROUPS, gid + ".json")
        with group_lock:
            try:
                with open(p, encoding="utf-8") as fh:
                    g = json.load(fh)
            except (OSError, ValueError):
                g = None
            if g:
                g["jobs"] = [x for x in g.get("jobs", []) if x != jid]
                if len(g["jobs"]) >= 2:
                    with open(p + ".tmp", "w", encoding="utf-8") as fh:
                        json.dump(g, fh, ensure_ascii=False)
                    os.replace(p + ".tmp", p)
                else:
                    os.remove(p)
                    for x in g["jobs"]:
                        write_job(x, group=None)
    write_job(jid, group=None)


def not_self_text(job):
    """不是本人的录音（11-09 你定的：测试用的、别人的录音，谁上传归谁，备注写明不是本人）：显示的字，不是的返回 \"\" """
    ns = job.get("not_self")
    if not ns:
        return ""
    return T("不是本人") + (f"（{html.escape(str(ns))}）" if isinstance(ns, str) and ns.strip() else "")


DEVICES = os.path.join(DATA, "devices")
dev_lock = threading.Lock()


def ua_info(ua):
    """浏览器自报的 User-Agent → (系统, 浏览器, 安卓型号)"""
    ua = ua or ""
    m = re.search(r"iPhone OS (\d+)_(\d+)", ua) or re.search(r"CPU OS (\d+)_(\d+)", ua)
    # iOS 26 起 Safari 把 UA 里的系统版本固定写成 18.x（防指纹），真版本在 "Version/26.6"（Safari 版本 = iOS 版本）；
    # 微信等 App 里的浏览器不冻结，照写真版本（10-20：管理员的 iPhone 是 26.6，页面显示成 18.7）
    v = re.search(r"Version/(\d+)\.(\d+)", ua)
    if m and v and int(m.group(1)) == 18 and int(v.group(1)) >= 26:
        m = v
    osn = (f"iOS {m.group(1)}.{m.group(2)}" if m else
           (lambda a: f"Android {a.group(1)}" if a else "")(re.search(r"Android (\d+)", ua)) or
           ("Windows" if "Windows" in ua else "macOS" if "Mac OS X" in ua else "Linux" if "Linux" in ua else ""))
    br = ("微信" if re.search(r"MicroMessenger|MMWEBSDK", ua) else "小米浏览器" if "MiuiBrowser" in ua else
          "华为浏览器" if "HuaweiBrowser" in ua else "Edge" if re.search(r"Edg[A]?/", ua) else "Firefox" if "Firefox" in ua else
          "Chrome" if "Chrome/" in ua else "Safari" if "Safari/" in ua else "其他")
    a = re.search(r"Android [\d.]+; (?:[a-z]{2}-[a-zA-Z]{2}; )?([^;)]+?)(?: Build/|\))", ua)
    model = a.group(1).strip() if a and a.group(1).strip() not in ("K", "wv") else ("iPhone" if "iPhone" in ua else "iPad" if "iPad" in ua else "")
    return osn, br, model


def device_of(raw, ua=""):
    """浏览器交上来的设备特征（static/fp.js，JSON 字符串）→ 设备信息；读不出来时只有 User-Agent 里的系统和浏览器。
    设备编号只用"换浏览器也不变"的几样：屏幕（不分横竖）、色深、时区、CPU 核数、触屏点数、显卡、字体。
    strong：认得准不准。iPhone / iPad 同型号几乎一模一样，不准；读不到显卡的也不准。只有 strong 的才拿来把几个浏览器连起来"""
    try:
        info = json.loads(raw) if raw else None
    except ValueError:
        info = None
    ua = str((info or {}).get("ua") or ua or "")[:400]
    osn, br, model = ua_info(ua)
    if not isinstance(info, dict):
        return dict(key="", strong=False, os=osn, browser=br, model=model, gpu="", screen="", ua=ua)
    num = lambda k: info.get(k) if isinstance(info.get(k), (int, float)) else 0
    gpu = str((info.get("gl") or {}).get("renderer") or "")[:120] if isinstance(info.get("gl"), dict) else ""
    fonts = sorted(str(f)[:40] for f in (info.get("fonts") or [])[:80]) if isinstance(info.get("fonts"), list) else []
    sw, sh = sorted([int(num("sw")), int(num("sh"))])
    ios = osn.startswith("iOS") or bool(re.search(r"iPhone|iPad|iPod", ua)) or ("Mac" in str(info.get("plat")) and num("touch") > 1)
    stable = [sw, sh, num("cd"), str(info.get("tz") or "")[:40], num("hc"), num("touch"), gpu, ",".join(fonts)]
    key = hashlib.sha1(json.dumps(stable, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    # 10-20 起多存几样（只存、不进设备编号，设备编号还是原来那几样）：画布指纹、字体列表的指纹、像素密度、语言、内存档位……
    # 以后能逐次比"这几次上传是不是同一台设备"（同型号 iPhone 的设备编号一样，画布指纹也许不一样）；安卓微信的 MMWEBID（每装一次微信一个号）
    mm = re.search(r"MMWEBID/(\d+)", ua)
    extra = dict(canvas=str(info.get("canvas") or "")[:16], fonts_hash=hashlib.sha1(",".join(fonts).encode("utf-8")).hexdigest()[:10] if fonts else "",
                 fonts_n=len(fonts), dpr=num("dpr"), cd=num("cd"), lang=str(info.get("lang") or "")[:20], langs=str(info.get("langs") or "")[:60],
                 tz=str(info.get("tz") or "")[:40], tzo=num("tzo"), hc=num("hc"), mem=num("mem"), plat=str(info.get("plat") or "")[:30],
                 touch=num("touch"), gl_vendor=str((info.get("gl") or {}).get("vendor") or "")[:60] if isinstance(info.get("gl"), dict) else "",
                 mmwebid=mm.group(1) if mm else "")
    key_v1 = key
    if osn.startswith("Android") and gpu and sw and extra["dpr"]:      # 安卓：屏幕按物理像素（见 phys_key）
        key = phys_key(phys_base(extra, gpu), round(sw * extra["dpr"]), round(sh * extra["dpr"]))
    return dict(key=key, key_v1=key_v1, strong=bool(gpu) and not ios, os=osn, browser=br, model=model, gpu=gpu,
                screen=f"{sh}×{sw}" if sw else "", ua=ua, **extra)


# 安卓手机的设备编号（10-26）：屏幕按物理像素（逻辑像素 × 缩放比例）算，其他几样和以前一样。
# 以前用网页读到的屏幕宽高，那是逻辑像素 = 物理像素 ÷ 缩放比例；手机上调"显示大小 / 字体大小"，缩放比例一变它就变：
# 学员甲同一部小米手机先后读到 925×417、889×400、915×412（物理像素都是 1080×2400），成了三台设备，
# 微信又清了 cookie（换了浏览器编号），就认不回来了。电脑、iPhone 不改：电脑上浏览器缩放（Ctrl +/-）只改缩放比例、不改逻辑像素，乘起来反而会变。
# 逻辑像素是取过整的，乘回去会差几个像素（412 × 2.625 = 1081.5；两次读数之间最多差约 2 倍缩放比例），所以不直接拿来算编号：
# 其他几样一样、物理像素差 PHYS_TOL 以内的，用以前那个编号（devices/_phys.json 里记着）。不同分辨率至少差几十个像素
PHYS_INDEX = os.path.join(DEVICES, "_phys.json")
PHYS_TOL = 8


def phys_base(d, gpu):
    """除了屏幕以外算设备编号的几样（字体用指纹，job.json 里存着，以前的上传也能补进 _phys.json）"""
    return [d.get("cd"), d.get("tz"), d.get("hc"), d.get("touch"), gpu, d.get("fonts_hash")]


def phys_key(base, pw, ph):
    """其他几样（base）+ 物理像素（pw × ph，短边在前）→ 设备编号：和以前见过的差 PHYS_TOL 以内就用以前的编号"""
    bh = hashlib.sha1(json.dumps(base, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    with dev_lock:
        idx = _phys_index()
        for w, h, k in idx.get(bh, []):
            if abs(w - pw) <= PHYS_TOL and abs(h - ph) <= PHYS_TOL:
                return k
        k = hashlib.sha1(json.dumps([bh, pw, ph]).encode("utf-8")).hexdigest()[:16]
        idx.setdefault(bh, []).append([pw, ph, k])
        with open(PHYS_INDEX + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(idx, fh)
        os.replace(PHYS_INDEX + ".tmp", PHYS_INDEX)
        return k


def _phys_index():
    """{其他几样的指纹: [[物理宽, 物理高, 设备编号], ...]}。第一次用时从以前上传记下的设备特征补上（10-20 起有缩放比例），
    以前的安卓手机再来还用原来的编号（不管显示大小调没调）"""
    try:
        with open(PHYS_INDEX, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        pass
    idx = {}
    for j in sorted(os.listdir(JOBS)) if os.path.isdir(JOBS) else []:
        try:
            with open(os.path.join(JOBS, j, "job.json"), encoding="utf-8") as fh:
                d = (json.load(fh) or {}).get("device") or {}
            sh, sw = (int(x) for x in str(d.get("screen") or "").split("×"))
        except (OSError, ValueError, AttributeError):
            continue
        if not (str(d.get("os", "")).startswith("Android") and d.get("gpu") and d.get("dpr") and d.get("key")):
            continue
        bh = hashlib.sha1(json.dumps(phys_base(d, d["gpu"]), ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
        pw, ph = round(sw * d["dpr"]), round(sh * d["dpr"])
        if not any(abs(w - pw) <= PHYS_TOL and abs(h - ph) <= PHYS_TOL for w, h, _ in idx.get(bh, [])):
            idx.setdefault(bh, []).append([pw, ph, d["key"]])
    os.makedirs(DEVICES, exist_ok=True)                      # 补完就存下来，以后不用每次都翻一遍以前的上传
    with open(PHYS_INDEX + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(idx, fh)
    os.replace(PHYS_INDEX + ".tmp", PHYS_INDEX)
    return idx


# 每次上传在 job.json 的 device 里存哪些设备特征（10-20 起多存画布指纹等，见 device_of）
DEVICE_KEEP = ("key", "strong", "os", "browser", "model", "gpu", "screen", "canvas", "fonts_hash", "fonts_n", "dpr", "cd",
               "lang", "langs", "tz", "tzo", "hc", "mem", "plat", "touch", "gl_vendor", "mmwebid", "ua")


VIAKEY_COOKIE = "viakey"


def note_device(sid, dev, request=None):
    """记下"这个浏览器在这台设备上"：DATA/devices/<设备编号>.json 里列出用过这台设备的浏览器编号。
    用钥匙链接（/me?key=）接上的浏览器不记：管理员或家人在自己电脑上打开别人的钥匙链接看一眼，
    会让这台电脑上的几个浏览器都被当成那个人（10-19 出过：管理员在电脑上看一位同学的历史，两人就连成了一个人）"""
    if request is not None and request.cookies.get(VIAKEY_COOKIE):
        return
    if not dev or not dev.get("key") or not history.SID.match(sid or ""):
        return
    nd = history.load(DATA, sid).get("no_device", [])
    if dev["key"] in nd or dev.get("key_v1") in nd:                  # 管理员标过"这台设备不是这个人的"（安卓 10-26 换了编号算法，旧编号也认）
        return
    os.makedirs(DEVICES, exist_ok=True)
    p = os.path.join(DEVICES, dev["key"] + ".json")
    with dev_lock:
        try:
            with open(p, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            d = {"key": dev["key"], "first": time.time(), "sids": []}
        if sid not in d["sids"]:
            d["sids"].append(sid)
        d.update(strong=dev["strong"], last=time.time(), info={k: dev.get(k) for k in ("os", "model", "browser", "gpu", "screen")})
        # 10-20 起：每个浏览器在这台设备上最近一次的画布指纹、字体指纹、微信编号、完整的浏览器标识；这台设备上出现过的每个画布指纹
        now = time.time()
        d.setdefault("seen", {})[sid] = {k: dev.get(k) for k in ("canvas", "fonts_hash", "mmwebid", "dpr", "mem", "lang", "ua")} | {"last": now}
        if dev.get("canvas"):
            cv = d.setdefault("canvases", {}).setdefault(dev["canvas"], {"first": now, "sids": []})
            cv["last"] = now
            if sid not in cv["sids"]:
                cv["sids"].append(sid)
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False)
        os.replace(p + ".tmp", p)
    history.add_device(DATA, sid, dev["key"])


ASR_PY = os.environ.get("ASR_PY", "/data/asr/venv/bin/python")            # 语音识别环境（node3 上单独的，见 语音识别/说明.md）
ASR_SCRIPT = os.environ.get("ASR_SCRIPT", "/data/asr/detect_kind.py")


def score_lyrics(path):
    """谱子上的歌词连成一串（听录音判断唱谱 / 唱词时，和认出来的字比同音字）"""
    try:
        bars = jianpu.parse(path)
    except Exception:                                        # noqa: BLE001
        return ""
    return "".join("".join(str(x) for x in line) for b in bars for line in (b.get("lyrics") or []))


def kind_detect_job(jid, audio, score, log):
    """唱的是谱还是词。页面上可以选、也可以不选：选了就用人选的；不管选没选，电脑都用语音识别听一遍
    （有伴奏时 audio 是分离出的人声；谱上有歌词时顺便比同音字）。两样都存进 job.json——
    kind_user（人选的，可能为空）、kind_asr（电脑听的）——以后拿来对照、改进判断。
    人没选、电脑也没听出来（程序出错），按唱谱算：点错的后果本来就小"""
    job = read_job(jid)
    user = job.get("kind_user") or ""
    asr, why = "", "没听"
    if os.path.exists(ASR_PY) and os.path.exists(ASR_SCRIPT):
        try:
            out = subprocess.run([ASR_PY, ASR_SCRIPT, audio, "--lyrics", (score_lyrics(score) if score else "")[:3000]],
                                 capture_output=True, text=True, timeout=180,
                                 env=dict(os.environ, OMP_NUM_THREADS="2", PYTHONIOENCODING="utf-8"))
            r = json.loads(out.stdout.strip().splitlines()[-1])
            asr, why = ("lyrics" if r.get("kind") == "lyrics" else "solfege"), r.get("why", "")
            write_job(jid, kind_asr_text=r.get("text", "")[:200])
        except Exception as e:                               # noqa: BLE001
            why = f"没听出来：{str(e)[:200]}"
    kind = user or asr or "solfege"
    write_job(jid, kind=kind, kind_asr=asr, kind_asr_why=why)
    log.write(f"\n唱谱还是唱词：电脑听的是{KIND_NAME.get(asr, '（没听出来）')}（{why}）"
              + (f"，人选的是{KIND_NAME[user]}" if user else "，人没选") + f"，用{KIND_NAME[kind]}\n")


VOICE_PY = os.environ.get("VOICE_PY", "/data/voice/venv/bin/python")      # 声纹环境（node3 上单独的，见 声纹/voice_embed.py）
VOICE_SCRIPT = os.path.join(ROOT, "声纹", "voice_embed.py")
# 声纹模型（10-23 起 ERes2NetV2，192 个数；以前是 ResNet34，256 个数）。只拿同一个模型算的声纹比：voice.json 里记着模型，对不上的当没有
VOICE_MODEL = os.environ.get("VOICE_MODEL", "/data/voice/models/3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx")
# 门槛：10-15 用 28 段录音、6 个人定的是 0.50 / 0.60；10-20 用公开数据正式检验（声纹/voice_eval.py：M4Singer 20 位、OpenSinger 76 位歌手、
# AISHELL-3 218 人），0.50 时唱歌数据里不同的人有 24–26% 被当成同一个人、同性别 46–51%——太低。改成 0.75 / 0.80，
# 比法从"最像的三对取平均"改成"所有对取平均"（交得越多越稳）。见开发过程记录 7.89、7.91。
# 10-23 换 ERes2NetV2：在四个唱歌数据集上把"认错"定在和原来一样多，门槛算出来还是 0.75 / 0.80（0.74–0.76、0.80–0.81），不用改（7.113）。
# 带伴奏的原录音不能直接比（模型听到的主要是钢琴），所以有伴奏的一律用分离出的人声算。
# 只用来分开"同型号 iPhone 的不同主人"（设备特征读出来一样）：声音也像（>= VOICE_SAME）才把两个浏览器算成同一个人
VOICE_SAME = 0.75
# 跨设备（一个人有几部手机、或者手机加电脑）：认错的代价大（别人会在"我的历史""和以前比"里看到你的录音），所以更严：
# 两边各至少两段有声纹的录音，所有对平均 ≥ VOICE_CROSS，而且每一段在对方那边都能找到 ≥ VOICE_SAME 的。
# 同一个人在不同手机上唱不同的歌，会被拆开（管理员页"合并"一下就好）——比把两个人合成一个（看到别人的录音）后果轻得多
VOICE_CROSS = 0.80
_voice_cache = {}


def voice_embed_job(jid, audio, log):
    """这段录音的声纹（ERes2NetV2 是 192 个数字）→ 结果文件夹里的 voice.json。没有声纹环境（比如本机试运行）就跳过"""
    if not (os.path.exists(VOICE_PY) and os.path.exists(VOICE_SCRIPT) and os.path.exists(audio)):
        return
    if read_job(jid).get("not_self"):                        # 不是本人的录音（11-09）：不算声纹，别拿来认人
        return
    try:
        out = subprocess.run([VOICE_PY, VOICE_SCRIPT, "--json", audio], capture_output=True, text=True, timeout=240,
                             env=dict(os.environ, OMP_NUM_THREADS="2", PYTHONIOENCODING="utf-8", VOICE_MODEL=VOICE_MODEL))
        data = json.loads(out.stdout.strip().splitlines()[-1])
        data.update(src=os.path.basename(audio), created=time.time())
        p = os.path.join(JOBS, jid, "voice.json")
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(p + ".tmp", p)
        log.write(f"\n声纹：{data.get('segments')} 段，段间一致度 {data.get('consistency')}（用 {data['src']}）\n")
    except Exception as e:                                   # noqa: BLE001  声纹算不成不影响分析
        log.write(f"\n声纹没有算成：{str(e)[:200]}\n")


def voice_of(jid):
    """这次录音的声纹；没有、或者是别的模型算的，返回 None。按文件修改时间缓存（跨设备比较时要读很多个）"""
    p = os.path.join(JOBS, jid, "voice.json")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return None
    hit = _voice_cache.get(jid)
    if hit and hit[0] == mt:
        return hit[1]
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        v = d.get("v") if d.get("model", "cnceleb_resnet34_LM.onnx") == os.path.basename(VOICE_MODEL) else None
        v = v if isinstance(v, list) and v else None
    except (OSError, ValueError):
        v = None
    _voice_cache[jid] = (mt, v)
    return v


def voice_sim(a_jobs, b_jobs):
    """两组录音像不像同一个人唱的：所有两两相似度的平均（10-20 起；原来"最高的三个取平均"，交得越多越容易虚高）；任何一边没有声纹返回 None"""
    import numpy as np
    A = [np.array(v) for v in (voice_of(x) for x in a_jobs) if v]
    B = [np.array(v) for v in (voice_of(x) for x in b_jobs) if v]
    if not A or not B:
        return None
    cs = [float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)) for a in A for b in B]
    return sum(cs) / len(cs)


# 声音明显不像：同一台认得准的设备上也不连，管理员页也标出来。10-23 换 ERes2NetV2 后从 0.40 改成 0.50：新模型不同的人分数整体高一点
# （网站上不同的人中位 0.14 → 0.22），按公开数据"同一个人被判成明显不像"一样少算出来是 0.50；网站上同一个人最低 0.59（原来 0.50）
VOICE_DIFF = 0.50


_links = threading.local()   # 管理员页分人时，每个浏览器编号的"同一台设备上的"只算一次（10-23：测试浏览器一台设备下 500 多个编号，不记住要算几分钟）


def device_linked(sid):
    memo = getattr(_links, "memo", None)
    if memo is not None:
        if sid not in memo:
            memo[sid] = _device_linked(sid)
        return set(memo[sid])
    return _device_linked(sid)


def _device_linked(sid):
    """同一台设备上、算作同一个人的浏览器编号（10-19 改得保守了）：
    认得准的设备（安卓、电脑）：声音不矛盾才连——两边都有录音、声音明显不像（< VOICE_DIFF）就不连
    （同型号手机读出来的设备特征可能一模一样；别人用这台手机、电脑传录音也会这样）；
    认不准的设备（iPhone：网页分不出 12、13、14 这些型号）：声音也像（≥ VOICE_SAME）才连。
    同一个安卓微信里的（wx_same，10-26）按认得准的设备算。管理员拆开过的（history 里的 not_me）不连"""
    out = {sid} if sid else set()
    if not sid or not history.SID.match(sid):
        return out
    rec = history.load(DATA, sid)
    notme = set(rec.get("not_me", []))
    cands = []                                               # (别的浏览器编号, 设备认得准不准)
    for k in rec.get("devices", []):
        if not re.fullmatch(r"[0-9a-f]{16}", str(k)):
            continue
        try:
            with open(os.path.join(DEVICES, k + ".json"), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        cands += [(other, bool(d.get("strong"))) for other in d.get("sids", [])]
    cands += [(other, True) for other in sorted(wx_same(sid))]
    mine = None
    for other, strong in cands:
        if other in out or other in notme or not history.SID.match(other):
            continue
        orec = history.load(DATA, other)
        if sid in orec.get("not_me", []):
            continue
        mine = mine if mine is not None else rec.get("jobs", [])
        sim = voice_sim(mine, orec.get("jobs", []))
        if strong:
            if sim is not None and sim < VOICE_DIFF:
                continue
        elif sim is None or sim < VOICE_SAME:
            continue
        out.add(other)
    return out


_wx_cache = [None, {}]


def wx_map():
    """{浏览器编号: {(手机型号, 微信编号)}}：安卓微信每装一次微信一个编号（浏览器标识里的 MMWEBID，设备文件 seen 里记着，10-20 起）。
    设备文件都没改过就用上次读的"""
    try:
        names = sorted(f for f in os.listdir(DEVICES) if re.fullmatch(r"[0-9a-f]{16}\.json", f))
        stamp = tuple((f, os.path.getmtime(os.path.join(DEVICES, f))) for f in names)
    except OSError:
        return {}
    if _wx_cache[0] == stamp:
        return _wx_cache[1]
    out = {}
    for f in names:
        try:
            with open(os.path.join(DEVICES, f), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        model = (d.get("info") or {}).get("model") or ""
        for other, s in (d.get("seen") or {}).items():
            if model and (s or {}).get("mmwebid"):
                out.setdefault(other, set()).add((model, s["mmwebid"]))
    _wx_cache[:] = [stamp, out]
    return out


def wx_same(sid):
    """同一部安卓手机上同一个微信里的别的浏览器编号（手机型号、微信编号都一样）：设备编号变了、微信清了 cookie 也认得出（10-26）"""
    m = wx_map()
    mine = m.get(sid, set())
    return {o for o, w in m.items() if o != sid and w & mine} if mine else set()


def cross_ok(a_jobs, b_jobs):
    """两部不同设备上的录音，够不够把握算同一个人（见 VOICE_CROSS 的说明）"""
    import numpy as np
    A = [np.array(v) for v in (voice_of(x) for x in a_jobs) if v]
    B = [np.array(v) for v in (voice_of(x) for x in b_jobs) if v]
    if len(A) < 2 or len(B) < 2:
        return False
    M = np.array([[float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)) for b in B] for a in A])
    return float(M.mean()) >= VOICE_CROSS and bool((M.max(axis=1) >= VOICE_SAME).all()) and bool((M.max(axis=0) >= VOICE_SAME).all())


def voice_linked(sid):
    """在别的设备上、听声音认出来是同一个人的浏览器编号（不含同一台设备上的）。管理员拆开过的（history 里的 not_me）不算"""
    if not sid or not history.SID.match(sid):
        return set()
    base = device_linked(sid)
    mine = [j for x in base for j in history.load(DATA, x).get("jobs", []) if voice_of(j)]
    if len(mine) < 2:
        return set()
    notme = set()
    for x in base:
        notme |= set(history.load(DATA, x).get("not_me", []))
    out = set()
    for other in history.all_sids(DATA):
        if other in base or other in notme or other in out:
            continue
        # 自己没有有声纹的录音的编号先跳过（10-23）：它设备上真有录音的那个编号自己会被轮到、连上同一批；
        # 不跳的话几百个没传过东西的编号（大多是测试浏览器）每个都要算一遍设备
        if not any(voice_of(j) for j in history.load(DATA, other).get("jobs", [])):
            continue
        side = device_linked(other)
        theirs = [j for x in side for j in history.load(DATA, x).get("jobs", []) if voice_of(j)]
        if any(sid in history.load(DATA, x).get("not_me", []) for x in side):
            continue
        if cross_ok(mine, theirs):
            out |= side
    return out - base


def merged_sids(sid):
    """管理员点"合并"连上的浏览器编号（history 里的 merged，两边都记）"""
    out, todo = set(), [sid]
    while todo:
        x = todo.pop()
        for m in history.load(DATA, x).get("merged", []):
            if m != sid and m not in out and history.SID.match(m):
                out.add(m)
                todo.append(m)
    return out


def linked_sids(sid):
    """算作同一个人的所有浏览器编号：同一台设备上的（device_linked）+ 别的设备上听声音认出来的（voice_linked）
    + 管理员合并的（merged_sids，连同它们各自设备上的）"""
    out = device_linked(sid) | voice_linked(sid)
    for m in merged_sids(sid):
        out |= device_linked(m)
    return out


def unlink_voice(sid, others):
    """管理员用（页面上没有按钮不给用的人看）：发现声纹认错了，在服务器上调用它把两边拆开——
    两边以后不再连（history 里记 not_me）；已经归进同一组的同一首歌拆回各自的组，各自的"和以前比"重新写"""
    mine_side = device_linked(sid)
    their_side = set()
    for o in others:
        their_side |= device_linked(o)
    their_side -= mine_side
    if their_side:
        unlink_sides(mine_side, their_side)


def unlink_sides(mine_side, their_side):
    """把两组浏览器拆成两个人：以后不再连（not_me）、去掉合并（merged）；混在一个练习组里的拆开，"和以前比"重写"""
    for x in mine_side:
        history.add_not_me(DATA, x, their_side)
        history.remove_merged(DATA, x, their_side)
    for x in their_side:
        history.add_not_me(DATA, x, mine_side)
        history.remove_merged(DATA, x, mine_side)
    redo = []
    for f in (os.listdir(GROUPS) if os.path.isdir(GROUPS) else []):
        if not re.fullmatch(r"[0-9a-f]{32}\.json", f):
            continue
        p = os.path.join(GROUPS, f)
        with group_lock:
            try:
                with open(p, encoding="utf-8") as fh:
                    g = json.load(fh)
            except (OSError, ValueError):
                continue
            owners = {}
            for j in g.get("jobs", []):
                try:
                    owners[j] = read_job(j).get("owner")
                except (HTTPException, OSError, ValueError):
                    pass
            ours = [j for j, o in owners.items() if o in mine_side]
            if not ours or not any(o in their_side for o in owners.values()):
                continue
            g["jobs"] = [j for j in g["jobs"] if j not in ours]
            with open(p + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(g, fh, ensure_ascii=False)
            os.replace(p + ".tmp", p)
            if len(ours) >= 2:                               # 我这边交过两次以上：另成一组
                ours.sort(key=lambda j: read_job(j).get("created", 0))
                with open(os.path.join(GROUPS, ours[0] + ".json"), "w", encoding="utf-8") as fh:
                    json.dump({"jobs": ours, "created": time.time()}, fh, ensure_ascii=False)
        for j in ours:
            write_job(j, group=ours[0] if len(ours) >= 2 else None)
        redo += ours + [j for j in g["jobs"]]
    for j in set(redo):                                      # 两边的"和以前比"都提到过对方，作废后重写
        pp = os.path.join(JOBS, j, "progress.json")
        if os.path.exists(pp):
            os.remove(pp)

    def rewrite(jobs):
        import io
        for j in jobs:
            try:
                progress_review(j, score_path(j, read_job(j)), io.StringIO())
            except Exception:                                # noqa: BLE001
                pass
    if redo and ocr_enabled():
        threading.Thread(target=rewrite, args=(sorted(set(redo)),), daemon=True).start()


def person_jobs(sid):
    """这个人（连在一起的几个浏览器，包括别的设备上听声音认出来的）上传过的所有结果编号"""
    seen, out = set(), []
    for x in sorted(linked_sids(sid)):
        for j in history.load(DATA, x).get("jobs", []):
            if j not in seen:
                seen.add(j)
                out.append(j)
    return out


@app.post("/fp")
async def save_fp(request: Request):
    """static/fp.js 每个浏览器每天交一次设备特征"""
    body = await request.body()
    if len(body) > 16000:
        return JSONResponse({"ok": False}, status_code=413)
    dev = device_of(body.decode("utf-8", "ignore"), request.headers.get("user-agent", ""))
    note_device(getattr(request.state, "sid", ""), dev, request)
    return {"ok": True}


def song_key(job):
    """同一首歌的标识，和谱库编号同一种算法（曲名去掉标点、括号 + 声部）：
    谱库里的歌就是它的编号；上传谱子识谱来的按识出来的曲名算；程序自带的谱子（如 kuaizui.score.txt）按它的曲名算"""
    sc = job.get("score") or ""
    if job.get("lib_score"):                                 # 谱子库的谱子存在这次结果里的（10-26）：还是那首歌
        return job["lib_score"]
    if job.get("lib_used"):                                  # 识谱后直接用了谱子库核对过的那一首（10-26）
        return "lib:" + job["lib_used"]
    if not job.get("custom_score") and sc.startswith("lib:"):
        return sc
    t = (job.get("title") or "") if job.get("custom_score") else dict(score_list()).get(sc, "")
    return "lib:" + library.song_id(t, job.get("part") or "") if library.norm_title(t) else None


def auto_join(jid, log=None):
    """首页上传的：同一个人（这个浏览器，以及同一台设备上的别的浏览器）以前交过同一首歌，就加进那首歌的练习记录（分析完还会核对是不是真的同一首）"""
    job = read_job(jid)
    if job.get("join_to") or job.get("group") or not job.get("owner"):
        return
    key = song_key(job)
    if not key:
        return
    cands = []
    for x in person_jobs(job["owner"]):
        if x == jid or not re.fullmatch(r"[0-9a-f]{32}", x) or not os.path.exists(os.path.join(JOBS, x, "job.json")):
            continue
        try:
            xj = read_job(x)
        except (HTTPException, OSError, ValueError):
            continue
        if xj.get("status") == "done" and song_key(xj) == key and not xj.get("not_self"):   # 不是本人的不接（11-09）
            cands.append((x, xj))
    if cands:                                                # 最近交的那首。不听声音判断：大家各用自己的手机，没有一部手机几个人用的情况
        x = max(cands, key=lambda t: t[1].get("created", 0))[0]
        write_job(jid, join_to=x, join_auto=True)


def match_stats(d):
    """(唱准的比例, 没测到的比例)；没有测到任何音返回 (None, None)。结果文件夹没变就用算过的（derived）"""
    return derived("match", d, lambda: _match_stats(d))


def _match_stats(d):
    bars = history.bar_stats(d)
    n = sum(b["n"] for b in bars.values())
    ok = sum(b["fit"] for b in bars.values())                # 对不对得上一直按 0.7 以内算（门槛按它定的），不跟着谱子颜色改
    miss = sum(b["miss"] for b in bars.values())
    if not n:
        return None, None
    return ok / n, miss / (n + miss)


NO_VOICE_MIN = 10            # 测到的音少于这么多、而且不到谱上的两成：录音里几乎听不到歌声（10-27）
NO_VOICE_FRAC = 0.2


def voice_stats(d):
    """(测到的音数, 谱上的音数)"""
    bars = history.bar_stats(d)
    n = sum(b["n"] for b in bars.values())
    return n, n + sum(b["miss"] for b in bars.values())


MISMATCH_PCT = 0.50          # 唱准率低于它：录音和谱子对不上
MISMATCH_PCT_HINTED = 0.65   # 另有对不上的迹象时，门槛放宽到它
UNCOVERED_FRAC, UNCOVERED_SEC = 0.35, 30.0   # 唱的地方有这么多不在分析到的音附近：多半选错了谱子（10-28，uncovered_singing）


def uncovered_singing(d):
    """录音里唱的（把握 ≥ 0.5 的音高）有多少不在分析到的音附近（第一个音前 2 秒 ～ 最后一个音后 3 秒之外）→ [秒, 占唱的时间的比例]；
    算不了是 None。10-28：学员甲照反复版唱了 212 秒，选的是原谱，分析只对上第 9–14 小节，结果页还是"100% 唱准"、没有任何提示——
    带伴奏的不算"对不对得上"（score_fit），唱准率又高。当时 82 个结果里只有选错谱子的两段超过 35%（88%、71%），别的都在 6% 以下"""
    import csv
    import numpy as np
    try:
        with open(os.path.join(d, "notes.csv"), encoding="utf-8-sig") as fh:
            ts = [float(r["开始时间(秒)"]) for r in csv.DictReader(fh) if r.get("开始时间(秒)")]
        with open(os.path.join(d, "pitch.csv"), encoding="utf-8-sig") as fh:
            rd = csv.reader(fh)
            next(rd)
            t = np.array([float(r[0]) for r in rd if len(r) > 3 and r[3] and float(r[3]) >= 0.5])
    except (OSError, ValueError, KeyError, StopIteration):
        return None
    if not ts or len(t) < 100:
        return None
    dt = np.diff(t)
    step = float(np.median(dt[dt < 0.05])) if (dt < 0.05).any() else 0.0058
    out = (t < min(ts) - 2) | (t > max(ts) + 3)
    return [round(float(out.sum() * step), 1), round(float(out.mean()), 3)]


def same_recording_results(jid, job):
    """同一个录音文件（audio_md5 一样）的别的分析结果里，录音基本都对上了谱子的（没对上的不到 10%）：[(编号, 曲名, 上传时间), ...]"""
    md5, out = job.get("audio_md5"), []
    if not md5:
        return out
    for x in sorted(os.listdir(JOBS)):
        if x == jid:
            continue
        try:
            with open(os.path.join(JOBS, x, "job.json"), encoding="utf-8") as fh:
                j = json.load(fh)
        except (OSError, ValueError):
            continue
        if j.get("audio_md5") != md5 or j.get("status") != "done" or j.get("trial_of"):   # 试算的副本不算
            continue
        u = j["uncovered"] if "uncovered" in j else uncovered_singing(os.path.join(JOBS, x))
        if u and u[1] < 0.1:
            out.append((x, song_name(j), j.get("created") or 0))
    return sorted(out, key=lambda e: e[2])


MISMATCH_MISS = 0.12         # 迹象一：没测到的音超过这个比例
MISMATCH_DROP = 0.30         # 迹象二：比这首歌以前那一次的唱准率低了这么多


FIT_GAP = 0.20               # 谱子的正确顺序比打乱的好不到这么多：录音和谱子对不上（10-26 试验：真唱 0.28–0.85，配错 −0.05–0.10）
FIT_GAP_UNSURE = 0.30        # 和 FIT_GAP 之间拿不准：唱准率也低（score_mismatch）才算对不上


def fit_job(jid, d, score, log):
    """录音和谱子对不对得上（score_fit.py：和打乱小节顺序的同一份谱子比，约 5 秒）→ job.json 的 fit。
    带伴奏的不算（前奏、间奏让"从头唱到尾"的假设不成立），照旧只看唱准率"""
    job = read_job(jid)
    if job.get("has_accomp") or not os.path.exists(os.path.join(d, "_pitch_cache.npz")):
        write_job(jid, fit=None)
        return
    cmd = [sys.executable, FIT, d, score] + (["--start", str(job["start"])] if job.get("start") else [])
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                             env=dict(os.environ, PYTHONIOENCODING="utf-8", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2",
                                      MKL_NUM_THREADS="2", NUMBA_NUM_THREADS="2"))
        r = json.loads(out.stdout.strip().splitlines()[-1])
    except Exception as e:                                   # noqa: BLE001  算不成就照旧只看唱准率
        write_job(jid, fit=None)
        log.write(f"\n录音和谱子对不对得上：没算成（{str(e)[:120]}）\n")
        return
    write_job(jid, fit=r)
    log.write("\n录音和谱子对不对得上：" + (f"谱子的正确顺序比打乱的好 {r['gap'] * 100:.0f}%（同一首歌一般 30% 以上）\n"
                                         if r.get("gap") is not None else f"没法判断（{r.get('why')}）\n"))


def recording_mismatch(fit, pct, miss, prev_pct=None):
    """录音和谱子对不上（唱了别的歌、选错了谱子）。主要看 fit（score_fit.py）：正确顺序比打乱的好不到 20% 就是对不上，
    20%–30% 拿不准时再看唱准率；没有 fit（带伴奏、10-26 以前的结果、没算成）时只看唱准率（score_mismatch）"""
    gap = (fit or {}).get("gap")
    if gap is None:
        return score_mismatch(pct, miss, prev_pct)
    return gap < FIT_GAP or (gap < FIT_GAP_UNSURE and score_mismatch(pct, miss, prev_pct))


def score_mismatch(pct, miss, prev_pct=None):
    """只看唱准率判断录音和谱子对不上（recording_mismatch 没有 fit、或拿不准时用）：唱准率低于门槛。门槛平时 50%；另有迹象时放宽到 65%——
    没测到的音多，或者比这首歌以前那一次（prev_pct）低了 30 个百分点以上。
    同一首歌唱准一般九成以上（10-26 时 70 段里最低 63%），配错谱的都在 60% 以下。
    门槛 50% 是 10-26 加的：《到主前》的录音配了《我心快乐》的谱，唱准 37%，没测到的却只有 2%——对齐把短的谱子拉长铺满整段录音，
    每个音都分到了声音（速度算成 29 拍/分）；以前只认"不到 65% 且没测到多"，就没提示。
    唱得很不准、有伴奏也可能这样，所以只用来提示，结果照样给"""
    if pct is None:
        return False
    hinted = miss > MISMATCH_MISS or (prev_pct is not None and prev_pct - pct >= MISMATCH_DROP)
    return pct < (MISMATCH_PCT_HINTED if hinted else MISMATCH_PCT)


def same_song(jid, pid):
    """结果页上再交的一段（或首页自动归进来的）是不是同一首歌（和结果页的提示同一条规则，recording_mismatch）"""
    pct, miss = match_stats(os.path.join(JOBS, jid))
    if pct is None:
        return False
    return not recording_mismatch(read_job(jid).get("fit"), pct, miss, match_stats(os.path.join(JOBS, pid))[0])


def score_doubt(d, job):
    """谱子可能选错（10-28 你定的：这时唱准、唱稳、节奏先不给分）——结果页上方出提示的几种情况，条件和提示一样：(哪一种, 提示要用的数)，没有是 ("", {})。
    "voice" 几乎听不到歌声；"mismatch" 从"再交一段"来、和那首歌对不上；"uncovered" 唱的一大段不在这份谱子里；"melody" 旋律走向对不上；"rate" 唱准的太少。
    记在 job.json 的 score_doubt（分析完、打开结果页时），summary、history 看它"""
    got, total = voice_stats(d)
    if total and got < NO_VOICE_MIN and got < NO_VOICE_FRAC * total:
        return "voice", dict(got=got, total=total)
    if job.get("mismatch"):
        return "mismatch", {}
    pct, miss = match_stats(d)
    fit = job.get("fit") or {}
    unc = job["uncovered"] if "uncovered" in job else uncovered_singing(d)
    if unc and unc[1] > UNCOVERED_FRAC and unc[0] > UNCOVERED_SEC:
        return "uncovered", dict(unc=unc)
    if fit.get("gap") is not None and recording_mismatch(fit, pct, miss):
        return "melody", {}
    if fit.get("gap") is None and score_mismatch(pct, miss):
        return "rate", dict(pct=pct, miss=miss)
    return "", {}


def join_group(jid, log):
    """这段是从结果页"再交一段"来的（join_to）：是同一首歌就加进那首歌的练习记录；对不上就只提示"""
    job = read_job(jid)
    ref = job.get("join_to")
    if not ref or not os.path.exists(os.path.join(JOBS, ref, "job.json")):
        if ref:
            write_job(jid, join_to=None)
        return
    if not same_song(jid, ref):
        if job.get("join_auto"):                             # 首页上传、自动找的：对不上就当新的一首，不提示
            write_job(jid, join_to=None, join_auto=None)
        else:
            write_job(jid, join_to=None, mismatch=ref)
        log.write(f"\n这段和 {ref[:8]} 的谱子对不上，可能是别的歌：不加进练习记录\n")
        return
    gid = group_add(ref, jid)
    write_job(jid, join_to=None, join_auto=None, mismatch=None)
    log.write(f"\n加进练习记录 {gid[:8]}\n")


def attempt_rows(members, force=None):
    """练习记录里每一次：第几次（唱谱、唱词一起数）、时间、谱/词、几项数字。force：正在分析、但结果已经出来的那一次"""
    import summary
    rows = []
    for i, (x, j) in enumerate(members, 1):
        row = dict(jid=x, n=i, kind=KIND_NAME[kind_of(j)], created=j.get("created", 0),
                   when=time.strftime("%m-%d %H:%M", time.localtime(j.get("created", 0))), status=j.get("status"))
        if j.get("status") == "done" or x == force:
            try:
                row.update(summary.facts(os.path.join(JOBS, x), score_path(x, j)))
                row["status"] = "done"
            except Exception:                                # noqa: BLE001
                pass
        rows.append(row)
    return rows


def rows_text(rows, cur):
    lines = []
    for r in rows:
        if r.get("pct") is None:
            continue
        score = (f"唱准 {r['zhun']} 分、唱稳 {r['wen']} 分" if r.get("zhun") is not None    # 10-28 起看音准扣分
                 else f"唱准 {r['pct']}%（{r.get('notes')} 个音里 {r.get('ok')} 个）")
        lines.append(f"第{r['n']}次（{r['when']}，{r['kind']}）：{score}，"
                     f"速度 {r.get('speed') or '?'} 拍/分，音准：{r.get('tune')}（{r.get('tune_detail')}），节奏：{r.get('rhythm')}，"
                     f"明显唱错的音 {len(r.get('wrong') or [])} 个" + ("　← 这一次" if r["jid"] == cur else ""))
    return chr(10).join(lines)


def progress_review(jid, score, log):
    """第 k 次交的（k ≥ 2）：这一次和前面 k−1 次比，本机大模型写成这一次结果文件夹里的 progress.json（以后再交也不改）。第一次交的没有"""
    job = read_job(jid)
    p = os.path.join(JOBS, jid, "progress.json")
    members = [(x, j) for x, j in group_members(jid, job) if x == jid or j.get("created", 0) < job.get("created", 0)]
    rows = attempt_rows(members, force=jid)
    cur = next((r for r in rows if r["jid"] == jid), None)
    earlier = [r for r in rows if r["jid"] != jid and r.get("pct") is not None]
    if not earlier or not cur or cur.get("pct") is None:
        if os.path.exists(p):
            os.remove(p)
        return
    import summary
    prev = earlier[-1]
    older = [(r["n"], os.path.join(JOBS, r["jid"])) for r in earlier[:-1]]   # 上一次之前的每一次：程序逐个音比（summary.compare_notes）
    summary.write_progress(p, os.path.join(JOBS, jid), os.path.join(JOBS, prev["jid"]), score_path(jid, job) or score,
                           rows_text(rows, jid), f"第{cur['n']}次，{cur['kind']}", f"第{prev['n']}次，{prev['kind']}", older,
                           summary.ready(cur), len(rows), OCR_BASE_URL, OCR_MODEL, ocr_key())
    log.write(f"\n和以前比：和前 {len(rows) - 1} 次比了一份\n")


def first_sung(d):
    """第一次分析找到的、最早唱的那个音的开始时间（秒）；没有就是 None"""
    import csv
    try:
        with open(os.path.join(d, "notes.csv"), encoding="utf-8-sig") as fh:
            ts = [float(r["开始时间(秒)"]) for r in csv.DictReader(fh) if r.get("开始时间(秒)")]
    except (OSError, ValueError, KeyError):
        return None
    return min(ts) if ts else None


DEMO_PASS_GAP = 3.0      # 示范的原声：歌声停这么久以上（间奏）算换了一遍
DEMO_CHUNK_MIN = 8.0     # 一大段歌声至少这么多秒才算一遍（中间零星几个音不算）


def demo_align(jid):
    """示范带原声（11-09 你要的）：把原声和谱子对上，示范页放原声时竖线跟着走。不打分、不写点评、不算练习。
    有伴奏就分离出人声；按清唱对（这类录音伴奏的拍子常测错：457 原唱实际每分钟约 54 拍，测成 72）；
    开头报幕、念白不算（--skip-speech）；再判断唱了几遍（demo_passes），几遍的话谱子头写上 passes 再对一次。
    没对上也照样做 AI 示范，只是放原声时竖线不跟"""
    d = os.path.join(JOBS, jid)
    write_job(jid, status="running", started=time.time())
    job = freeze_library_score(jid)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
               OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2", NUMBA_NUM_THREADS="2")
    with open(os.path.join(d, "log.txt"), "w", encoding="utf-8") as log:
        try:
            sep = separate_wait(jid, d, os.path.join(d, job["file"]), log)
            has_accomp = bool(sep and sep.get("has_accomp") and os.path.exists(os.path.join(d, "vocals.wav")))
            write_job(jid, stage=None, has_accomp=has_accomp, sep_ratio=sep.get("ratio_db") if sep else None)
            score = score_path(jid, job)
            cmd = [sys.executable, ANALYZE, os.path.join(d, "vocals.wav") if has_accomp else os.path.join(d, job["file"]),
                   "--out", d, "--highpass", "auto", "--skip-speech", "--score", score]
            subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, check=True, timeout=900)
            starts = demo_lyric_starts(jid, d, cmd[2], log)  # 按歌词认出每遍从第几秒开始（11-09：457 实际唱了 4 遍）
            passes = min(4, len(starts)) if len(starts) >= 2 else demo_passes(jid, d, log)
            if passes > 1:
                job = read_job(jid)
                visual = job.get("visual") or score_edit.data_to_visual(score_edit.score_json(score))
                meta = score_edit.score_json(score)["meta"]
                sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
                import score_ocr  # noqa: E402
                title = job.get("title") or meta.get("title") or ""
                text = score_ocr.visual_to_score(title, job.get("key") or meta.get("key") or "C",
                                                 float(job.get("beats_per_bar") or meta.get("beats_per_bar") or 4),
                                                 int(job.get("tempo") or meta.get("tempo") or 0), "\n".join(bar_blocks(visual)))[0]
                with open(os.path.join(d, "score.txt"), "w", encoding="utf-8") as fh:
                    fh.write(f"passes: {passes}\n" + text)
                write_job(jid, passes=passes, score_title=f"{title or '未命名'}（唱了 {passes} 遍）")
                cmd[cmd.index("--score") + 1] = os.path.join(d, "score.txt")
                if len(starts) >= 2:
                    cmd += ["--pass-starts", ",".join(f"{x:.2f}" for x in starts[:passes])]
                log.write(f"\n原声唱了 {passes} 遍：一遍一遍地重新对\n")
                log.flush()
                subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, check=True, timeout=900)
            demo_lyric_snap(jid, d, log)                     # 最后按歌词校正竖线（11-09）
        except Exception as e:                               # noqa: BLE001
            log.write(f"\n原声和谱子没对上（放原声时竖线不跟着走）：{e}\n")


LYRIC_TIMES = os.environ.get("LYRIC_TIMES", "/data/asr/lyric_times.py")   # 每个字在第几秒（语音识别/lyric_times.py）
DEMO_OPEN = 10           # 每段歌词拿开头这么多个字去找
DEMO_GAP = 8.0           # 两遍的开头至少隔这么多秒（同一处认出几个开头只算一个）


def lyric_openings(visual):
    """每段歌词开头的几个字：[[字, ...], ...]（谱子里 // 词1:、// 词2: 那几行，连音的"-"、标点不算）"""
    verses = {}
    for b in bar_blocks(visual):
        for ln in b.splitlines()[1:]:
            m = re.match(r"\s*//\s*词?(\d*)\s*[:：]\s*(.*)", ln)
            if m:
                verses.setdefault(m.group(1) or "1", []).extend(re.sub(r"[\s\-—,，.。!！?？;；:：、]", "", m.group(2)))
    return [v[:DEMO_OPEN] for _, v in sorted(verses.items()) if len(v) >= 3]


def find_lyric_starts(tokens, openings):
    """认出来的字 [[字, 秒], ...] 里，各段歌词开头出现在第几秒（按时间排）。一处窗口里按顺序对上开头六成以上的字、
    而且窗口第一个字就是开头前三个字之一，才算（认错字不要紧：开头几个字认错一两个也行；
    第二小节以后各段一样的词不会被当成开头）。相隔不到 DEMO_GAP 秒的算同一处"""
    toks = [(c, t) for c, t in tokens if re.match(r"[一-鿿]", c)]
    hits = []
    for op in openings:
        for i in range(len(toks)):
            win, pos, got = toks[i:i + len(op) + 3], 0, []
            for k, ch in enumerate(op):
                q = next((q for q in range(pos, len(win)) if win[q][0] == ch), None)
                if q is not None:
                    got.append((k, q))
                    pos = q + 1
            if got and got[0][1] == 0 and got[0][0] <= 2 and len(got) >= max(2, 0.6 * len(op)):
                hits.append(win[0][1])
    out = []
    for t in sorted(hits):
        if not out or t - out[-1] >= DEMO_GAP:
            out.append(t)
    return out


def demo_lyric_starts(jid, d, audio, log):
    """示范的原声：用语音识别听出歌词，各段歌词开头在第几秒（find_lyric_starts）。听不出、谱子没歌词返回 []"""
    job = read_job(jid)
    visual = job.get("visual") or score_edit.data_to_visual(score_edit.score_json(score_path(jid, job)))
    openings = lyric_openings(visual)
    if not openings or not (os.path.exists(ASR_PY) and os.path.exists(LYRIC_TIMES)):
        return []
    try:
        with open(os.path.join(d, "sing_start.json"), encoding="utf-8") as fh:
            start = json.load(fh).get("speech_until") or 0.0
        out = subprocess.run([ASR_PY, LYRIC_TIMES, audio, str(start), "100000"], capture_output=True, text=True, timeout=600)
        tokens = json.loads(out.stdout.strip().splitlines()[-1])
    except Exception as e:                                   # noqa: BLE001
        log.write(f"\n按歌词认几遍：没认成（{str(e)[:120]}）\n")
        return []
    with open(os.path.join(d, "lyric_times.json"), "w", encoding="utf-8") as fh:   # 对完再按歌词校正竖线（demo_lyric_snap）用
        json.dump(tokens, fh, ensure_ascii=False)
    starts = find_lyric_starts(tokens, openings)
    log.write(f"\n按歌词认几遍：认出 {len(tokens)} 个字，歌词开头在 " + ("、".join(f"{x:.1f}" for x in starts) or "（没找到）") + " 秒\n")
    return starts


SNAP_MIN, SNAP_NEAR = 0.15, 0.6   # 按歌词校正竖线：识别出的字和竖线差这么多秒以上才看；只找前后这么多秒里的同一个字
SNAP_PITCH_WIN, SNAP_PITCH_TOL, SNAP_PITCH_LEN = 0.35, 1.0, 0.12   # 挪到哪看音高：识别时间前后多少秒里找换音；差几个半音算唱到这个音；至少唱多久


def _pitch_onsets(T, M, tgt, prv, lo, hi):
    """lo～hi 秒里从"不是这个音"换到"是这个音"（离应唱 tgt 不到 SNAP_PITCH_TOL 个半音、而且比离上一个音 prv 近，
    至少连着 SNAP_PITCH_LEN 秒）的时刻"""
    out, n = [], len(T)
    near = [m > 0 and abs(m - tgt) < SNAP_PITCH_TOL and abs(m - tgt) < abs(m - prv) for m in M]
    for i in range(1, n):
        if not (lo <= T[i] <= hi) or not near[i] or near[i - 1]:
            continue
        k = i
        while k + 1 < n and near[k + 1]:
            k += 1
        if T[k] - T[i] >= SNAP_PITCH_LEN:
            out.append(T[i])
    return out


def demo_lyric_snap(jid, d, log):
    """示范的原声：对完以后按歌词校正每个音的开始时间（11-09 你说 457 还有一点对不上）。
    谱上每个字（第几遍唱第几段歌词：几段轮流）对应的音，语音识别在附近听到同一个字、和竖线差 SNAP_MIN 秒以上的，说明这里可能没对准；
    挪到哪不照识别的时间（识别的时间本身前后差 0.25 秒左右：394 第 1 小节"生"听成比实际早 0.27 秒），而是看音高：
    识别时间前后 SNAP_PITCH_WIN 秒里，从上一个音换到这个音的那一刻；和上一个音同音高（看不出换音）、或者找不到的不动。
    不越过前后的音。457 第二段歌词有几个字合唱唱得比谱上晚（第 10 小节"上"、第 11 小节"同"约 0.45 秒），两遍一样。
    只改 notes.csv 的开始时间（示范不打分，竖线照它走）"""
    import csv
    try:
        with open(os.path.join(d, "lyric_times.json"), encoding="utf-8") as fh:
            toks = [(c, t) for c, t in json.load(fh) if re.match(r"[一-鿿]", c)]
        with open(os.path.join(d, "notes.csv"), encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            fields, rows = reader.fieldnames, list(reader)
        T, M = [], []                                        # 音高：时间、半音（MIDI）
        with open(os.path.join(d, "pitch.csv"), encoding="utf-8-sig", newline="") as fh:
            for row in csv.reader(fh):
                try:
                    t, f = float(row[0]), float(row[1])
                except (ValueError, IndexError):
                    continue
                T.append(t)
                M.append(69 + 12 * math.log2(f / 440) if f > 0 else 0.0)
    except (OSError, ValueError):
        return
    job = read_job(jid)
    visual = job.get("visual") or score_edit.data_to_visual(score_edit.score_json(score_path(jid, job)))
    lyr = []                                                 # 每小节：{第几段: [字或"-", ...]}
    for b in bar_blocks(visual):
        v = {}
        for ln in b.splitlines()[1:]:
            m = re.match(r"\s*//\s*词?(\d*)\s*[:：]\s*(.*)", ln)
            if m:
                v[int(m.group(1) or 1)] = m.group(2).split()
        lyr.append(v)
    nv = max([max(v) for v in lyr if v] or [0])
    if not nv:
        return
    by = {}
    for r in rows:
        by.setdefault((int(r.get("第几遍") or 1), int(r["小节"])), []).append(r)
    order = [r for r in rows if r.get("开始时间(秒)")]
    pos = {id(r): i for i, r in enumerate(order)}
    moved = 0
    for (p, b), rs in by.items():
        words = lyr[b - 1].get((p - 1) % nv + 1, []) if 0 < b <= len(lyr) else []
        for r, w in zip(rs, words):
            ch = re.sub(r"[^一-鿿]", "", w)[:1]
            if not ch or not r.get("开始时间(秒)"):
                continue
            t = float(r["开始时间(秒)"])
            near = [tt for c, tt in toks if c == ch and abs(tt - t) < SNAP_NEAR]
            if not near:
                continue
            tt = min(near, key=lambda x: abs(x - t))
            if abs(tt - t) < SNAP_MIN:
                continue
            i = pos[id(r)]
            try:
                tgt = 69 + 12 * math.log2(float(r["应唱(Hz)"]) / 440)
                prv = 69 + 12 * math.log2(float(order[i - 1]["应唱(Hz)"]) / 440) if i > 0 else -99.0
            except (KeyError, ValueError, TypeError):
                continue
            if abs(tgt - prv) < 0.5:                         # 和上一个音同音高：音高看不出哪里换字，不动
                continue
            lo = float(order[i - 1]["开始时间(秒)"]) + 0.05 if i > 0 else 0.0
            hi = float(order[i + 1]["开始时间(秒)"]) - 0.05 if i + 1 < len(order) else tt + SNAP_PITCH_WIN
            ons = _pitch_onsets(T, M, tgt, prv, max(lo, tt - SNAP_PITCH_WIN), min(hi, tt + SNAP_PITCH_WIN))
            if not ons:
                continue
            new = min(ons, key=lambda x: abs(x - tt))
            if abs(new - t) >= 0.1:
                r["开始时间(秒)"] = f"{new:.2f}"
                moved += 1
    with open(os.path.join(d, "notes.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    log.write(f"\n按歌词校正竖线：挪了 {moved} 个音\n")


def demo_passes(jid, d, log):
    """示范的原声唱了几遍（11-09）：谱子有几段歌词（词1、词2……），和录音里被间奏（停 DEMO_PASS_GAP 秒以上）隔开的几大段歌声一样多，就是几遍。
    不一样再按起伏比（sung_range.choose_passes），但不超过歌词段数——457 前半首、后半首旋律很像，按起伏比会判成 4 遍（实际 2 遍）"""
    import csv
    job = read_job(jid)
    visual = job.get("visual") or score_edit.data_to_visual(score_edit.score_json(score_path(jid, job)))
    verses = max([sum(1 for ln in b.splitlines() if ln.strip().startswith("//")) for b in bar_blocks(visual)] or [1]) or 1
    try:
        with open(os.path.join(d, "sing_start.json"), encoding="utf-8") as fh:
            start = json.load(fh).get("speech_until") or 0.0
        with open(os.path.join(d, "pitch.csv"), encoding="utf-8-sig") as fh:
            ts = [float(r["时间(秒)"]) for r in csv.DictReader(fh)]
    except (OSError, ValueError, KeyError):
        return 1
    ts = [x for x in ts if x >= start]
    chunks, a = [], None
    for i, x in enumerate(ts):
        if a is None:
            a = x
        if i == len(ts) - 1 or ts[i + 1] - x >= DEMO_PASS_GAP:
            if x - a >= DEMO_CHUNK_MIN:
                chunks.append((a, x))
            a = None
    log.write(f"\n原声唱了几遍：谱子 {verses} 段歌词；录音里 {len(chunks)} 大段歌声" +
              ("（" + "、".join(f"{x:.0f}–{y:.0f} 秒" for x, y in chunks) + "）" if chunks else "") + "\n")
    if verses > 1 and len(chunks) == verses:
        return verses
    if verses <= 1:
        return 1
    sys.path.insert(0, ROOT)
    import sung_range
    from analyze_singing import bar_beats, parse_score  # noqa: E402
    sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
    import score_ocr  # noqa: E402
    meta = score_edit.score_json(score_path(jid, job))["meta"]
    bpb = float(job.get("beats_per_bar") or meta.get("beats_per_bar") or 4)
    to_score = lambda ls: score_ocr.visual_to_score(job.get("title") or "", job.get("key") or meta.get("key") or "C", bpb,
                                                    int(job.get("tempo") or meta.get("tempo") or 0), "\n".join(ls))[0]
    notes = []
    p = sung_range.choose_passes(os.path.join(d, "pitch.csv"), bar_blocks(visual), to_score, parse_score, bar_beats(bpb), start=start, log=notes.append)
    log.write("；".join(notes) + "\n")
    return p if p <= verses else 1


def try_partial(jid, cmd, log, env):
    """录音是不是只唱了前面一部分？按整首分析一遍以后，用录音的音高轮廓和谱子比（sung_range.py，和速度、调都无关）。
    前 k 个小节明显比整首对得好，就只拿这 k 个小节重新分析"""
    job = read_job(jid)
    d = os.path.join(JOBS, jid)
    visual, meta = job.get("visual"), {}
    if not visual:                                           # 谱子库的谱子（10-24）：没有识谱时的 visual，从谱子文件生成（歌词也带上）
        src = score_path(jid, job)
        if not src or not os.path.exists(src):
            return
        data = score_edit.score_json(src)
        visual, meta = score_edit.data_to_visual(data), data["meta"]
    bars = bar_blocks(visual)
    pitch = os.path.join(d, "pitch.csv")
    if len(bars) < 8 or not os.path.exists(pitch):
        return
    sys.path.insert(0, ROOT)
    sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
    import score_ocr  # noqa: E402
    import sung_range
    from analyze_singing import bar_beats, parse_score  # noqa: E402
    title = job.get("title") or meta.get("title") or ""
    key = job.get("key") or meta.get("key") or "C"
    bpb = float(job.get("beats_per_bar") or meta.get("beats_per_bar") or 4)
    tempo = int(job.get("tempo") or meta.get("tempo") or 0)

    def to_score(ls):
        return score_ocr.visual_to_score(title, key, bpb, tempo, "\n".join(ls))[0]
    notes, info = [], {}
    # 整首唱了几遍（10-27）：从第一次分析找到的开始唱的地方算起（开头的报幕、前奏不算）
    start = first_sung(d)
    passes = sung_range.choose_passes(pitch, bars, to_score, parse_score, bar_beats(bpb), start=start, log=notes.append, info=info)
    if passes > 1:
        k, once = len(bars), False
    elif info.get("one", (0, 0))[0] >= 0.8 and 0.6 <= info["one"][1] <= 1.6:   # 整首唱一遍已经对得很好（10-28）：不再判"只唱了前几小节"
        k, once = len(bars), False
        notes.append("整首唱一遍对得很好，按整首")
    else:
        k, once = sung_range.choose(pitch, bars, to_score, parse_score, bar_beats(bpb), log=notes.append, start=start)
    log.write("\n判断唱了哪几小节：" + "；".join(notes) + "\n")
    if passes == 1 and not once and k >= len(bars):
        return None
    # 谱子库的谱子：改成这次结果自己的一份（谱子库那份不动），以后打开、改谱都用这一份（和识谱来的一样）
    own = {} if job.get("custom_score") else dict(custom_score=True, visual=visual, title=title, key=key, beats_per_bar=bpb, tempo=tempo,
                                                  lib_score=job.get("score"))
    if passes > 1:                                           # 整首唱了几遍：谱子头写上 passes，分析程序一遍一遍地对
        with open(os.path.join(d, "score.txt"), "w", encoding="utf-8") as fh:
            fh.write(f"passes: {passes}\n" + to_score(bars))
        write_job(jid, passes=passes, score_title=f"{title or '未命名'}（唱了 {passes} 遍）", **own)
        log.write(f"看起来整首唱了 {passes} 遍，一遍一遍地重新分析\n")
    elif once:                                                 # 整首唱了一遍，反复的地方没再唱：按去掉反复的谱子重新分析
        with open(os.path.join(d, "score.txt"), "w", encoding="utf-8") as fh:
            fh.write(to_score(sung_range.no_repeat(bars)))
        write_job(jid, no_repeat=True, score_title=f"{title or '未命名'}（唱了一遍，没唱反复）", **own)
        log.write("看起来整首唱了一遍、反复的地方没再唱，按不反复重新分析\n")
    else:   # 谱子不剪：整首照留，后面没唱的小节当"不唱"（结果页标"这次没唱"，小节号和整首一样，10-28）
        with open(os.path.join(d, "score.txt"), "w", encoding="utf-8") as fh:
            fh.write(to_score(sung_range.mute_outside(bars, 1, k)))
        first = 1 + next((i for i, b in enumerate(bars) if not b.lstrip().startswith("(")), 0)   # 前奏（不唱的小节）不算（10-28）
        write_job(jid, bar_from=1, bar_to=k, score_title=f"{title or '未命名'}（第{first}–{k}小节）", **own)
        log.write(f"看起来只唱了第 {first}–{k} 小节，只拿这几个小节重新分析\n")
    log.flush()
    for f in os.listdir(d):
        if f.startswith("contour_"):
            os.remove(os.path.join(d, f))
    new_score = os.path.join(d, "score.txt")
    if "--score" in cmd:                                     # 谱子库的谱子：重新分析要用这次结果自己的那份
        cmd = list(cmd)
        cmd[cmd.index("--score") + 1] = new_score
    subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, check=True, timeout=900)
    return new_score


def cleanup_loop():
    while True:
        now = time.time()
        for jid in os.listdir(JOBS):
            d = os.path.join(JOBS, jid)
            try:
                job = json.load(open(os.path.join(d, "job.json"), encoding="utf-8"))
                age = now - os.path.getmtime(os.path.join(d, "job.json"))
                if (RETENTION_DAYS > 0 and age > RETENTION_DAYS * 86400) or (job.get("status") == "need_part" and age > CONFIRM_DAYS * 86400):
                    shutil.rmtree(d, ignore_errors=True)
            except (OSError, ValueError):
                pass
        # 管理员删除的（10-24）：回收站里放满 TRASH_DAYS 天的才真正删掉（按操作编号的文件夹，时间看文件夹本身）
        try:
            for snap in os.listdir(TRASH):
                p = os.path.join(TRASH, snap)
                if os.path.isdir(p) and now - os.path.getmtime(p) > TRASH_DAYS * 86400:
                    shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass
        time.sleep(3600)


def refresh_loop():
    """每 5 分钟（10-30，第 21 讲）：把管理员页、"我的历史"要用的派生数据先算好（有变化的才重算，见 derived）；
    AI 示范没做成的自动再请一次。网站刚启动等 30 秒，让重新排队的分析先开始"""
    time.sleep(30)
    while True:
        try:
            warm_derived()
        except Exception as e:                               # noqa: BLE001
            print("预先算管理员页的数据出错：", e)
        try:
            svs_retry_scan()
        except Exception as e:                               # noqa: BLE001
            print("AI 示范自动重试出错：", e)
        time.sleep(300)


def warm_derived():
    for jid in os.listdir(JOBS):
        try:
            if read_job(jid).get("status") != "done":
                continue
        except Exception:                                    # noqa: BLE001
            continue
        _job_summary(jid)
        match_stats(os.path.join(JOBS, jid))
    doubt_groups()
    for k in [k for k in _derived if not os.path.isdir(k[1])]:   # 删掉、过期的结果不再记着
        _derived.pop(k, None)


def svs_retry_scan():
    """AI 示范没做成的（后台程序报失败，或者请求发出 SVS_PENDING_MAX 还没结果）：一天内分析完的，自动再请一次（只一次，10-30）"""
    now = time.time()
    for jid in os.listdir(JOBS):
        d = os.path.join(JOBS, jid)
        try:
            job = read_job(jid)
        except Exception:                                    # noqa: BLE001
            continue
        if job.get("status") != "done" or job.get("svs_retried") or job.get("trial_of") or now - (job.get("finished") or 0) > 86400:
            continue
        if not any(os.path.exists(os.path.join(d, f)) for f in ("svs_request.json", "svs_status.json")):
            continue
        if svs_info(jid)["status"] == "failed":
            write_job(jid, svs_retried=now)
            svs_request(jid)


def warm_up():
    """提前加载识谱程序（它会顺带加载 librosa 等，第一次要一两分钟），免得第一个上传截图的人久等"""
    if ocr_enabled():
        try:
            sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
            import score_ocr  # noqa: F401
        except Exception:                                    # noqa: BLE001
            pass


def ai_en_catchup():
    """网站启动时补翻（10-23）：最近两周有中文评语、没有对得上的英文版的，在后台挨个翻。
    分析刚做完就重启网站，后台正在翻的会被打断（10-23 出过：用户在英文页面上看到中文点评）"""
    import ai_en
    time.sleep(20)                                           # 等网站先起来
    cut = time.time() - 14 * 86400
    for jid in sorted(os.listdir(JOBS)):
        d = os.path.join(JOBS, jid)
        try:
            if max(os.path.getmtime(os.path.join(d, f)) for f in ("summary.json", "progress.json") if os.path.exists(os.path.join(d, f))) < cut:
                continue
        except ValueError:                                   # 两个都没有
            continue
        try:
            ai_en.ensure_en(d)                               # 已经有对得上的英文版就什么也不做
        except Exception as e:                               # noqa: BLE001
            print("补翻英文没成功：", jid, e)


@app.on_event("startup")
def startup():
    threading.Thread(target=cleanup_loop, daemon=True).start()
    threading.Thread(target=ai_en_catchup, daemon=True).start()
    threading.Thread(target=warm_up, daemon=True).start()
    threading.Thread(target=refresh_loop, daemon=True).start()
    # 服务重启前没做完的任务，重新排队
    for jid in sorted(os.listdir(JOBS)):
        p = os.path.join(JOBS, jid, "job.json")
        if os.path.exists(p):
            job = json.load(open(p, encoding="utf-8"))
            if job.get("sep_only") and job.get("status") in ("queued", "running"):
                submit_sep(jid)
            elif job.get("status") in ("queued", "running") and (job.get("score_only") or os.path.exists(os.path.join(JOBS, jid, job.get("file") or ""))):
                enqueue(jid)
            elif job.get("status") == "ocr":
                submit_ocr(jid)
            if job.get("status") != "ocr" and other_parts_todo(job):   # 合唱谱的其余声部还没认完的（11-03 上线时顺带补齐以前传的）
                submit_other_parts(jid)


# ---------------------------------------------------------------- 页面
# 网页样式在 static/site.css（page() 用 <link> 引用；改样式不用重启网站）

ICON_SCORE = ('<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" '
              'stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>'
              '<path d="M10 17v-5l5-1v4"/><circle cx="8.5" cy="17" r="1.5"/><circle cx="13.5" cy="15" r="1.5"/></svg>')
# 音频文件（10-25 负责人：原来的麦克风图标让人以为点了就能在网页上录音——网页是 http，浏览器不让网页用麦克风，只能上传录好的文件）：
# 照 iPhone"语音备忘录"的图标：圆角方块（主题蓝）上一排声波竖条，播放线（黄色，上下两个小圆点）左边的白、右边的半透明
ICON_MIC = ('<svg class="ic" viewBox="0 0 24 24" stroke-linecap="round">'
            '<rect x="1" y="1" width="22" height="22" rx="5.5" fill="currentColor"/>'
            '<path d="M4.2 10.8v2.4M5.6 9.4v5.2M7 7.4v9.2M8.4 9v6M9.8 5.8v12.4M11.2 8v8M12.6 5v14" stroke="#fff" stroke-width="1"/><path d="M15.4 8.4v7.2M16.8 6.8v10.4M18.2 9.6v4.8M19.6 10.8v2.4" stroke="#fff" stroke-width="1" opacity=".55"/>'
            '<path d="M14 4.6v14.8" stroke="#ffd43b" stroke-width="1"/><circle cx="14" cy="4.4" r="1.1" fill="#ffd43b"/>'
            '<circle cx="14" cy="19.6" r="1.1" fill="#ffd43b"/></svg>')
ICON_LOCK = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
             'stroke-linejoin="round"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>')

JS_FILE = """<script>
document.querySelectorAll('.chip input').forEach(function(r){ r.addEventListener('change', function(){
  document.querySelectorAll('.chip').forEach(function(l){ var i = l.querySelector('input'); if (i && i.name === r.name) l.classList.toggle('on', i.checked); }); }); });
function fmtSize(n){ return n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB'; }
// 谱子选好后直接显示小图：看得到小图才算真的选上了；空文件、读不出来的图当场提示（10-19：安卓微信从聊天选图，看着选了、其实没交给网页）
function imgWarn(head){
  var iw = document.getElementById('imgwarn');
  if (!iw) return;
  if (head) { iw.querySelector('b').textContent = head; iw.style.display = 'block'; } else iw.style.display = 'none';
}
function scorePreview(d, inp){
  var pv = d.querySelector('img.pv'), f = inp.files[0];
  if (pv) { pv.remove(); pv = null; }
  if (!f) return;
  if (!f.size) { d.classList.remove('has'); imgWarn(T('这张图片是空的，没有选上。')); return; }
  imgWarn('');
  if (!/^image\\//.test(f.type) || /heic|heif/i.test(f.type + f.name)) return;   // PDF、iPhone 的 HEIC 照片：浏览器画不出小图，只显示文件名
  pv = document.createElement('img'); pv.className = 'pv'; pv.alt = T('谱子小图');
  pv.onerror = function(){ pv.remove(); d.classList.remove('has'); imgWarn(T('这张图片读不出来，没有选上。')); };
  pv.src = URL.createObjectURL(f);
  d.appendChild(pv);
}
document.querySelectorAll('.drop').forEach(function(d){
  var inp = d.querySelector('input[type=file]'), nm = d.querySelector('.fname');
  function show(){
    if (inp.files.length) { d.classList.add('has'); nm.textContent = T('✓ {name}（{size}）', {name: inp.files[0].name, size: fmtSize(inp.files[0].size)}); }
    else { d.classList.remove('has'); }
    if (inp.name === 'score_image') scorePreview(d, inp);
  }
  inp.addEventListener('change', show);
  ['dragenter', 'dragover'].forEach(function(e){ d.addEventListener(e, function(ev){ ev.preventDefault(); d.classList.add('over'); }); });
  ['dragleave', 'drop'].forEach(function(e){ d.addEventListener(e, function(){ d.classList.remove('over'); }); });
  d.addEventListener('drop', function(ev){ ev.preventDefault(); if (ev.dataTransfer.files.length) { inp.files = ev.dataTransfer.files; inp.dispatchEvent(new Event('change')); } });   // 当成选了文件：show 和别的监听（大按钮的字）都会跑
});
// 必选的录音框：不靠浏览器自己的"请选择文件"小气泡（上传框是自己画的、真正的文件控件看不见，微信里那个气泡常常不出来，
// 点了按钮什么反应都没有——10-19 有人说"传不上去、没有任何信息"）。表单设 novalidate，自己检查，没选就在框下面出橙色提示
document.querySelectorAll('form').forEach(function(fm){
  if (!fm.querySelector('.drop input[type=file][required]')) return;
  fm.setAttribute('novalidate', '');
  fm.addEventListener('submit', function(e){
    var first = null;
    fm.querySelectorAll('.drop input[type=file][required]').forEach(function(inp){
      var d = inp.closest('.drop'), w = d.nextElementSibling;
      var empty = !inp.files.length || !inp.files[0].size;
      if (!(w && w.classList.contains('reqwarn'))) {
        if (!empty) return;
        w = document.createElement('div'); w.className = 'warnbox reqwarn';
        w.innerHTML = T('<b>还没有选录音。</b>请先点上面的框，选好录音文件（框会变绿、显示文件名），再点按钮。在微信里选不到录音的话，点右上角 … 选“在浏览器打开”再传。');
        d.parentNode.insertBefore(w, d.nextSibling);
      }
      w.style.display = empty ? 'block' : 'none';
      if (empty && !first) first = w;
    });
    if (first) { e.preventDefault(); e.stopImmediatePropagation(); first.scrollIntoView({block: 'center'}); }
  });
  fm.querySelectorAll('.drop input[type=file][required]').forEach(function(inp){
    inp.addEventListener('change', function(){ var w = inp.closest('.drop').nextElementSibling; if (w && w.classList.contains('reqwarn') && inp.files.length) w.style.display = 'none'; });
  });
});
function syncRadios(){
  document.querySelectorAll('.choice, .chip, .tab').forEach(function(l){ var r = l.querySelector('input'); l.classList.toggle('on', r.checked); });
  var img = document.querySelector('input[name=score][value=__image__]'), box = document.getElementById('imgbox');
  if (box) box.style.display = (img && img.checked) ? 'block' : 'none';
  var lib = document.querySelector('input[name=score][value=__library__]'), lbox = document.getElementById('libbox');
  if (lbox) lbox.style.display = (lib && lib.checked) ? 'block' : 'none';
  // 第 1 步"要做什么"（11-01）：分析我唱的 = 谱子 + 录音；AI 示范 = 只要谱子；分离伴奏和人声 = 只要一首歌。
  // 用不着的那一步藏起来，剩下的重新编号；按钮跟着换名字：开始分析 / 生成 AI 示范 / 开始分离（11-01 你说只写"开始分析"不确切）
  var m = homeMode(), sep = m === 'separate';
  var tl = document.querySelector('input[name=tool]:checked'), tr = sep && tl && tl.value === 'transpose';   // 音频工具：分离 / 移调 / 钢琴（11-09）
  var k = sep && tl && tl.value !== 'separate' ? tl.value : m;   // 第 3 步的标题、小字、按钮按这个换
  var show = function(id, on){ var e = document.getElementById(id); if (e) e.style.display = on ? '' : 'none'; };
  show('toolcard', sep); show('semisbox', tr);
  show('scorecard', !sep); show('audiocard', true); show('kindbox', m === 'analyze'); show('demolib', m === 'demo');   // 歌唱示范先从示范库里选（11-09）
  var stt = document.getElementById('score-t');
  if (stt) { if (!stt.getAttribute('data-t')) stt.setAttribute('data-t', stt.textContent); stt.textContent = stt.getAttribute('data-' + m) || stt.getAttribute('data-t'); }   // AI 示范也可以传原声（11-09），可选
  document.querySelectorAll('.mode-hint').forEach(function(h){ h.style.display = h.getAttribute('data-mode') === m ? '' : 'none'; });
  var n = 0;
  document.querySelectorAll('#mainform .step .n').forEach(function(e){ if (e.offsetParent !== null) e.textContent = ++n; });
  // 分离时：第 3 步改叫"上传要分离的歌"，上传框下面的小字（"建议 1–2 分钟以内"）换成整首歌的说法，"怎么录音"藏起来
  var at = document.getElementById('audio-t'), sm = document.getElementById('audio-small');
  if (at) { if (!at.getAttribute('data-t')) at.setAttribute('data-t', at.textContent); at.textContent = at.getAttribute('data-' + k) || at.getAttribute('data-t'); }
  if (sm) { if (!sm.getAttribute('data-t')) sm.setAttribute('data-t', sm.innerHTML); sm.innerHTML = sm.getAttribute('data-' + k) || sm.getAttribute('data-t'); }
  show('howto-audio', m === 'analyze');
  var go = document.getElementById('go-btn');
  if (go && !go.disabled) go.textContent = go.getAttribute('data-' + k) || go.textContent;   // 按钮上的字服务器已经翻好
}
function homeMode(){
  var r = document.querySelector('input[name=mode]:checked');
  return r ? r.value : 'analyze';
}
document.querySelectorAll('.choice input, .chip input, .tab input').forEach(function(r){ r.addEventListener('change', syncRadios); });
(function(){ var s = document.querySelector('select[name=semis]'), w = document.getElementById('semiswarn');
  if (s && w) s.addEventListener('change', function(){ if (s.value) w.style.display = 'none'; }); })();
document.querySelectorAll('input[name=mode]').forEach(function(r){ r.addEventListener('change', function(){   // 换了"要做什么"：上一种的提示收起来
  ['libwarn', 'imgwarn', 'sepwarn', 'audiowarn'].forEach(function(id){ var w = document.getElementById(id); if (w) w.style.display = 'none'; }); }); });
// 首页的大按钮：10-20 到 10-23 曾按选没选录音换成"只要谱子，听 AI 唱"，你觉得不合理，改成一直写"开始分析"。
// 11-01 起做什么由第 1 步的卡片定（以前只传谱子就是 AI 示范，是隐含的），按钮跟着卡片换名字（你要的）
// 首页每次打开都回到默认（10-20）：要做什么选"分析我唱的"，曲目选"上传谱子"（识谱关着时是谱库）、谱库下拉框"请选择曲目"、唱谱 / 唱词都不选。
// 浏览器刷新或按"返回"时会把上次的选择恢复回来（表单上的 autocomplete="off" 管刷新，这里管"返回"时从缓存里整页拿回来的情况）
function resetHome(){
  var f = document.getElementById('mainform');
  if (!f) return;
  var m0 = f.querySelector('input[name=mode][value=analyze]'); if (m0) m0.checked = true;
  var img = f.querySelector('input[name=score][value=__image__]'), lib = f.querySelector('input[name=score][value=__library__]');
  if (img) img.checked = true; else if (lib) lib.checked = true;
  var sel = f.querySelector('select[name=library_song]'); if (sel) sel.selectedIndex = 0;
  f.querySelectorAll('input[name=kind]').forEach(function(r){ r.checked = false; });
  f.querySelectorAll('input[type=file], select, #go-btn').forEach(function(x){ x.disabled = false; });   // 提交时关掉的（见下面），按"返回"回来要打开
  ['libwarn', 'imgwarn', 'sepwarn', 'audiowarn'].forEach(function(id){ var w = document.getElementById(id); if (w) w.style.display = 'none'; });
}
resetHome();
window.addEventListener('pageshow', function(){ resetHome(); syncRadios(); });   // 第一次打开、从缓存里拿回来都会触发
syncRadios();
if (/MicroMessenger/i.test(navigator.userAgent)) { var wx = document.getElementById('wx'); if (wx) wx.style.display = 'block'; }
// iPhone / iPad：网页拿不到"语音备忘录"，录音要从"文件"里选。只写录音的扩展名，点上传时就直接进"文件"，不再出现"照片图库""拍视频"
var isIOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
if (isIOS) {
  var au = document.querySelector('input[name=file]');
  if (au) au.setAttribute('accept', '.m4a,.mp3,.wav,.aac,.caf,.amr,.3gp,.ogg,.opus,.flac');
}
// 怎么录音、怎么上传：iPhone 和安卓各显示自己的那一条，并展开（电脑上两条都列出、收起来）
(function(){
  var ha = document.getElementById('howto-audio');
  if (!ha) return;
  var key = isIOS ? 'ios' : (/Android|HarmonyOS/i.test(navigator.userAgent) ? 'android' : '');
  if (!key) return;
  ha.querySelectorAll('.tip-brand').forEach(function(p){ p.style.display = p.getAttribute('data-brand') === key ? '' : 'none'; });
  ha.open = true;
})();
var mf = document.getElementById('mainform');
// 选了"上传谱子"却没选到图片（微信里从聊天选图有时拿不到文件，或者拿到的是空文件）：当场提示，不提交。
// 以前要等录音传完，服务器才回一句"请同时选择谱子截图"，有人以为自己选了、没看懂（10-19）
function imgMissing(){
  var img = mf.querySelector('input[name=score][value=__image__]'), si = mf.querySelector('input[name=score_image]');
  return !!(img && img.checked && si && (!si.files.length || !si.files[0].size || !si.closest('.drop').classList.contains('has')));
}
// 安卓微信：上传框只写"图片"，点了打开的是微信自己的相册（图片、HEIC、PDF 混在一起写时，常打开一个通用的"文件"选择器，从那里选聊天图片最容易拿不到文件）；
// 要传 PDF 的点下面单独的链接
var si0 = document.querySelector('input[name=score_image]');
if (si0 && /MicroMessenger/i.test(navigator.userAgent) && /Android/i.test(navigator.userAgent)) {
  si0.setAttribute('accept', 'image/*');
  var ph = document.getElementById('pdfhint'), pl = document.getElementById('pdflink');
  if (ph && pl) {
    ph.style.display = 'block';
    pl.addEventListener('click', function(e){
      e.preventDefault();
      si0.setAttribute('accept', '.pdf,application/pdf');
      si0.click();
      setTimeout(function(){ si0.setAttribute('accept', 'image/*'); }, 1500);
    });
  }
}
// 谱库曲子：下拉框默认是"请选择曲目"（空的），选了"选择谱库曲子"却没选曲目就当场提示。
// 以前默认是第一首（快嘴练习），没动下拉框就拿快嘴练习去对，结果几乎全红（10-20，有人传的是节拍音准训练八）
function libMissing(){
  var lib = mf.querySelector('input[name=score][value=__library__]'), sel = mf.querySelector('select[name=library_song]');
  return !!(lib && lib.checked && sel && !sel.value);
}
// 没选录音（11-01）：分析我唱的、分离伴奏和人声都要有；AI 示范不要
function audioMissing(){
  var au = mf.querySelector('input[name=file]');
  return !!(au && (!au.files.length || !au.files[0].size));
}
if (mf) {
  var iw = document.getElementById('imgwarn'), lw = document.getElementById('libwarn');
  var ls = mf.querySelector('select[name=library_song]');
  if (ls && lw) ls.addEventListener('change', function(){ if (ls.value) lw.style.display = 'none'; });
  // 谱子库的合唱谱（11-03）：一首歌一个选项，选了再选声部；"分析我唱的"多一个"不确定，让电脑听我的录音判断"（默认选它）。
  // 选项的值是第一个声部，提交时换成选的那个声部；选了让电脑判断的带上 part_auto=1
  var ppick = document.getElementById('partpick');
  var partOpts = function(){
    if (!ppick || !ls) return;
    var o = ls.options[ls.selectedIndex], parts = o && o.getAttribute('data-parts'), box = ppick.querySelector('.part-opts');
    box.innerHTML = '';
    if (!parts) { ppick.style.display = 'none'; return; }
    var items = JSON.parse(parts);
    if (homeMode() === 'analyze') items.unshift(['auto', ppick.getAttribute('data-auto'), ppick.getAttribute('data-auto-sub')]);
    items.forEach(function(it, i){
      var l = document.createElement('label'), r = document.createElement('input'), b = document.createElement('b');
      l.className = 'choice' + (i ? '' : ' on'); r.type = 'radio'; r.name = 'libpart'; r.value = it[0]; r.checked = !i; b.textContent = it[1];
      l.appendChild(r); l.appendChild(b);
      if (it[2]) { var sp = document.createElement('span'); sp.textContent = it[2]; l.appendChild(sp); }
      r.addEventListener('change', function(){ box.querySelectorAll('.choice').forEach(function(x){ x.classList.toggle('on', x.querySelector('input').checked); }); });
      box.appendChild(l);
    });
    ppick.style.display = 'block';
  };
  if (ls) ls.addEventListener('change', partOpts);
  mf.querySelectorAll('input[name=mode]').forEach(function(r){ r.addEventListener('change', partOpts); });
  window.addEventListener('pageshow', partOpts);
  mf.addEventListener('submit', function(){
    if (!ppick || ppick.style.display === 'none') return;
    var o = ls.options[ls.selectedIndex], c = ppick.querySelector('input[name=libpart]:checked'), first = JSON.parse(o.getAttribute('data-parts'))[0][0];
    ppick.querySelector('input[name=part_auto]').value = c && c.value === 'auto' ? '1' : '';
    o.value = c && c.value !== 'auto' ? c.value : first;
  });
  var au1 = mf.querySelector('input[name=file]');
  if (au1) au1.addEventListener('change', function(){
    ['sepwarn', 'audiowarn'].forEach(function(id){ var w = document.getElementById(id); if (w) w.style.display = 'none'; });
  });
  mf.addEventListener('submit', function(e){
    var m = homeMode();
    if (m !== 'separate' && libMissing()) {
      e.preventDefault();
      if (lw) { lw.style.display = 'block'; lw.scrollIntoView({block: 'center'}); }
      return;
    }
    if (m !== 'separate' && imgMissing()) {
      e.preventDefault();
      var si = mf.querySelector('input[name=score_image]');
      if (iw) { if (!si.files.length) iw.querySelector('b').textContent = T('还没有选到谱子图片。'); iw.style.display = 'block'; iw.scrollIntoView({block: 'center'}); }
      return;
    }
    var tl = mf.querySelector('input[name=tool]:checked'), sel = mf.querySelector('select[name=semis]');
    if (m === 'separate' && tl && tl.value === 'transpose' && sel && !sel.value) {   // 歌曲移调：要先选移多少（11-09）
      e.preventDefault();
      var sw = document.getElementById('semiswarn');
      if (sw) { sw.style.display = 'block'; sw.scrollIntoView({block: 'center'}); }
      return;
    }
    if (m !== 'demo' && audioMissing()) {   // 提示框在页面上（服务器翻好的），藏着，这里显示出来
      e.preventDefault();
      var w = document.getElementById(m === 'separate' ? 'sepwarn' : 'audiowarn');
      if (w) { w.style.display = 'block'; w.scrollIntoView({block: 'center'}); }
      return;
    }
    // 用不着的文件不传：AI 示范不传录音，分离不传谱子（关掉的输入框不会提交；按"返回"回来时 resetHome 再打开）
    if (m === 'demo' && audioMissing()) mf.querySelectorAll('input[name=file]').forEach(function(x){ x.disabled = true; });   // 选了原声就一起传（11-09）
    if (m === 'separate') mf.querySelectorAll('input[name=score_image], select[name=library_song]').forEach(function(x){ x.disabled = true; });
    var b = mf.querySelector('button.primary'); b.disabled = true; b.textContent = T('正在上传，请稍候…');
  });
}
</script>"""



def page(title, body, refresh=None, status=200, hero=None, wide=False, printing=False):
    """printing：打印用的样子（结果页 ?print=1，服务器存 PDF 用，10-30）——没有顶上的横条，不载 fp.js（不然服务器打开一次就记成一台新设备）"""
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    # 每页顶上一条紫色横条：标志 + "视唱练习"，点了回首页。首页的横条大一些，下面还有一句介绍（hero）。
    # 10-22：首页只放标志、不写"视唱练习"（下面大标题里已经有，site.css 把字藏起来）；别的页面标志和字在一起
    logo = f'<img src="{static_url("logo.svg")}" alt="" width="30" height="30">'
    home_t = T("视唱练习 · 回首页")
    # 右上角"我的历史"：每页都有，谁都能一眼找到自己的历史（以前只在首页底下一行小字里，10-19 有人问"怎么进历史"）。
    # 旁边是语言切换（10-22）：中文页面上写"English"，英文页面上写"中文"，点了记住（/lang 写 cookie，回到原来那一页）
    other = ("zh", "中文") if i18n.is_en() else ("en", "English")
    top = (f'<div class="top{"" if hero else " slim"}"><div class="in"><a class="brand" href="/" title="{home_t}" aria-label="{home_t}">{logo}'
           f'<span class="brand-t">{T("视唱练习")}</span></a>'
           f'<a class="top-me" href="/me">{T("我的历史")}</a>'
           f'<a class="top-lang" href="/lang?to={other[0]}" lang="{"zh-CN" if other[0] == "zh" else "en"}" '
           f'title="{"切换到中文" if other[0] == "zh" else "Switch to English"}">{other[1]}</a></div>'
           + (f'<div class="hero">{hero}</div>' if hero else "") + '</div>')
    cls = ' class="home"' if hero else ' class="print"' if printing else ""
    if printing:
        top = ""
    fp = "" if printing else f'<script src="{static_url("fp.js")}" defer></script>'
    return HTMLResponse(f"""<!doctype html><html lang="{"en" if i18n.is_en() else "zh-CN"}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">{meta}<title>{html.escape(title)}</title>
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" href="{static_url("logo.svg")}" type="image/svg+xml">
<link rel="apple-touch-icon" href="{static_url("apple-touch-icon.png")}"><link rel="stylesheet" href="{static_url("site.css")}">{i18n.js_head()}{fp}</head><body{cls}>{top}<div class="wrap{" wide" if wide else ""}">{body}</div></body></html>""",
                        status_code=status, headers={"Vary": "Cookie, Accept-Language"})


@app.get("/lang")
def set_lang(request: Request, to: str = "zh"):
    """右上角的"English / 中文"：记住选的语言（cookie，十年），回到刚才那一页（只回本站的页面）"""
    from urllib.parse import urlsplit
    # 只取上一页地址里的路径（不带网站名），所以跳不到别的网站去。不比较网站名：nginx 后面程序看到的地址和浏览器里的端口不一样
    back = urlsplit(request.headers.get("referer") or "")
    nxt = (back.path or "/") + (f"?{back.query}" if back.query else "")
    if not nxt.startswith("/") or nxt.startswith("//") or nxt.startswith("/lang"):
        nxt = "/"
    resp = RedirectResponse(nxt, status_code=303)
    resp.set_cookie(i18n.COOKIE, "en" if to == "en" else "zh", max_age=10 * 365 * 86400, samesite="lax")
    return resp


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    from http import HTTPStatus
    try:
        phrase = HTTPStatus(exc.status_code).phrase           # 框架自己的英文默认说法（"Not Found"）不算给人看的话
    except ValueError:
        phrase = ""
    own = isinstance(exc.detail, str) and exc.detail and exc.detail != phrase
    msg = T(exc.detail) if own else T({404: "没有这个页面", 405: "不支持这种访问方式", 413: "文件太大了"}.get(exc.status_code, "出错了"))
    if request.method == "POST":                             # 上传、再交一段等失败：记下原因，以后有人说"传不上去"能查到是哪一种
        log_upload_error(request, exc.status_code, msg)
    return page(T("出错了"), f'<div class="card"><div class="status err">{html.escape(msg)}</div>'
                       f'<p><a class="btn gray" href="javascript:history.back()">{T("返回上一页")}</a> '
                       f'<a class="btn" href="/">{T("回到首页")}</a></p></div>', status=exc.status_code)


def log_upload_error(request, status, msg):
    """上传失败的原因记到 数据目录/upload_errors.log：时间、IP、手机/浏览器、状态码、给用户看的那句话"""
    try:
        ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")).split(",")[0].strip()
        with open(os.path.join(DATA, "upload_errors.log"), "a", encoding="utf-8") as fh:
            fh.write("\t".join((time.strftime("%Y-%m-%d %H:%M:%S"), ip, request.url.path, str(status), msg,
                                request.headers.get("user-agent", "")[:200])) + "\n")
    except OSError:
        pass


@app.exception_handler(RequestValidationError)
async def form_error(request: Request, exc: RequestValidationError):
    missing = [str(e.get("loc", ["", ""])[-1]) for e in exc.errors()]
    msg = T("请先选择录音文件") if "file" in missing else T("表单没有填完整，请返回检查")
    if request.method == "POST":
        log_upload_error(request, 400, msg)
    return page(T("出错了"), f'<div class="card"><div class="status err">{msg}</div>'
                       f'<p><a class="btn gray" href="javascript:history.back()">{T("返回上一页")}</a></p></div>', status=400)


def score_list():
    out = []
    for f in sorted(os.listdir(SCORES)):
        if f.endswith(".score.txt"):
            title = f[:-10]
            with open(os.path.join(SCORES, f), encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("title:"):
                        title = line.split(":", 1)[1].strip()
                        break
            out.append((f, title))
    # 最新进谱库的在前（10-20）。程序自带的（快嘴练习）按谱库里同名那一份进来的时间排，没有就排最后；和自带的同名的谱库曲子只显示自带的
    lib = library.songs(DATA, with_time=True)
    when = {library.norm_title(t): c for _, t, c in lib}
    have = {library.norm_title(t) for _, t in out}
    allv = [(when.get(library.norm_title(t), 0), f, t) for f, t in out] + [(c, v, t) for v, t, c in lib if library.norm_title(t) not in have]
    return [(v, t) for _, v, t in sorted(allv, key=lambda x: -x[0])]


def filebox(name, accept, text, required=False, icon="", small=""):
    """大的上传框：可以点击，也可以把文件拖进来（电脑上）；选好后变绿、显示文件名和大小"""
    return (f'<label class="drop">{icon}<div class="big">{text}<span class="drag">{T("，或把文件拖到这里")}</span></div>'
            f'<div class="small">{small}</div>'
            f'<div class="fname"></div>'
            f'<input type="file" name="{name}" accept="{accept}"{" required" if required else ""}></label>')


def practice_list(sid):
    """这个人练过的歌：[(最近一次的编号, 歌名, 交了几次, 最近一次的时间)]，最近练的在前"""
    songs = {}
    for x in person_jobs(sid):
        if not re.fullmatch(r"[0-9a-f]{32}", x) or not os.path.exists(os.path.join(JOBS, x, "job.json")):
            continue
        try:
            j = read_job(x)
        except (HTTPException, OSError, ValueError):
            continue
        if j.get("status") != "done" or not score_path(x, j):
            continue
        k = j.get("group") or song_key(j) or x
        n, last = songs.get(k, (0, None))
        songs[k] = (n + 1, (x, j) if last is None or j.get("created", 0) > last[1].get("created", 0) else last)
    out = [(last[0], song_name(last[1]), n, last[1].get("created", 0)) for n, last in songs.values()]
    return sorted(out, key=lambda t: -t[3])


# 首页"怎么录音、怎么上传？"里 iPhone、安卓各一段（10-22 抽成常量：英文对照表按整段找）
HOWTO_IOS = ('<p class="tip-brand" data-brand="ios"><b>iPhone</b>：网页拿不到"语音备忘录"里的录音，要先存到"文件"里：<br>\n'
             '① 打开"语音备忘录"（Voice Memos），点红色圆钮开始录，唱完再点一下停止；<br>\n'
             '② 点这段录音旁边的 <b>···</b> → <b>分享</b>（Share），在弹出的面板里<b>往上推</b>：上面一排是 App 图标，不要点；下面的<b>文字列表</b>里有 <b>存储到"文件"</b>（Save to Files）。没有的话，拉到最底下点"编辑操作"（Edit Actions），把它加上；<br>\n'
             '③ 选"我的 iPhone"（On My iPhone），点"存储"（Save）；<br>\n'
             '④ 回到这里点"点击上传音频文件"，在<b>"最近使用"</b>（Recents）里就能看到它。</p>')
HOWTO_ANDROID = ('<p class="tip-brand" data-brand="android"><b>安卓</b>：<br>\n'
                 '① 打开"录音机"（有的叫"录音"），点红色按钮开始录，唱完点停止并保存；<br>\n'
                 '② 回到这里点"点击上传音频文件"，选<b>"文件管理"</b>（或"文件"）；<br>\n'
                 '③ 点<b>"最近"</b>或<b>"音频"</b>，刚录的那段一般在最上面。找不到的话，到 Recordings、Sounds 或"录音"文件夹里找。</p>')


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    # 曲目：上传谱子放第一个（默认）；谱子库里的曲子很少，大多数人都要上传谱子
    choices = ""
    if ocr_enabled():
        choices += ('<label class="choice"><input type="radio" name="score" value="__image__" checked>'
                    f'<b>{T("上传谱子")}</b><span>{T("截图、照片或 PDF，自动识谱")}</span></label>')
    songs = score_list()
    # 谱子库的合唱谱：同一首歌的几个声部合成一个选项（11-03 你定的），选了再选声部
    pinfo, lib_items, pgroups = library.part_info(DATA), [], {}
    for v, t in songs:
        if v in pinfo:
            title, pp = pinfo[v]
            k = library.name_key(title)
            if k not in pgroups:
                pgroups[k] = (title, [])
                lib_items.append(("g", k))
            pgroups[k][1].append((PART_ORDER.index(pp) if pp in PART_ORDER else 9, v, pp, t))
        else:
            lib_items.append(("s", (v, t)))
    if songs:  # 谱子库：一张卡片，选中后用下拉框选具体曲子
        checked = "" if ocr_enabled() else " checked"
        choices += (f'<label class="choice"><input type="radio" name="score" value="__library__"{checked}>'
                    f'<b>{T("选择谱库曲子")}</b><span>{T("谱库里已有 {n} 首（大家上传过的也在里面）", n=len(lib_items))}</span></label>')
    # 第 1 步"要做什么"（11-01 你定的：三样都做成卡片。以前只传谱子就是 AI 示范，是隐含的；11-01 先给分离加了一张卡片，
    # 你说不一致）。分离要分离服务开着才有
    modes = [("analyze", T("分析我唱的"), T("上传谱子和自己唱的录音，看唱得准不准")),
             ("demo", T("歌唱示范"), T("先从示范库里找；库里没有就上传谱子（可以再加原唱录音），做成示范放进库里"))]   # 11-09 你定的
    if SEP_ENABLED:
        modes.append(("separate", T("音频工具"), T("只上传一首歌：分离伴奏和人声、整首歌移调、分离钢琴和其他乐器，可以下载")))   # 11-09 你定的名字
    # 11-09 你说"要做什么"三张卡片容易混：做成三个标签页（三个入口），点哪个就是哪个；标签下面一行说这个入口做什么
    mode_cards = "".join(f'<label class="tab{" on" if i == 0 else ""}"><input type="radio" name="mode" value="{v}"{" checked" if i == 0 else ""}>'
                         f'<b>{t}</b></label>' for i, (v, t, s) in enumerate(modes))
    mode_hints = (f'<div class="mode-hint" data-mode="analyze"><div class="hint" style="margin:0">' + modes[0][2] + '</div></div>'
                  f'<div class="mode-hint" data-mode="demo" style="display:none"><div class="hint" style="margin:0">'
                  + T("示范库里的歌，选了就能听：原声（谱子上的竖线跟着走）和 AI 示范，都可以下载，也能下载歌谱。"
                      "库里没有的，在下面上传这首歌的谱子（可以再加原唱录音：开头有报幕、有伴奏、唱了几遍都可以），做好就放进示范库。不打分。")
                  + '</div></div>')
    if SEP_ENABLED:
        mode_hints += (f'<div class="mode-hint" data-mode="separate" style="display:none"><div class="hint" style="margin:0">'
                       + T("只上传一首歌（mp3、m4a、wav 等，{m} 分钟以内），不用谱子，也不分析唱得准不准。三样工具："
                           "<b>分离伴奏和人声</b>（伴奏、人声分成两个文件）；<b>歌曲移调</b>（整首歌升高或降低几个半音，速度不变）；"
                           "<b>分离钢琴和其他乐器</b>（比如小提琴和钢琴的曲子，钢琴、其他分成两个文件）。做好的都可以听、可以下载。",
                           m=SEP_ONLY_MAX_SEC // 60)
                       + '</div></div>')
    semis_opts = "".join(f'<option value="{n}">{transpose_word(n)}</option>' for n in range(1, TRANSPOSE_MAX + 1)) + "".join(
        f'<option value="{-n}">{transpose_word(-n)}</option>' for n in range(1, TRANSPOSE_MAX + 1))
    # 音频工具（11-09 你定的）：分离伴奏和人声（原来就有的）、歌曲移调（升高 / 降低 1–6 个半音，伴奏和人声一起，速度不变）
    tool_card = (f'<div class="card" id="toolcard" style="display:none"><div class="step"><div class="n">2</div><b>{T("用哪个工具")}</b></div>'
                 f'<div class="chips" style="margin:6px 0 2px">'
                 f'<label class="chip on"><input type="radio" name="tool" value="separate" checked>{T("分离伴奏和人声")}</label>'
                 f'<label class="chip"><input type="radio" name="tool" value="transpose">{T("歌曲移调")}</label>'
                 f'<label class="chip"><input type="radio" name="tool" value="piano">{T("分离钢琴和其他乐器")}</label></div>'
                 f'<div id="semisbox" style="display:none;margin-top:10px"><label class="t">{T("移多少")}</label>'
                 f'<select name="semis"><option value="" selected>{T("请选择升高还是降低、几个半音")}</option>{semis_opts}</select>'
                 f'<div class="hint">{T("一个半音就是钢琴上相邻的两个键。升高 2 个半音：原来 1=C，变成 1=D。伴奏和人声一起升降，速度不变。")}</div>'
                 f'<div id="semiswarn" class="warnbox" style="display:none">{T("<b>还没有选移多少。</b>请在上面的下拉框里选升高还是降低、几个半音。")}</div></div>'
                 '</div>') if SEP_ENABLED else ""
    def lib_opt(kind, x):
        if kind == "s":
            return f'<option value="{html.escape(x[0])}">{html.escape(x[1])}</option>'
        title, ps = pgroups[x]
        ps.sort()
        if len(ps) == 1:                                     # 库里暂时只有一个声部（别的声部还在后台认）：照旧一个选项，名字带声部
            return f'<option value="{html.escape(ps[0][1])}">{html.escape(ps[0][3])}</option>'
        parts_js = json.dumps([[v, T(library.PART_NAMES.get(pp, pp)), T(PART_SUB.get(pp, ""))] for _, v, pp, _ in ps], ensure_ascii=False)
        return (f'<option value="{html.escape(ps[0][1])}" data-parts="{html.escape(parts_js)}">'
                f'{html.escape(T("{t}（{n} 个声部）", t=title, n=len(ps)))}</option>')
    lib_opts = "".join(lib_opt(k, x) for k, x in lib_items)
    lib_box = f"""<div id="libbox" class="sect" style="display:none">
<label class="t">{T("谱库曲子")}</label>
<select name="library_song"><option value="" selected>{T("请选择曲目")}</option>{lib_opts}</select>
<div id="partpick" style="display:none;margin-top:12px" data-auto="{html.escape(T("不确定，让电脑听我的录音判断"))}"
     data-auto-sub="{html.escape(T("先按第一个声部分析；听出来唱的是别的声部，会自动换过来"))}">
<label class="t">{T("你唱哪个声部？")}</label><div class="part-opts"></div><input type="hidden" name="part_auto" value=""></div>
<div id="libwarn" class="warnbox" style="display:none">{T("<b>还没有选曲目。</b>请在上面的下拉框里选一首，再点下面的按钮。谱库里没有的歌，请选“上传谱子”。")}</div></div>""" if songs else ""
    img_box = f"""<div id="imgbox" class="sect">
<label class="t">{T("上传谱子")}</label>
{filebox("score_image", "image/*,.heic,.heif,.pdf,application/pdf", T("点击上传谱子"), icon=ICON_SCORE,
         small=T("截图、手机照片或 PDF · 不超过 {mb} MB · PDF 最多 {pages} 页", mb=MAX_IMAGE_MB, pages=MAX_PDF_PAGES))}
<div class="hint" id="pdfhint" style="display:none">{T("要上传 PDF 文件？")}<a href="#" id="pdflink">{T("点这里选 PDF")}</a></div>
<div id="imgwarn" class="warnbox" style="display:none">{T("<b>还没有选到谱子图片。</b>在微信里，聊天里收到的图片有时选了也传不上来：请先长按那张图片，点“保存到手机”，再点“点击上传谱子”从相册里选；或者点右上角 … 选“在浏览器打开”再传。")}</div>
<div class="hint">{T("用手机拍谱子时，尽量拍正、拍清楚、光线均匀；<b>不要在谱子上画圈、做标记</b>。识谱一般十几秒到两三分钟（多页 PDF 更久），识别完直接开始分析。合唱谱（有 S. A. T. B. 等声部）会先问你唱哪个声部。")}</div></div>""" if ocr_enabled() else ""
    waiting = len(queue_order)
    demos = demo_list()                                      # 首页"听已有的示范"（11-09 你要的，暂时用下拉框）：选了直接进示范页
    # 歌唱示范（11-09 你定的）：先从示范库（做好的示范，和分析用的谱子库不是一个）里选，选了直接进示范页；没有的在下面上传，做好就进库
    demo_pick = (f'<div class="card" id="demolib" style="display:none"><div class="step"><div class="n">2</div><b>{T("从示范库里选")}</b></div>'
                 + ('<select onchange="if (this.value) location.href = \'/job/\' + this.value"><option value="" selected>'
                    + T("请选择曲目") + "</option>"
                    + "".join(f'<option value="{jid}">{html.escape(T("{t}（有原声）", t=name) if rec else name)}</option>' for name, rec, jid in demos)
                    + f'</select><div class="hint">{T("示范库里有 {n} 首，选了就打开。库里没有的歌，在下面上传。", n=len(demos))}</div>'
                    if demos else f'<div class="hint">{T("示范库里还没有歌，在下面上传第一首。")}</div>')
                 + "</div>")
    # 首页原来最上面有"继续练习"（练过的歌，点了去 /job/<ID>/again 再交一段）；10-20 你说删掉：再练一遍就在下面正常上传，
    # 同一个人交同一首歌会自动归进以前的练习记录（auto_join），不靠这张卡片。/job/<ID>/again 留着，旧链接还能用
    plist = []
    cont = (f'<div class="card"><div class="step"><b>{T("继续练习")}</b><span class="hint" style="margin:0 0 0 8px">{T("不用再传谱子，交完会和以前每一次比")}</span></div>'
            '<div class="cont">' + "".join(
                f'<a href="/job/{x}/again"><b>{quote_title(html.escape(t))}</b><span>{T("交过 {n} 次 · 最近 {d}", n=n, d=time.strftime("%m-%d", time.localtime(c)))}</span></a>'
                for x, t, n, c in plist) + '</div></div>') if plist else ""
    hero = f'<h1>{T("视唱练习：音准节奏自动分析")}</h1><p>{T("唱得准不准，一听就知道。上传谱子和录音（清唱或带钢琴伴奏都可以）")}</p>'
    return page(T("视唱"), f"""
<div class="wx" id="wx">{T("你正在微信里打开本页。如果选不到录音或图片文件，请点右上角 <b>…</b> → <b>在浏览器打开</b>。")}</div>
<form method="post" action="/upload" enctype="multipart/form-data" id="mainform" autocomplete="off"><input type="hidden" name="fp">
<div class="tabs" role="tablist">{mode_cards}</div>
<div class="card tabcard">
{mode_hints}
</div>
{demo_pick}
{tool_card}
<div class="card" id="scorecard">
<div class="step"><div class="n">2</div><b id="score-t" data-demo="{T("库里没有？上传这首歌的谱子")}">{T("曲目")}</b></div>
<div class="choices">{choices}</div>
{img_box}
{lib_box}
</div>
<div class="card" id="audiocard">
<div class="step"><div class="n">3</div><b id="audio-t" data-separate="{T("上传要分离的歌")}" data-transpose="{T("上传要移调的歌")}" data-piano="{T("上传要分离的曲子")}" data-demo="{T("上传原唱录音（可选）")}">{T("上传自己录的音频")}</b></div>
{filebox("file", "audio/*,.m4a,.mp3,.wav,.aac,.amr,.3gp,.ogg,.opus,.caf", T("点击上传音频文件"), icon=ICON_MIC,
         small=f'<span id="audio-small" data-separate="{html.escape(T("mp3、m4a、wav 等 · 不超过 {mb} MB · {m} 分钟以内", mb=MAX_MB, m=SEP_ONLY_MAX_SEC // 60))}" '
               f'data-transpose="{html.escape(T("mp3、m4a、wav 等 · 不超过 {mb} MB · {m} 分钟以内", mb=MAX_MB, m=SEP_ONLY_MAX_SEC // 60))}" '
               f'data-piano="{html.escape(T("mp3、m4a、wav 等 · 不超过 {mb} MB · {m} 分钟以内", mb=MAX_MB, m=SEP_ONLY_MAX_SEC // 60))}" '
               f'data-demo="{html.escape(T("原唱的录音（mp3、m4a、wav 等，不超过 {mb} MB），不传就只有 AI 示范", mb=MAX_MB))}">'
               + T("先用手机自带的录音机录好，再选这个文件（网页上不能直接录音）") + "<br>" + T("手机录音 m4a、mp3、amr、wav 等 · 不超过 {mb} MB · 建议 1–2 分钟以内", mb=MAX_MB) + '</span>')}
<div id="sepwarn" class="warnbox" style="display:none">{T("<b>还没有选要处理的歌。</b>请先点上面的框选好音频文件（框会变绿、显示文件名），再点下面的按钮。")}</div>
<div id="audiowarn" class="warnbox" style="display:none">{T("<b>还没有选录音。</b>请先点上面的框选好自己唱的录音（框会变绿、显示文件名），再点“开始分析”。在微信里选不到录音的话，点右上角 … 选“在浏览器打开”再传。只想听电脑按谱子唱，请在第 1 步选“AI 示范”。")}</div>
<details class="howto" id="howto-audio"><summary>{T("怎么录音、怎么上传？")}</summary>
{T(HOWTO_IOS)}
{T(HOWTO_ANDROID)}
</details>
<div id="kindbox">
<div class="step" style="margin-top:14px"><div class="n">4</div><b>{T("这段录音唱的是")}</b><span class="hint" style="margin:0 0 0 8px">{T("可以不选，电脑会自己听出来")}</span></div>
<div class="chips" style="margin:6px 0 2px">
<label class="chip"><input type="radio" name="kind" value="solfege">{T("唱谱（哆来咪）")}</label>
<label class="chip"><input type="radio" name="kind" value="lyrics">{T("唱词（歌词）")}</label></div>
<div class="hint">{T("同一首歌再交（唱谱、唱词都行），会自动和以前每一次比。")}</div>
</div>
</div>
<button type="submit" class="primary" id="go-btn" data-analyze="{T("开始分析")}" data-demo="{T("上传，做成示范")}" data-separate="{T("开始分离")}" data-transpose="{T("开始移调")}" data-piano="{T("开始分离")}">{T("开始分析")}</button>
<div class="privacy">{ICON_LOCK}<div>{T('结果只能通过上传后得到的链接查看。为了把同一个人每次的练习放在一起比，网站会记下设备的一些特征（屏幕、型号、显卡等）和录音里的声音特征，只在本网站里用。这台手机（浏览器）上传过的结果都在 <a href="/me">我的历史</a> 里，录音和分析结果{keep}。', keep=keep_text())}</div></div>
</form>
<div class="foot">{T("当前排队：{n} 个 · 每段录音约需 1–2 分钟", n=waiting)}</div>
{JS_FILE}""", hero=hero)


def file_md5(path):
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def same_upload(sid, md5, score=None, score_hash=None, song=None):
    """这个人以前传过同一个录音文件、对的是同一首歌的谱子吗？是就返回那一次的编号（不再分析一遍）"""
    if not md5 or not history.SID.match(sid or ""):
        return None
    for x in person_jobs(sid):
        try:
            jb = read_job(x)
        except (HTTPException, OSError, ValueError):
            continue
        if jb.get("audio_md5") != md5 or jb.get("status") == "error":
            continue
        if (score and not jb.get("custom_score") and jb.get("score") == score) or \
                (score_hash and jb.get("score_hash") == score_hash) or (song and song_key(jb) == song):
            return x
    return None


_sig_cache = {}


def pitch_sig(jid):
    """测出来的音高数据（pitch.csv）的指纹：同一个录音文件不管怎么转发、重新打包，测出来的都一模一样"""
    p = os.path.join(JOBS, jid, "pitch.csv")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return None
    hit = _sig_cache.get(jid)
    if hit and hit[0] == mt:
        return hit[1]
    v = file_md5(p)
    _sig_cache[jid] = (mt, v)
    return v


def dup_map(jobs):
    """[(编号, job)] → {后传的编号: 先传的那个编号}：同一首歌、音高数据一模一样的，是同一个录音传了几次"""
    first, out = {}, {}
    for j, jb in sorted(jobs, key=lambda t: t[1].get("created", 0)):
        sg = pitch_sig(j) if jb.get("status") == "done" else None
        if not sg:
            continue
        k = (sg, song_key(jb))
        if k in first:
            out[j] = first[k]
        else:
            first[k] = j
    return out


def dup_of_earlier(jid):
    """刚分析完的这一次，是不是这个人以前传过的同一个录音（同一首歌、音高数据一模一样）"""
    job = read_job(jid)
    if not job.get("owner"):
        return None
    jobs = []
    for x in person_jobs(job["owner"]):
        try:
            jobs.append((x, read_job(x)))
        except (HTTPException, OSError, ValueError):
            pass
    if jid not in [x for x, _ in jobs]:
        jobs.append((jid, job))
    return dup_map(jobs).get(jid)


async def save_upload(up, path, max_mb):
    size = 0
    with open(path, "wb") as fh:
        while chunk := await up.read(1 << 20):
            size += len(chunk)
            if size > max_mb << 20:
                return False
            fh.write(chunk)
    return size > 0


def has_audio(path):
    """用 ffprobe 看文件里有没有声音（不认识扩展名的文件，靠这个判断能不能分析）"""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type",
                              "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30)
        return "audio" in out.stdout
    except Exception:                                        # noqa: BLE001
        return True  # ffprobe 出问题时不拦，交给分析程序去报错


try:  # iPhone 照片是 HEIC 格式，需要 pillow-heif
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass


def save_score_upload(raw, d, is_pdf):
    """谱子截图 → score_image.png；PDF → score.pdf + 每页一张预览图 score_page1.png……返回给网页显示的图片名列表"""
    from PIL import Image
    if is_pdf:
        try:
            import pymupdf as fitz  # PyMuPDF 新版的名字
        except ImportError:
            import fitz
        doc = fitz.open(raw)
        if doc.page_count == 0:
            raise HTTPException(400, "PDF 里没有内容")
        if doc.page_count > MAX_PDF_PAGES:
            raise HTTPException(400, T("PDF 超过 {n} 页，请只保留谱子那几页", n=MAX_PDF_PAGES))
        doc.close()
        shutil.copy(raw, os.path.join(d, "score.pdf"))
        sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
        import score_ocr
        names = []
        for n, im in enumerate(score_ocr.load_pages(os.path.join(d, "score.pdf")), 1):
            if im.width > 1600:
                im = im.resize((1600, int(im.height * 1600 / im.width)))
            im.save(os.path.join(d, f"score_page{n}.png"))
            names.append(f"score_page{n}.png")
        return names
    from PIL import ImageOps
    im = Image.open(raw)
    im = ImageOps.exif_transpose(im)  # 手机竖着拍的照片：按照片里记的方向转正（否则识谱程序看到的是横着的谱子）
    im = im.convert("RGB")            # 统一转成 png（顺便去掉照片里的定位等信息）
    if max(im.size) > 4000:
        k = 4000 / max(im.size)
        im = im.resize((int(im.width * k), int(im.height * k)))
    im.save(os.path.join(d, "score_image.png"))
    return ["score_image.png"]


def audio_ext(file):
    """录音的扩展名。有的手机传上来的文件名没有扩展名，或者扩展名不常见：先看文件类型，最后用 ffprobe 检查里面有没有声音"""
    if not file or not file.filename:
        raise HTTPException(400, "请先选择录音文件")
    ext = os.path.splitext(file.filename or "")[1].lower()
    ctype = (file.content_type or "").split(";")[0].strip().lower()
    if ext not in ALLOWED:
        if ctype in AUDIO_TYPES:
            ext = AUDIO_TYPES[ctype]
        elif ctype.startswith(("audio/", "video/")) or not ext or ctype in ("", "application/octet-stream"):
            ext = ".audio"
        else:
            raise HTTPException(400, T("这不像是录音文件（{ext}）。请上传手机录的录音，m4a、mp3、wav 等格式都可以", ext=ext))
    return ext


def probe_seconds(path):
    """音频有多长（秒）；读不出来返回 None"""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30)
        return round(float(out.stdout.strip()), 1)
    except Exception:                                        # noqa: BLE001
        return None


async def upload_separate(request, file, fp, tool="", semis=""):
    """首页选了"分离伴奏和人声"（11-01）：存下音频，交给分离服务。不用谱子、不分析；
    记在"我的历史"另外一块（伴奏分离），不进练习记录，不比"传过没有"（同一首歌可以分好几次）。
    11-09 起这个标签叫"音频工具"：tool=transpose 是歌曲移调（semis：升高为正、降低为负，1–6 个半音），别的都和分离一样"""
    transpose = tool == "transpose"
    piano = tool == "piano"                                  # 分离钢琴和其他乐器（11-09）
    n = 0
    if transpose:
        try:
            n = int(semis)
        except ValueError:
            n = 0
        if not 1 <= abs(n) <= TRANSPOSE_MAX:
            raise HTTPException(400, T("请选择升高还是降低、几个半音（1–{m} 个）", m=TRANSPOSE_MAX))
    elif not SEP_ENABLED:
        raise HTTPException(400, T("分离伴奏和人声的功能暂时没有开放"))
    if file is None or not file.filename:
        raise HTTPException(400, T("请先选择要移调的歌（音频文件）") if transpose else T("请先选择要分离的歌（音频文件）"))
    ext = audio_ext(file)
    jid = uuid.uuid4().hex
    d = os.path.join(JOBS, jid)
    os.makedirs(d)
    try:
        if not await save_upload(file, os.path.join(d, "input" + ext), MAX_MB):
            raise HTTPException(413, T("音频文件是空的，或者超过了 {mb} MB", mb=MAX_MB))
        if not has_audio(os.path.join(d, "input" + ext)):
            raise HTTPException(400, T("这个文件里没有找到声音，请确认上传的是音频文件"))
        sec = probe_seconds(os.path.join(d, "input" + ext))
        if sec and sec > SEP_ONLY_MAX_SEC:
            raise HTTPException(400, T("这段音频有 {m} 分钟，超过了 {n} 分钟。请剪短一些再传", m=int(sec // 60), n=SEP_ONLY_MAX_SEC // 60))
    except HTTPException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    sid = getattr(request.state, "sid", "")
    common = dict(id=jid, created=time.time(), file="input" + ext, orig_name=(file.filename or "")[:80], owner=sid,
                  sep_only=True, score="", audio_sec=sec, audio_md5=file_md5(os.path.join(d, "input" + ext)))
    if transpose:
        common.update(tool="transpose", semis=n)
    elif piano:
        common.update(tool="piano")
    dev = device_of(fp, request.headers.get("user-agent", ""))
    common["device"] = {k: dev[k] for k in DEVICE_KEEP if k in dev}
    note_device(sid, dev, request)
    history.add_sep(DATA, sid, jid)
    write_job(jid, **common)
    submit_sep(jid)
    return RedirectResponse(f"/job/{jid}", status_code=303)


@app.post("/upload")
async def upload(request: Request, file: UploadFile = File(None), score: str = Form(""), library_song: str = Form(""),
                 nickname: str = Form(""), start: str = Form(""), score_image: UploadFile = File(None), part: str = Form(""),
                 kind: str = Form("solfege"), fp: str = Form(""), mode: str = Form(""), part_auto: str = Form(""),
                 tool: str = Form(""), semis: str = Form("")):
    if shutil.disk_usage(DATA).free < MIN_FREE_GB * 1e9:
        raise HTTPException(503, "服务器的存储空间不够了，暂时不能上传。请告诉管理员。")
    if len(queue_order) + len(ocr_waiting) >= QUEUE_MAX:
        raise HTTPException(503, "现在用的人太多，请过几分钟再试。")
    # 首页第 1 步"要做什么"（11-01）：separate = 分离伴奏和人声，demo = AI 示范（传了录音也不用），analyze = 分析（要有录音）。
    # 没有 mode 的（11-01 以前打开、还没刷新的首页）照旧：没传录音就是 AI 示范。score == "__separate__" 是 11-01 当天第三张卡片的写法
    if mode == "separate" or score == "__separate__":
        return await upload_separate(request, file, fp, tool, semis)
    demo_rec = mode == "demo" and file is not None and bool(file.filename)   # AI 示范也可以带原声（11-09）：对上谱子跟着走，不打分
    if mode == "demo" and not demo_rec:
        file = None
    elif mode == "analyze" and (file is None or not file.filename):
        raise HTTPException(400, T("还没有收到录音。要分析唱得准不准，请上传自己唱的录音；只想听电脑按谱子唱，请在第 1 步选“AI 示范”。"))
    # 只传谱子、不传录音（10-20；11-01 起首页选"AI 示范"）：不分析，电脑按谱子唱给你听（AI 示范，可以下载）。不算练习，不进"我的历史"
    has_file = not (file is None or not file.filename)
    score_only = not has_file or demo_rec
    ext = audio_ext(file) if has_file else ""
    if score == "__library__":  # 选了"选择谱库曲子"：曲子在下拉框里（默认是空的"请选择曲目"）
        score = library_song
        if not score:
            raise HTTPException(400, "还没有选曲目：请在“选择谱库曲子”下面的下拉框里选一首；谱库里没有的歌，请选“上传谱子”。")
    use_image = score == "__image__"
    if use_image:
        if not ocr_enabled():
            raise HTTPException(400, "识谱功能暂时没有开放，请从谱子库里选曲目")
        if score_image is None or not score_image.filename:
            raise HTTPException(400, "没有收到谱子图片。在微信里，聊天里收到的图片有时选了也传不上来：请先长按那张图片，点“保存到手机”，再点“点击上传谱子”从相册里选；或者点右上角 … 选“在浏览器打开”再传。")
        img_ext = os.path.splitext(score_image.filename)[1].lower()
        img_type = (score_image.content_type or "").split(";")[0].strip().lower()
        if img_ext not in IMAGE_ALLOWED:
            if img_type in IMAGE_TYPES:
                img_ext = IMAGE_TYPES[img_type]
            elif not img_type.startswith("image/"):
                raise HTTPException(400, "谱子请用图片（截图、照片）或 PDF")
        if part not in dict(PARTS):
            part = ""
    elif not score:
        raise HTTPException(400, "请上传谱子（或者选择谱子库里的曲目）和你唱的录音；只想听电脑按谱子唱，只上传谱子也可以")
    elif score not in dict(score_list()):
        raise HTTPException(400, "没有这个曲目")
    kind = kind if kind in ("solfege", "lyrics") else ""   # 唱谱还是唱词：人可以不选（kind_user 空着），分析时电脑听（kind_detect_job）
    try:
        start_v = float(start) if start.strip() else None
    except ValueError:
        raise HTTPException(400, "开始时间要填数字")
    jid = uuid.uuid4().hex
    d = os.path.join(JOBS, jid)
    os.makedirs(d)
    try:
        if has_file:
            if not await save_upload(file, os.path.join(d, "input" + ext), MAX_MB):
                raise HTTPException(413, T("录音文件是空的，或者超过了 {mb} MB", mb=MAX_MB))
            if not has_audio(os.path.join(d, "input" + ext)):
                raise HTTPException(400, "这个文件里没有找到声音，请确认上传的是录音文件")
        if use_image:
            raw = os.path.join(d, "upload_image")            # 原文件留着（12-15 你要的），查"传上来的到底是什么"用；PDF 另存了 score.pdf，不用留两份。
                                                             # 照片里可能有拍摄地点，不给下载：没有扩展名，job_file 不会给
            if not await save_upload(score_image, raw, MAX_IMAGE_MB):
                raise HTTPException(413, T("谱子文件是空的，或者超过了 {mb} MB", mb=MAX_IMAGE_MB))
            with open(raw, "rb") as fh:
                is_pdf = img_ext == ".pdf" or fh.read(5) == b"%PDF-"
            digest = library.file_hash(raw)
            try:
                pages = save_score_upload(raw, d, is_pdf)
            except HTTPException:
                raise
            except Exception:                                # noqa: BLE001
                raise HTTPException(400, "谱子文件打不开，请换一个文件")
            if is_pdf:
                os.remove(raw)
            if not library.cache_get(DATA, digest, "") and not take_ocr_quota():
                raise HTTPException(429, T("今天的识谱次数（{n} 次）已经用完了，请明天再试，或者从谱子库里选曲目", n=OCR_DAILY_LIMIT))
    except HTTPException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    sid = getattr(request.state, "sid", "")
    md5 = file_md5(os.path.join(d, "input" + ext)) if has_file else None
    prev = None if score_only else same_upload(sid, md5, score=None if use_image else score, score_hash=digest if use_image else None)
    if prev:                                                 # 同一个录音文件传过了（10-19：有人早上在微信、晚上在浏览器各传了一次）
        shutil.rmtree(d, ignore_errors=True)
        return RedirectResponse(f"/job/{prev}?dup=1", status_code=303)
    common = dict(id=jid, created=time.time(), file="input" + ext if has_file else None,
                  orig_name=(file.filename or "")[:80] if has_file else "",
                  nickname=nickname.strip()[:20], start=start_v, owner=sid, kind=kind, kind_user=kind, audio_md5=md5)
    if score_only:
        common["score_only"] = True
    if demo_rec:
        common["demo_rec"] = True
    dev = device_of(fp, request.headers.get("user-agent", ""))
    common["device"] = {k: dev[k] for k in DEVICE_KEEP if k in dev}
    note_device(sid, dev, request)
    if score_only:                                           # 只有谱子的不算练习：记在"我的历史"另外一块（AI 示范），不进练习记录
        history.add_demo(DATA, sid, jid)
    else:
        history.add(DATA, sid, jid)
    if use_image:
        write_job(jid, status="ocr", score="", custom_score=True, part=part, pages=pages, score_hash=digest,
                  score_src="score.pdf" if is_pdf else "score_image.png", score_name=(score_image.filename or "")[:80], **common)
        submit_ocr(jid)
    else:
        # 谱子库的合唱谱、选了"不确定，让电脑听我的录音判断"（11-03）：先按这个声部分析，第一遍测完音高就各声部都对一下，明显像别的声部就换（run_job）
        auto = part_auto == "1" and not score_only and score in library.part_info(DATA)
        write_job(jid, score=score, **common, **({"part_auto": True} if auto else {}))
        enqueue(jid)
    return RedirectResponse(f"/job/{jid}", status_code=303)


AUDIO_ACCEPT = "audio/*,.m4a,.mp3,.wav,.aac,.amr,.3gp,.ogg,.opus,.caf"


@app.post("/job/{jid}/add")
async def job_add(jid: str, request: Request, file: UploadFile = File(None), kind: str = Form(""), fp: str = Form("")):
    """结果页上再交一段同一首歌的录音（再唱一遍唱谱，或者唱词）：谱子照这次的，分析完加进这首歌的练习记录（每次都留着）"""
    bd = job_dir(jid)
    base = read_job(jid)
    if base.get("status") != "done":
        raise HTTPException(409, "这次还没有分析完，请分析完再交")
    sp = score_path(jid, base)
    if not sp or not os.path.exists(sp):
        raise HTTPException(400, "这次没有谱子，不能再交；请回首页上传")
    if shutil.disk_usage(DATA).free < MIN_FREE_GB * 1e9:
        raise HTTPException(503, "服务器的存储空间不够了，暂时不能上传。请告诉管理员。")
    if len(queue_order) + len(ocr_waiting) >= QUEUE_MAX:
        raise HTTPException(503, "现在用的人太多，请过几分钟再试。")
    ext = audio_ext(file)
    kind = kind if kind in ("solfege", "lyrics") else ""   # 可以不选：分析时电脑听（kind_detect_job）
    nid = uuid.uuid4().hex
    d = os.path.join(JOBS, nid)
    os.makedirs(d)
    try:
        if not await save_upload(file, os.path.join(d, "input" + ext), MAX_MB):
            raise HTTPException(413, T("录音文件是空的，或者超过了 {mb} MB", mb=MAX_MB))
        if not has_audio(os.path.join(d, "input" + ext)):
            raise HTTPException(400, "这个文件里没有找到声音，请确认上传的是录音文件")
    except HTTPException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    sid = getattr(request.state, "sid", "")
    md5 = file_md5(os.path.join(d, "input" + ext))
    prev = same_upload(sid, md5, song=song_key(base)) or (jid if base.get("audio_md5") == md5 else None)
    if prev:
        shutil.rmtree(d, ignore_errors=True)
        return RedirectResponse(f"/job/{prev}?dup=1", status_code=303)
    fields = dict(id=nid, created=time.time(), file="input" + ext, orig_name=(file.filename or "")[:80], audio_md5=md5,
                  nickname=base.get("nickname", ""), start=None, owner=sid, kind=kind, kind_user=kind, join_to=jid, added_from=jid,
                  part=base.get("part") or "")
    dev = device_of(fp, request.headers.get("user-agent", ""))
    fields["device"] = {k: dev[k] for k in DEVICE_KEEP if k in dev}
    note_device(sid, dev, request)
    if base.get("custom_score"):                             # 识谱来的（或改过的）：整首谱子照搬（这次只唱了一部分时，用整首重新判断）
        for f in set((base.get("pages") or []) + [base.get("score_src") or ""]):
            if f and re.fullmatch(r"[\w.\-]+", f) and os.path.exists(os.path.join(bd, f)):
                shutil.copy(os.path.join(bd, f), os.path.join(d, f))
        text = None
        if base.get("visual"):
            sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
            import score_ocr  # noqa: E402
            text = score_ocr.visual_to_score(base.get("title") or "", base.get("key") or "C", float(base.get("beats_per_bar") or 4),
                                             int(base.get("tempo") or 0), base["visual"])[0]
        with open(os.path.join(d, "score.txt"), "w", encoding="utf-8") as fh:
            fh.write(text or open(sp, encoding="utf-8").read())
        fields.update(custom_score=True, score="", score_title=song_name(base), confirmed=time.time(),
                      **{k: base.get(k) for k in ("pages", "score_hash", "score_src", "visual", "title", "key", "beats_per_bar", "tempo")})
    else:
        fields.update(score=base.get("score"))
    write_job(nid, **fields)
    history.add(DATA, sid, nid)
    enqueue(nid)
    return RedirectResponse(f"/job/{nid}", status_code=303)


# 结果页最底下"回首页"：是离开这一页，不是在本页做事，所以做成导航：细分隔线下面居中一个浅灰圆角长条，左边深灰圆形徽标里一个粗的向左箭头，右边"再练一遍，或者换一首歌？"和"回首页，上传新的录音"，和所有按钮都不一样
def home_link(small="再练一遍，或者换一首歌？", big="回首页，上传新的录音"):
    return ('<div class="home-nav"><a class="home-link" href="/"><span class="home-ic"><svg viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<path d="M19 12H5"/><path d="M11 6l-6 6 6 6"/></svg></span>'
            f'<span class="home-t"><small>{T(small)}</small><b>{T(big)}</b></span></a></div>')


def add_card(jid, job):
    """同一首歌再交一段，不用再传谱子（首页"继续练习"点进来的 /job/<ID>/again）。唱谱还是唱词可以选、也可以不选（不选就由电脑听：kind_detect_job）"""
    song = html.escape(song_name(job))
    chips = "".join(f'<label class="chip"><input type="radio" name="kind" value="{k}">{T(t)}</label>'
                    for k, t in (("solfege", "唱谱（哆来咪）"), ("lyrics", "唱词（歌词）")))
    return (f'<div class="card" id="add"><h2>{T("同一首歌再交一段录音")}</h2>'
            f'<p class="hint" style="margin-top:0">{T("再唱一遍{song}，不用再传谱子。每次都会留着，交完会有一份和前面每一次比的结果。", song=quote_title(song))}</p>'
            f'<form method="post" action="/job/{jid}/add" enctype="multipart/form-data"><input type="hidden" name="fp">'
            f'<div class="fbq" style="margin:4px 0 6px">{T("这段录音唱的是")}<span class="hint" style="margin:0 0 0 8px">{T("可以不选，电脑会自己听出来")}</span></div>'
            f'<div class="chips" style="margin:0 0 10px">{chips}</div>'
            + filebox("file", AUDIO_ACCEPT, T("点击上传{song}的音频文件", song=quote_title(song)), required=True, icon=ICON_MIC, small=T("先用手机自带的录音机录好，再选这个文件（网页上不能直接录音）") + "<br>" + T("不超过 {mb} MB", mb=MAX_MB))
            + f'<button type="submit" class="btn" style="margin-top:10px">{T("上传并分析")}</button></form></div>')


@app.get("/job/{jid}/again", response_class=HTMLResponse)
def job_again(jid: str):
    """首页"继续练习"点进来：只有一张"再交一段"的卡片，谱子用上一次的（改过的谱子、选的声部都照旧）"""
    job_dir(jid)
    job = read_job(jid)
    if job.get("status") != "done" or not score_path(jid, job):
        return RedirectResponse(f"/job/{jid}", status_code=303)
    back = f'<p class="hint" style="margin:0 0 12px"><a href="/job/{jid}">{T("看上一次的结果")}</a></p>'
    return page(T("继续练习{song}", song=quote_title(song_name(job))), back + add_card(jid, job) + JS_FILE
                + home_link("想换一首歌？", "回首页，上传别的歌"))


def view_tabs(jid, job, view):
    """第 k 次交的（k ≥ 2）才有：两个标签"这一次的结果 | 和以前比（和前 k−1 次）"。第一次交的那一页只有单独报告"""
    ids = [x for x, _ in group_members(jid, job)]
    k = ids.index(jid) + 1
    if k == 1:
        return ""
    t1 = T("这一次的结果")
    t2 = T("和以前比<i>和前 {n} 次</i>", n=k - 1)
    a = f'<span class="on">{t1}</span>' if view != "cmp" else f'<a href="/job/{jid}">{t1}</a>'
    b = f'<span class="on">{t2}</span>' if view == "cmp" else f'<a href="/job/{jid}?v=cmp">{t2}</a>'
    return f'<nav class="ftabs">{a}{b}</nav>'


def compare_view(jid, job):
    """"和以前比"标签：这一次（第 k 次）和前面 k−1 次比——交的时候写好、以后不改。
    表格列出第 1 到第 k 次（点"第几次"看那次的单独结果），趋势、本机大模型写的点评、建议"""
    import summary
    e = html.escape
    members = [(x, j) for x, j in group_members(jid, job) if x == jid or j.get("created", 0) < job.get("created", 0)]
    rows = attempt_rows(members)
    cur = next(r for r in rows if r["jid"] == jid)
    done = [r for r in rows if r.get("pct") is not None]
    prev = [r for r in done if r["jid"] != jid]
    head = (f'<p class="hint" style="margin:-4px 0 8px">{T("这是这首歌的第 {n} 次（{kind}），下面是和前面 {m} 次比的结果。之前的报告（点开是新窗口）：", n=cur["n"], kind=T(cur["kind"]), m=cur["n"] - 1)}</p>')
    chips = ""
    for r in rows:                                           # 最上面：之前每一次的报告，点开在新窗口
        if r["jid"] == jid:
            continue
        extra = ((T("唱准 {a} 分", a=r["zhun"]) if r.get("zhun") is not None else f'{r["pct"]}%') if r.get("pct") is not None
                 else (T("谱子可能选错，没打分") if r.get("doubt") else T("没有成功") if r["status"] == "error" else T("还在分析")))
        chips += (f'<a href="/job/{r["jid"]}" target="_blank" rel="noopener"><b>{T("第 {n} 次", n=r["n"])}</b>'
                  f'<span>{r["when"]} · {T(r["kind"])} · {extra}</span></a>')
    head += f'<div class="cont prevs">{chips}</div>'
    pr = summary.load_progress(os.path.join(JOBS, jid, "progress.json"))
    if pr and pr.get("this") != jid:
        pr = None
    pending_pr = False
    if pr and i18n.is_en():                                  # 英文：用翻好的 progress_en.json（没有就先用中文，后台去翻，见 ai_en.py）
        import ai_en
        pr_en = ai_en.progress_en(os.path.join(JOBS, jid), pr)
        pending_pr = not pr_en                               # 还没翻好：下面说一声（10-23）
        pr = pr_en or pr
    body = ""
    if pr:
        if pending_pr:
            body += f'<p class="hint">{T("这段点评的英文版正在准备，过一会儿刷新就是英文。")}</p>'
        body += f'<p class="pverdict">{e(pr.get("verdict", ""))}</p>'
        if pr.get("trend"):
            body += f'<p style="margin:0 0 6px;color:var(--ink2)">{e(pr["trend"])}</p>'
        for k, t, cls in (("better", "这一次比上一次好的地方", "pg"), ("still", "一直没改好的", "pb"),
                          ("again", "以前改好过、这一次又犯的", "pa"), ("new", "这一次新出现的问题", "pi")):
            if pr.get(k):
                body += f'<h3 class="{cls}">{T(t)}</h3><ul>' + "".join(f"<li>{e(x)}</li>" for x in pr[k]) + "</ul>"
    elif prev and cur.get("pct") is not None:                # 大模型还没写好（或没写成）：先给出数字的变化
        p0 = prev[-1]
        if cur.get("zhun") is not None and p0.get("zhun") is not None:   # 10-28 起看唱准的分数
            a, b, say = p0["zhun"], cur["zhun"], T("唱准：第 {n} 次 {a} 分 → 这一次 {b} 分", n=p0["n"], a=p0["zhun"], b=cur["zhun"])
        else:
            a, b, say = p0["pct"], cur["pct"], T("唱准的音：第 {n} 次 {a}% → 这一次 {b}%", n=p0["n"], a=p0["pct"], b=cur["pct"])
        body += (f'<p class="pverdict">{say}'
                 + (T("，进步了") if b > a else T("，差不多") if b == a else T("，比上一次少了一些")) + T("。") + '</p>')
    if cur.get("pct") is not None:
        ok = summary.ready(cur)
        advice = (pr or {}).get("advice") or (T("可以交给老师了。") if ok else "")
        if advice:
            body += f'<div class="next{" ready" if ok else ""}"><b>{T("建议")}</b>{e(advice)}</div>'
    cell_tune = lambda r: (T("{v} 分", v=r["wen"]) if r.get("wen") is not None else          # 唱稳的分数（10-28）
                           T("调很稳") if r.get("tune_ok") else (T(r.get("tune")) if r.get("tune") else "—"))
    cell_zhun = lambda r: T("{v} 分", v=r["zhun"]) if r.get("zhun") is not None else f'{r["pct"]}%'
    trs = ""
    for r in rows:
        num = T("第 {n} 次（这一次）", n=r["n"]) if r["jid"] == jid else f'<a href="/job/{r["jid"]}" target="_blank" rel="noopener">{T("第 {n} 次", n=r["n"])}</a>'
        if r.get("pct") is None:
            vals = f'<td colspan="4">{T("谱子可能选错，没打分") if r.get("doubt") else T("分析没有成功") if r["status"] == "error" else T("还在分析")}</td>'
        else:
            vals = (f'<td><b>{cell_zhun(r)}</b></td><td>{e(cell_tune(r))}</td><td>{r.get("speed") or "—"}</td>'
                    f'<td>{T("{n} 个", n=len(r.get("wrong") or []))}</td>')
        trs += f'<tr class="{"cur" if r["jid"] == jid else ""}"><td>{num}</td><td>{r["when"]}</td><td>{T(r["kind"])}</td>{vals}</tr>'
    table = (f'<h3 class="pb">{T("每一次")}</h3><div class="tbl-wrap"><table class="hist prog"><tr><th>{T("次")}</th><th>{T("时间")}</th><th>{T("谱/词")}</th><th>{T("唱准")}</th>'
             f'<th>{T("唱稳")}</th><th>{T("速度（拍/分）")}</th><th>{T("明显唱错")}</th></tr>{trs}</table></div>'
             f'<p class="hint">{T("蓝底的是这一次；点“第几次”在新窗口看那一次的结果。")}</p>')
    scored = all(r.get("zhun") is not None for r in done)    # 都有唱准的分数就画分数（10-28），不然还画唱准的比例
    trend = history.trend_svg([(r["created"], r["zhun"] if scored else r["pct"]) for r in done], unit="" if scored else "%") if len(done) >= 2 else ""
    links = f'<p class="hint"><a href="/compare?a={prev[-1]["jid"]}&b={jid}">{T("这一次和上一次逐小节对比")}</a></p>' if prev else ""
    return (f'<div class="card ov pair" id="progress"><h2>{T("和以前比")}</h2>{head}{body}{table}'
            + (f'<div style="margin-top:10px">{trend}</div>' if trend else "") + links + '</div>')


def md_html(path):
    if not os.path.exists(path):
        return ""
    text = open(path, encoding="utf-8").read()
    text = text.replace("你唱的", "所唱的")
    text = re.sub(r"^# .*\n", "", text, count=1)                       # 去掉报告自己的大标题
    text = re.sub(r"## 图\n.*", "", text, flags=re.S)                  # 图单独显示
    return markdown.markdown(text, extensions=["tables"])


KEYS = ["C", "C#", "Db", "D", "Eb", "E", "F", "F#", "Gb", "G", "Ab", "A", "Bb", "B"]


def key_label(k):
    return "1=" + (("♭" + k[0]) if k.endswith("b") else ("♯" + k[0]) if k.endswith("#") else k)


HELP = """<table class="help"><tr><th>谱上看到的</th><th>这样写</th><th>例子</th></tr>
<tr><td>数字 1–7；休止符 0</td><td>直接写数字</td><td><code>5</code>、<code>0</code></td></tr>
<tr><td>数字下面的点（低音）</td><td>数字后面加 <code>_</code>，两个点加 <code>__</code></td><td><code>5_</code></td></tr>
<tr><td>数字上面的点（高音）</td><td>数字后面加 <code>'</code></td><td><code>1'</code></td></tr>
<tr><td>数字下面的横线</td><td>一条写 <code>/1</code>，两条写 <code>/2</code></td><td><code>6/1</code>、<code>5_/2</code></td></tr>
<tr><td>数字右边的附点 ·</td><td>最后加 <code>.</code></td><td><code>1.</code>、<code>6/1.</code></td></tr>
<tr><td>数字后面的横杠 –</td><td>单独写 <code>-</code>（用空格隔开）</td><td><code>6 - - -</code></td></tr>
<tr><td>升号、降号</td><td>写在数字前面</td><td><code>#4</code>、<code>b7</code></td></tr>
<tr><td>连着两个相同数字的圆弧（延音线）</td><td>前一个音后面加 <code>~</code></td><td><code>5~ 5/1</code></td></tr>
<tr><td>反复记号</td><td>小节开头写 <code>|:</code>，小节末尾写 <code>:|</code></td><td><code>|: 1 2 3 4 :|</code></td></tr>
</table>
<div class="hint">每一行写一个小节；空行和 <code>//</code> 开头的行（如"// 第2页"）不算。连着不同数字的圆弧（圆滑线）、歌词都不用写。</div>"""


PART_LABEL = {"S": "女高音", "A": "女低音", "T": "男高音", "B": "男低音", "V1": "第一声部", "V2": "第二声部", "V3": "第三声部"}


def analysis_note(jid, job):
    """分析中页面上"大约要多久"（10-27：以前一律写"1 分钟左右"，有伴奏、长录音要几分钟）。
    按已有结果实测：清唱约 10 秒 + 录音长度 × 0.85（个别慢一倍）；有伴奏约 30 秒 + 录音长度 × 1.05（还没分开人声和伴奏时按清唱估）"""
    try:
        sec = audio_seconds(jid, job)
    except Exception:                                        # noqa: BLE001
        sec = None
    if not sec:
        return T("分析一般需要 1 分钟左右，完成后自动显示结果。")
    acc = bool(job.get("has_accomp"))
    est = (30 + 1.05 * sec) if acc else (10 + 0.85 * sec)
    how = T("不到 1 分钟") if est < 50 else T("大约 1 分钟") if est < 80 else T("大约 {n} 分钟", n=max(2, round(est / 60)))
    return (T("这段录音 {m} 分 {s} 秒，分析{how}", m=int(sec) // 60, s=f"{int(sec) % 60:02d}", how=how)
            + (T("（有伴奏：要先把人声和伴奏分开，久一些）") if acc else "") + T("，完成后自动显示结果。"))


def audio_seconds(jid, job):
    """录音有多长（秒）；读不出来返回 None。结果记在 job 里"""
    if job.get("audio_sec"):
        return job["audio_sec"]
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                              os.path.join(JOBS, jid, job["file"])], capture_output=True, text=True, timeout=30)
        sec = round(float(out.stdout.strip()), 1)
    except Exception:                                        # noqa: BLE001
        return None
    write_job(jid, audio_sec=sec)
    return sec


def bar_blocks(visual):
    """每个小节一块：小节那一行连同它下面的 // 歌词行。判断唱了哪几小节后要重写谱子，用这个，歌词才不会丢
    （10-20 以前用 bar_lines，重写后的谱子没有歌词）"""
    out = []
    for line in (visual or "").splitlines():
        if not line.strip():
            continue
        if line.strip().startswith("//"):
            if out:
                out[-1] += "\n" + line
            continue
        out.append(line)
    return out


def bar_lines(visual):
    """核对页文本里的小节（去掉空行和 // 说明行）"""
    return [l for l in (visual or "").splitlines() if l.strip() and not l.strip().startswith("//")]


def page_imgs(jid, job):
    names = job.get("pages") or ["score_image.png"]
    return "".join(f'<img src="/job/{jid}/file/{n}" alt="{T("谱子第{i}页", i=i)}" loading="lazy">' for i, n in enumerate(names, 1))


def confirm_page(jid, job, form=None, problems=None, beats=None):
    f = form or job
    title = f.get("title") or ""
    key = f.get("key") or "C"
    bpb = float(f.get("beats_per_bar") or 4)
    tempo = f.get("tempo") or 0
    visual = f.get("visual") or ""
    key_opts = "".join(f'<option value="{k}"{" selected" if k == key else ""}>{key_label(k)}</option>' for k in KEYS)
    bpb_opts = "".join(f'<option value="{b}"{" selected" if float(b) == bpb else ""}>{b}/{8 if b in ("6", "9", "12") else 4}</option>'
                       for b in ("2", "3", "4", "6", "9", "12"))
    notes = []
    if job.get("ocr_error") and form is None:
        notes.append('<div class="warnbox">自动识谱没有成功，请照着截图自己填写，或者回首页从谱子库里选曲目。</div>')
    elif form is None:
        secs = job.get("ocr_seconds")
        why = f"这次{job['confirm_reason']}，所以" if job.get("confirm_reason") else ""
        notes.append(f'<div class="notice">自动识谱完成{f"（用时 {secs} 秒）" if secs else ""}。{why}'
                     '<b>请对照截图检查一下</b>，有错就直接改，然后点"确认，开始分析"。</div>')
        if job.get("ocr_problems"):
            notes.append('<div class="warnbox"><b>识谱时发现这些地方可能有问题，请重点看：</b><br>'
                         + "<br>".join(html.escape(p) for p in job["ocr_problems"][:12]) + "</div>")
    if problems:
        notes.append('<div class="warnbox"><b>检查发现：</b><br>' + "<br>".join(html.escape(p) for p in problems[:20])
                     + '<br>改好后再点"检查"；如果确定没问题（比如这首歌就是这样），也可以直接点"确认，开始分析"。</div>')
    elif beats is not None:
        notes.append(f'<div class="notice ok">检查通过：共 {len(beats)} 个小节，每小节的拍数都对。</div>')
    if beats:
        notes.append('<div class="bars">' + "".join(
            f'<span class="{"ok" if ok else "err"}">第{i}小节 {tot:g}拍{"" if ok else " ✗"}</span>' for i, tot, ok in beats) + "</div>")
    n_lines = max(10, min(40, visual.count("\n") + 3))
    # 只唱了一部分？按录音长度和谱上的速度估算大约能唱几个小节
    n_bars = len(bar_lines(visual))
    sec = audio_seconds(jid, job)
    bar_from, bar_to = f.get("bar_from") or "", f.get("bar_to") or ""
    range_hint = "不填就是整首。"
    try:
        tempo_f = float(tempo or 0)
    except ValueError:
        tempo_f = 0
    if sec and tempo_f > 0 and n_bars:
        est = sec * tempo_f / 60 / (bpb / 2 if bpb in (6, 9, 12) else bpb)
        range_hint = f"录音长 {sec:g} 秒；按谱上的速度（{tempo_f:g} 拍/分）大约能唱 {est:.0f} 个小节，谱子共 {n_bars} 个小节。"
        if est < 0.8 * n_bars and form is None and not job.get("bar_to"):
            bar_from, bar_to = 1, min(n_bars, max(1, round(est)))
            range_hint += ("<b>看起来只唱了一部分，已按估算预填，请改成实际唱的范围</b>"
                           "（录音前面有说话、前奏的，可以在上传时填“从第几秒开始”）。")
        else:
            range_hint += "如果只唱了一部分，请填写唱的范围；不填就是整首。"
    body = f"""<h1>核对谱子</h1><div class="sub">文件：{html.escape(job.get('orig_name', ''))}　|　上传于 {time.strftime('%Y-%m-%d %H:%M', time.localtime(job['created']))}</div>
<div class="notice" style="margin-top:10px">请收藏或复制本页链接。确认谱子之前录音会暂存，{CONFIRM_DAYS} 天内不确认就自动删除。</div>
<div class="card"><h2>谱子{"（" + PART_LABEL.get(job.get("part") or "", "") + "）" if job.get("part") else ""}</h2>{page_imgs(jid, job)}</div>
<div class="card"><h2>识别结果</h2>{"".join(notes)}
<form method="post" action="/job/{jid}/confirm">
<div class="row2"><div><label class="t">曲名</label><input type="text" name="title" maxlength="40" value="{html.escape(str(title))}"></div>
<div><label class="t">调号</label><select name="key">{key_opts}</select></div>
<div><label class="t">拍号（每小节几拍）</label><select name="beats_per_bar">{bpb_opts}</select></div>
<div><label class="t">速度（拍/分，没标就填 0）</label><input type="number" name="tempo" min="0" max="300" value="{html.escape(str(tempo))}"></div></div>
<label class="t">录音唱的是第几小节到第几小节</label>
<div class="row2"><div><input type="number" name="bar_from" min="1" placeholder="从第几小节" value="{html.escape(str(bar_from))}"></div>
<div><input type="number" name="bar_to" min="1" placeholder="到第几小节" value="{html.escape(str(bar_to))}"></div></div>
<div class="hint">{range_hint}小节按下面的顺序数（不算空行和 // 开头的行），和“检查”列出的小节编号一致。</div>
<label class="t">音符（每行一个小节）</label>
<textarea name="visual" rows="{n_lines}" spellcheck="false">{html.escape(visual)}</textarea>
<p><button type="submit" name="action" value="check" class="gray">检查</button>
<button type="submit" name="action" value="go">确认，开始分析</button></p>
</form>
<h3>写法说明</h3>{HELP}</div>
"""
    return page("核对谱子", body)


@app.post("/job/{jid}/confirm", response_class=HTMLResponse)
def job_confirm(jid: str, title: str = Form(""), key: str = Form("C"), beats_per_bar: str = Form("4"),
                tempo: str = Form("0"), visual: str = Form(""), action: str = Form("check"),
                bar_from: str = Form(""), bar_to: str = Form("")):
    job = read_job(jid)
    d = job_dir(jid)
    if job.get("status") != "confirm":
        return RedirectResponse(f"/job/{jid}", status_code=303)
    if key not in KEYS:
        key = "C"
    try:
        bpb = float(beats_per_bar)
    except ValueError:
        bpb = 4.0
    try:
        tempo_v = max(0, min(300, int(float(tempo or 0))))
    except ValueError:
        tempo_v = 0
    visual = visual.replace("\r\n", "\n")[:20000]
    title = title.strip()[:40]
    sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
    import score_ocr  # noqa: E402
    score_text, problems, beats = score_ocr.visual_to_score(title, key, bpb, tempo_v, visual)
    n_bars = len(bar_lines(visual))

    def as_bar(v, default):
        try:
            return max(1, min(n_bars, int(float(v))))
        except (TypeError, ValueError):
            return default
    b_from, b_to = as_bar(bar_from, 1), as_bar(bar_to, n_bars)
    if b_from > b_to:
        b_from, b_to = b_to, b_from
    partial = bool(n_bars) and (b_from > 1 or b_to < n_bars)
    if partial:  # 只分析唱的那一段：整首照留，别的小节当"不唱"（小节号和整首一样，结果页标"这次没唱"，10-28；以前剪成这几小节、从 1 重新数）
        import sung_range
        score_text, _, _ = score_ocr.visual_to_score(title, key, bpb, tempo_v,
                                                     "\n".join(sung_range.mute_outside(bar_blocks(visual), b_from, b_to)))
    form = dict(title=title, key=key, beats_per_bar=bpb, tempo=tempo_v, visual=visual,
                bar_from=b_from if partial else "", bar_to=b_to if partial else "")
    write_job(jid, **form)  # 保存修改，刷新页面也不丢
    fatal = [p for p in problems if p.startswith(("格式错误", "没有任何小节"))]
    if action != "go" or fatal:
        return confirm_page(jid, read_job(jid), form, problems, beats)
    with open(os.path.join(d, "score.txt"), "w", encoding="utf-8") as fh:
        fh.write(score_text)
    write_job(jid, score_title=(title or "未命名") + (f"（第{b_from}–{b_to}小节）" if partial else ""),
              confirmed=time.time())
    enqueue(jid)
    return RedirectResponse(f"/job/{jid}", status_code=303)


OCR_PHASES = {"layout": (0.00, 0.15, "正在找出谱子里的每一行"), "rows": (0.15, 0.55, "正在逐行识别音符"),
              "review": (0.55, 0.70, "正在用第二个模型复核没把握的行"), "think": (0.70, 0.99, "正在仔细重认难认的行")}   # 说明文字用时经 T 翻
OCR_EXPECT = {"layout": 15, "rows": 20, "review": 20, "think": 120}   # 每个阶段大约要多少秒


def elapsed(sec):
    sec = int(sec)
    return T("已用 {m} 分 {s} 秒", m=sec // 60, s=f"{sec % 60:02d}") if sec >= 60 else T("已用 {s} 秒", s=sec)


def progress_of(jid, job):
    """返回 (百分比 0–100, 说明文字)。分析：按分析程序输出的 [k/5] 步骤；识谱：按页和阶段，阶段内按时间慢慢往前走"""
    st = job.get("status")
    now = time.time()
    if job.get("sep_only") and st in ("queued", "running"):  # 只分离伴奏和人声：在分离服务的队里，不在分析的队里
        return sep_progress(jid, job)
    if st == "queued":
        pos = queue_order.index(jid) + 1 if jid in queue_order else 1
        return 2, T("排队中，前面还有 {n} 个", n=max(pos - 1, 0))
    if st == "running":
        if job.get("stage") == "sep":
            return 8, T("正在把人声和伴奏分开（有伴奏的录音才需要）")
        if job.get("stage") == "rhythm":
            return 92, T("正在分析速度和节奏")
        if job.get("stage") == "summary":
            return 96, T("正在写总体评价")
        k, txt = 0, "正在读取录音"
        try:
            log = open(os.path.join(JOBS, jid, "log.txt"), encoding="utf-8", errors="replace").read()
            if "只拿这几个小节重新分析" in log:              # 只唱了一部分，正在重新分析：进度接着往前走，不要退回去
                found = re.findall(r"\[(\d)/5\]", log.split("只拿这几个小节重新分析")[-1])
                n = int(found[-1]) if found else 0
                return 60 + 6 * n, T("只唱了前面一部分，正在按唱的小节重新分析")
            if "一遍一遍地重新分析" in log:                  # 整首唱了几遍（10-27），正在一遍一遍地重新分析
                found = re.findall(r"\[(\d)/5\]", log.split("一遍一遍地重新分析")[-1])
                n = int(found[-1]) if found else 0
                return 60 + 6 * n, T("整首唱了好几遍，正在一遍一遍地重新分析")
            found = re.findall(r"\[(\d)/5\]\s*([^：:（(…\n]*)", log)
            if found:
                k, txt = int(found[-1][0]), found[-1][1].strip() or txt
        except OSError:
            pass
        names = {1: "正在读取录音", 2: "正在测量音高", 3: "正在和谱子对齐", 4: "正在画音高曲线", 5: "正在写报告"}
        base = [3, 8, 45, 65, 80, 88][k]          # 第 k 步开始时的百分比
        nxt = [8, 45, 65, 80, 88, 90][k]
        el = now - (job.get("started") or now)
        creep = 1 - math.exp(-el / 25)             # 测音高最久，按时间在本步范围内慢慢往前走
        return int(base + (nxt - base) * creep), T("{what}（{used}）", what=T(names.get(k, txt)), used=elapsed(el))
    if st == "ocr":
        pr = job.get("ocr_progress") or {"page": 1, "pages": 1, "phase": "layout"}
        phase = pr.get("phase") if pr.get("phase") in OCR_PHASES else "layout"
        a, b, txt = OCR_PHASES[phase]
        el = now - (pr.get("t") or job.get("ocr_started") or now)
        frac = a + (b - a) * (1 - math.exp(-el / OCR_EXPECT[phase]))
        pages = max(1, pr.get("pages", 1))
        pct = ((pr.get("page", 1) - 1) + frac) / pages * 100
        txt = T(txt)
        if pages > 1:
            txt = T("第 {p}/{n} 页：{what}", p=pr.get("page", 1), n=pages, what=txt)
        txt = T("{what}（{used}）", what=txt, used=elapsed(now - (job.get("ocr_started") or now)))
        return int(max(3, min(99, pct))), txt
    return 100, T("完成")


@app.post("/job/{jid}/part")
def job_part(jid: str, part: str = Form("")):
    """合唱谱选好声部：接着识谱（不再算一次识谱次数）"""
    job_dir(jid)
    job = read_job(jid)
    found = job.get("found_parts") or []
    auto = part == "__auto__" and len(found) >= 2 and not job.get("score_only")   # "不确定，让电脑听我的录音判断"（11-03）：先认第一个声部
    if auto:
        part = found[0]
    if part == "__all__" and found and found[0].startswith("V"):   # "谱子只有一行旋律"：电脑把几行挨着的音符看成了行组，全部照常识别
        part = ""
    elif job.get("status") != "need_part" or part not in found:
        return RedirectResponse(f"/job/{jid}", status_code=303)
    if job.get("status") != "need_part":
        return RedirectResponse(f"/job/{jid}", status_code=303)
    write_job(jid, status="ocr", part=part, part_asked=True, ocr_progress=None, **({"part_auto": True} if auto else {}))
    submit_ocr(jid)
    return RedirectResponse(f"/job/{jid}", status_code=303)


@app.post("/job/{jid}/part_switch")
def job_part_switch(jid: str, part: str = Form("")):
    """结果页上"换成第一声部重新分析"（11-03）：电脑听录音更像另一个声部，人确认以后换过来，重新分析"""
    job_dir(jid)
    job = read_job(jid)
    if job.get("status") not in ("done", "error"):
        raise HTTPException(409, T("现在正在分析，请分析完再换"))
    if part not in PART_ORDER or not switch_part(jid, part):
        raise HTTPException(400, T("这首歌没有这个声部"))
    drop_old_results(os.path.join(JOBS, jid))
    write_job(jid, status="queued", queued=time.time(), part_auto=None, part_checked=True)
    enqueue(jid)
    return RedirectResponse(f"/job/{jid}", status_code=303)


@app.get("/job/{jid}/progress")
def job_progress(jid: str):
    job = read_job(jid)
    pct, msg = progress_of(jid, job)
    return {"status": job.get("status"), "pct": pct, "msg": msg}


PROGRESS_JS = """<script>
(function(){
  var bar = document.getElementById('pbar'), txt = document.getElementById('ptxt'), num = document.getElementById('pnum');
  var st0 = bar.getAttribute('data-status');
  function tick(){
    fetch(location.pathname + '/progress', {cache: 'no-store'}).then(function(r){ return r.json(); }).then(function(p){
      if (p.status !== st0) { location.reload(); return; }
      bar.style.width = p.pct + '%'; num.textContent = p.pct + '%'; txt.textContent = p.msg;
    }).catch(function(){});
  }
  setInterval(tick, 2000); tick();
})();
</script>"""


def progress_card(jid, job, note):
    pct, msg = progress_of(jid, job)
    return (f'<div class="card"><div class="status"><span class="spin"></span><span id="ptxt">{html.escape(msg)}</span></div>'
            f'<div class="pwrap"><div class="pbar"><i id="pbar" data-status="{job.get("status")}" style="width:{pct}%"></i></div>'
            f'<span class="pnum" id="pnum">{pct}%</span></div><div class="hint">{note}</div></div>{PROGRESS_JS}')


def score_title(job):
    if from_image(job):
        return i18n.title_text(job.get("score_title") or job.get("title") or T("未命名")) + T("（来自谱子截图）")
    if job.get("lib_score"):                                 # 谱子库的谱子（这次结果里存了一份）：不是截图来的
        return i18n.title_text(job.get("score_title") or job.get("title") or dict(score_list()).get(job["lib_score"], T("未命名")))
    return dict(score_list()).get(job.get("score"), T("（未对照谱子）"))


def summary_html(path):
    """简评 markdown → HTML（小标题后面换行）"""
    text = open(path, encoding="utf-8").read()
    text = re.sub(r"^\*\*总体\*\*[：:]\s*", "", text.lstrip())  # 标题已经叫"总体"，去掉第一行开头的"总体："
    text = re.sub(r"\*\*[ \t]*\n", "**  \n", text)
    return markdown.markdown(text)


@app.get("/job/{jid}", response_class=HTMLResponse)
def job_page(jid: str, request: Request, v: str = "", c: str = "", dup: str = ""):
    job = read_job(jid)
    d = job_dir(jid)
    st = job.get("status")
    mine = job.get("owner") and job.get("owner") in linked_sids(getattr(request.state, "sid", ""))
    if st == "confirm":  # 以前停在"核对谱子"的任务：直接开始分析
        start_analysis(jid, job)
        return RedirectResponse(f"/job/{jid}", status_code=303)
    if job.get("sep_only"):                                  # 只分离伴奏和人声（11-01）：没有谱子、没有分析，单独一页
        return sep_only_page(jid, job, mine)
    nick = job.get("nickname") or ""                        # 不在这里转义：page() 转义标签页标题，<h1> 里单独转义
    kind_k = job.get("kind") or ""
    if kind_k in ("solfege", "lyrics"):
        title = T("{who}的唱谱分析结果" if kind_k == "solfege" else "{who}的唱词分析结果", who=nick) if nick else \
            T("唱谱的分析结果" if kind_k == "solfege" else "唱词的分析结果")
    else:
        title = T("{who}的分析结果", who=nick) if nick else T("分析结果")
    if job.get("score_only"):
        title = T("示范（谱子和原声）") if job.get("demo_rec") else T("AI 示范（只上传了谱子）")
    score_t = score_title(job)
    kind_t = {"solfege": T("唱谱"), "lyrics": T("唱词")}.get(kind_k, "")
    _ids = [x for x, _ in group_members(jid, job)]
    if _ids.index(jid) > 0:
        kind_t = (kind_t + T("，") if kind_t else "") + T("第 {n} 次", n=_ids.index(jid) + 1)
    file_t = (T("文件：") + html.escape(job.get("orig_name") or "") + "　|") if job.get("orig_name") else ""
    head = f"""<h1>{html.escape(title)}</h1><div class="sub">{T("曲目：")}{html.escape(score_t)}{T("（{k}）", k=kind_t) if kind_t else ""}　|　{file_t}
{T("上传于")} {time.strftime('%Y-%m-%d %H:%M', time.localtime(job['created']))}</div>
<div class="sub" style="margin:4px 0 14px">{T("结果{keep}，收藏本页链接就能随时再看。", keep=keep_text())}{'　<a href="/me">' + T("我的历史") + '</a>' + T("（这台手机上传过的都在，可以两次对比）") if mine else
    (f'　<form method="post" action="/job/{jid}/claim" style="display:inline"><button class="btn small gray" type="submit">{T("记到我的历史")}</button></form>' if not job.get("owner") else '')}</div>"""
    if st == "need_part":
        # 识谱停下来问声部。以前这一页像"结果页"，只有一小段说明和两个小圆钮，有人上传后没看懂就走了（10-16）：
        # 现在标题直接说"还差一步"，最上面一个醒目的提示"分析还没开始"，选项做成大卡片，旁边放上传的谱子方便对照，按钮写"开始分析"
        found = job.get("found_parts") or []
        names = dict(PARTS)
        rowwise = bool(found) and found[0].startswith("V")    # 没有 S.A.T.B. 标记、上下几行一组的谱：按第几行问
        desc = {"V1": ("第一声部（上面一行）", "一般是主旋律，大多数人唱这个声部"), "V2": ("第二声部（下面一行）", "一般是和声"),
                "V3": ("第三声部（最下面一行）", "")}
        opts = [(v, *(desc.get(v) or (names.get(v, v).split("（")[0], ""))) for v in found]
        if len(found) >= 2 and not job.get("score_only"):   # 有录音：可以让电脑听（11-03），先认第一个声部，听出来是别的就换
            opts.insert(0, ("__auto__", "不确定，让电脑听我的录音判断", "先按第一个声部分析；听出来唱的是别的声部，会自动换过来"))
        if rowwise:                                          # 电脑也可能看错（没有歌词的练习谱，几行音符挨得很近）
            opts.append(("__all__", "谱子只有一行旋律", "不分声部，电脑看错了就选这个"))
        cards = "".join(f'<label class="choice{" on" if i == 0 else ""}"><input type="radio" name="part" value="{v}"{" checked" if i == 0 else ""}>'
                        f'<b>{T(t)}</b>' + (f'<span>{T(sub)}</span>' if sub else "") + '</label>' for i, (v, t, sub) in enumerate(opts))
        if rowwise:
            ask = (f"<h2>{T('电脑看到谱子里有 {n} 个声部（{n} 行音符上下排在一起），你唱哪个声部？', n=len(found))}</h2>"
                   f"<p>{T('合唱、带和声的谱子会把几个声部上下排在一起（左边有方括号）。只识别你唱的那个声部，分析时也只和它对照；其余声部电脑之后在后台认出来，放进谱子库，唱别的声部的人可以直接选。只有一行的段落是大家一起唱的，不管选哪个都会唱。')}</p>")
        else:
            parts_t = T("、").join(T(names.get(v, v).split("（")[0]) for v in found)
            ask = (f"<h2>{T('这是一份合唱谱，你唱哪个声部？')}</h2><p>{T('谱子里有 {parts}。', parts=parts_t)}"
                   f"{T('只识别你唱的声部，又快又准，分析时也只和这个声部对照。')}</p>")
        need_head = (f'<h1>{T("还差一步：选你唱的声部")}</h1><div class="sub">{T("文件：")}{html.escape(job.get("orig_name", ""))}　|　'
                     f'{T("上传于")} {time.strftime("%Y-%m-%d %H:%M", time.localtime(job["created"]))}</div>')
        return page(T("还差一步：选声部"), need_head + f"""<div class="warnbox part-warn">{T("<b>分析还没有开始。</b>请在下面选一项，再点<b>“选好了，开始分析”</b>。不选的话会一直停在这一步。")}</div>
<div class="card">{ask}
<form method="post" action="/job/{jid}/part"><div class="part-opts">{cards}</div>
<button class="primary" type="submit">{T("选好了，开始分析")}</button></form>
<div class="hint" style="margin-top:10px">{T("识谱加分析一共大约 1～3 分钟，完成后自动显示结果。钢琴前奏、间奏会自动跳过。")}</div>
<details class="part-score" open><summary>{T("你上传的谱子（对照着看是哪一行）")}</summary>{page_imgs(jid, job)}</details></div>
<script>document.querySelectorAll('.part-opts input').forEach(function(r){{ r.addEventListener('change', function(){{
document.querySelectorAll('.part-opts .choice').forEach(function(l){{ l.classList.toggle('on', l.querySelector('input').checked); }}); }}); }});</script>""")
    if st == "ocr":
        return page(T("正在识谱"), head + progress_card(jid, job, T("识谱一般需要十几秒到两三分钟，多页的 PDF 更久。") +
                                                     (T("识别完就请电脑按谱子唱给你听（AI 示范）。") if job.get("score_only") else T("识别完直接开始分析录音。"))),
                    refresh=60)
    if st in ("queued", "running"):
        note = analysis_note(jid, job)
        if job.get("join_to"):
            note += T("分析完会加进这首歌的练习记录。")
        return page(title, head + progress_card(jid, job, note), refresh=60)
    if st == "error" and job.get("ocr_failed"):
        return page(title, head + f'<div class="card"><div class="status err">{T("没有认出谱子")}</div>'
                                  f'<p>{T("请换一张更清楚、更端正的谱子图片再试，或者回首页从谱库里选曲子。")}</p>'
                                  f'<p><a class="btn" href="/">{T("回首页")}</a></p></div>')
    if st == "error":
        tail = open(os.path.join(d, "log.txt"), encoding="utf-8", errors="replace").read()[-1200:] \
            if os.path.exists(os.path.join(d, "log.txt")) else ""
        return page(title, head + f'<div class="card"><div class="status err">{T("分析没有成功")}</div>'
                                  f'<p>{T("可能是录音太短、太安静，或者文件格式读不出来。可以换一段录音再试。")}</p>'
                                  f'<details><summary>{T("详细信息（给管理员看）")}</summary><pre style="white-space:pre-wrap;font-size:13.5px">'
                                  f'{html.escape(tail)}</pre></details></div>')
    if job.get("score_only"):
        return score_only_page(jid, job)
    imgs = sorted(f for f in os.listdir(d) if f.startswith("contour_") and f.endswith(".png"))
    geom = {"lm": 92, "pps": 110}                            # 老图：左边空 92 像素、每秒 110 像素；新图写在 contour_geom.json 里
    try:
        with open(os.path.join(d, "contour_geom.json"), encoding="utf-8") as fh:
            geom.update(json.load(fh))
    except (OSError, ValueError):
        pass

    img_html = curve_strip(jid, d, imgs, geom)
    doubt, dv = score_doubt(d, job)                          # 谱子可能选错：分数先不给（10-28 你定的）。summary 从 job.json 读，要在 render 之前记好
    if job.get("score_doubt", "") != doubt:
        job = write_job(jid, score_doubt=doubt)
    ensure_summary(jid, job)
    import summary
    summ_p = os.path.join(d, "summary.md")
    ov = summary.render(d)
    if ov:
        summ = f'<div class="card ov"><h2>{T("总体")}</h2>{ov}</div>'
    elif os.path.exists(summ_p):  # 旧格式
        summ = f'<div class="card report summ"><h2>{T("总体")}</h2>{summary_html(summ_p)}</div>'
    else:
        summ = ""
    rhythm = os.path.join(d, "rhythm_report.md")
    import summary as summary_mod
    # 分两档：上面给大家看（总体 + 谱子：怎么唱才能提高）；下面"更多专业测量分析"给懂乐理的人看（音高曲线、频率、半音、详细数据），默认收起（点标题展开）
    # 编号：1 音准（1.1 跑调 / 1.2 每小节偏移 / 1.3 音程 / 1.4 音高曲线）、2 节奏与速度（2.1 时值 / 2.2 长音）、3 名词解释
    curves = (f'<div class="hint ctk"><span><i style="background:#000"></i>{T("黑点：你唱的音高")}</span>'
              f'<span><i style="background:#e62828"></i>{T("红线：谱子上该唱的音高")}</span><span><i style="background:#00a000"></i>{T("绿线：每小节开头")}</span>'
              f'<span><i style="background:#9696ff"></i>{T("左边：简谱唱名")}</span></div>'
              f'<div class="hint">{T("黑点压在红线上就是唱准了；一整段黑点都在红线上方（或下方），是那一段整体唱高（或唱低）了；只有个别地方离开红线，是那个音唱偏了。红线按你唱的“1”的高度来画。")}</div>'
              f'{img_html}') if imgs else f'<p class="hint">{T("这次没有画出音高曲线。")}</p>'
    # 音高曲线默认由浏览器现场画（curve_view，static/curve.js，10-17 起）；算不出曲线数据的老结果才用上面拼起来的图片。
    # 网址加 ?c=1 强制看老图片（对比用）
    curves = ("" if c == "1" else curve_view(d)) or curves
    def ap(num, title, body_html):
        return f'<h{3 if "." not in num else 4} class="{"ap-h" if "." not in num else "ap-h2"}">{num}. {T(title)}</h{3 if "." not in num else 4}>{body_html}'
    pro_html = "".join(ap(n_, t_, f'<div class="report">{prosection.md_html(b_)}</div>' if b_ else "") for n_, t_, b_ in prosection.pitch_parts(d))
    pro_html += "".join(ap(n_, t_, f'<div class="report">{prosection.md_html(b_)}</div>' if b_ else "") for n_, t_, b_ in prosection.rhythm_parts(d))
    pro_html += ap("3" if prosection.rhythm_parts(d) else "2", "名词解释", f'<div class="report">{T(summary_mod.GLOSSARY)}</div>')
    pro_html = (f'<details class="pro"><summary><b>{T("更多专业测量分析意见")}</b><span>{T("音准、节奏与速度的详细数据，名词解释")}</span></summary>'
                + pro_html + '</details>')
    if doubt == "voice":
        got, total = dv["got"], dv["total"]
        # 几乎测不到歌声（10-27：传了伴奏带"我邀请你（伴奏）.mp3"，279 秒只测到 2 个音，总评还照样写"后半段调子跑高了"）：总评没有意义，不显示
        text = T('<b>录音里几乎听不到歌声。</b>谱上有 {total} 个音，只测到 {got} 个。可能传的是伴奏带或别的录音，或者离手机太远、声音太轻。'
                 '下面的结果没有意义；请靠近手机重新唱一段再传。', total=total, got=got)
        if job.get("has_accomp") and (job.get("sep_ratio") or 0) > 20:
            text += T('（分离出来的人声几乎是空的：伴奏比人声响 {r} dB，像是伴奏带。）', r=f'{job["sep_ratio"]:.0f}')
        summ = '<div class="warnbox part-warn">' + text + '</div>'
    elif not job.get("mismatch"):
        # 录音和谱子对不上（唱了别的歌、选错了谱子）也照样出结果，以前看不出来（10-19 有人拿快嘴的录音配《主是我的诗歌》的谱）。
        # 标准和"再交一段"的 same_song 一样（recording_mismatch）：主要看录音的旋律和谱子的正确顺序对不对得上（10-26），
        # 没算过的看唱准率。唱得很不准、有伴奏也可能这样，所以只是醒目地提示，结果照样给
        pct, miss = match_stats(d)                           # 哪一种由 score_doubt 定（和不给分是同一个判断）
        if doubt == "uncovered":
            unc = dv["unc"]
            # 唱的地方有一大段不在分析到的音附近（10-28）：多半唱的是另一个版本（段落、反复不一样）；同一个录音文件按别的谱子对上了的给链接
            text = T('<b>这份谱子可能选错了。</b>这段录音里唱了约 {total} 秒，可只有一小段对上了{song}的谱子，'
                     '还有约 {left} 秒唱的不在这份谱子里——多半唱的是另一个版本（段落、反复不一样），或者别的歌。下面的结果只算对上的那一小段，仅供参考。',
                     song=quote_title(html.escape(song_name(job))), total=f"{unc[0] / max(unc[1], 1e-6):.0f}", left=f"{unc[0]:.0f}")
            alts = same_recording_results(jid, job)
            if alts:
                text += "<br>" + T("同一段录音按{song}分析的结果：", song=quote_title(html.escape(alts[-1][1]))) + T("、").join(
                    f'<a href="/job/{a}">' + T("{when} 那一次", when=time.strftime("%m-%d %H:%M", time.localtime(c))) + "</a>" for a, _, c in alts)
            else:
                text += "<br>" + T('唱的是别的版本或别的歌的话，请 <a href="/">回首页</a> 选对谱子再传。')
            summ = '<div class="warnbox part-warn">' + text + '</div>' + summ
        elif doubt == "melody":
            text = T('<b>录音和谱子好像对不上。</b>录音的旋律走向和{song}的谱子对不起来，可能唱的是别的歌，或者选错了谱子。<br>'
                     '唱的是别的歌的话，请 <a href="/">回首页</a> 换成那首歌的谱子再传。下面的结果仅供参考。',
                     song=quote_title(html.escape(song_name(job))))
            summ = '<div class="warnbox part-warn">' + text + '</div>' + summ
        elif doubt == "rate":
            # 没测到的不多（对齐把谱子拉长铺满了录音）就不提"没测到"那半句：2% 没测到说明不了问题，读着别扭（10-26）
            text = (T('<b>录音和谱子好像对不上。</b>和{song}的谱子比，只有 {ok}% 的音唱准，还有 {miss}% 的音没测到（同一首歌一般九成以上唱准）。'
                      '可能是唱的是别的歌，或者选错了谱子；有钢琴伴奏、唱得很轻或很不准，也会这样。<br>'
                      '唱的是别的歌的话，请 <a href="/">回首页</a> 换成那首歌的谱子再传。下面的结果仅供参考。',
                      song=quote_title(html.escape(song_name(job))), ok=f"{pct * 100:.0f}", miss=f"{miss * 100:.0f}") if miss > MISMATCH_MISS else
                    T('<b>录音和谱子好像对不上。</b>和{song}的谱子比，只有 {ok}% 的音唱准（同一首歌一般九成以上唱准）。'
                      '可能是唱的是别的歌，或者选错了谱子；有钢琴伴奏、唱得很轻或很不准，也会这样。<br>'
                      '唱的是别的歌的话，请 <a href="/">回首页</a> 换成那首歌的谱子再传。下面的结果仅供参考。',
                      song=quote_title(html.escape(song_name(job))), ok=f"{pct * 100:.0f}"))
            summ = '<div class="warnbox part-warn">' + text + '</div>' + summ
    if dup == "1":                                           # 刚才传的录音以前传过：没有再分析，直接回到那一次
        summ = ('<div class="notice" style="margin-bottom:14px">'
                + T("<b>这段录音你以前传过</b>（是同一个录音文件），没有再分析一遍，下面是 {when} 那一次的结果。想看进步，请重新唱一遍再传。",
                    when=time.strftime("%m-%d %H:%M", time.localtime(job["created"]))) + '</div>') + summ
    elif job.get("duplicate_of"):
        try:
            ref_t = time.strftime("%m-%d %H:%M", time.localtime(read_job(job["duplicate_of"])["created"]))
        except (HTTPException, OSError, ValueError, KeyError):
            ref_t = T("以前")
        summ = ('<div class="notice" style="margin-bottom:14px">'
                + T('这段录音和 <a href="/job/{ref}">{when} 传的那一段</a>是<b>同一个录音文件</b>，结果完全一样，所以不放进"和以前比"。想看进步，请重新唱一遍再传。',
                    ref=job["duplicate_of"], when=ref_t) + '</div>') + summ
    if job.get("mismatch"):
        summ = ('<div class="notice" style="margin-bottom:14px">'
                + T('这段录音和{song}的谱子对不上，可能是别的歌，所以没有加进这首歌的练习记录。唱的是别的歌的话，请回 <a href="/">首页</a> 上传。',
                    song=quote_title(html.escape(song_name(job))))
                + f'<a href="/job/{job["mismatch"]}">{T("回到原来那一段")}</a></div>') + summ
    if job.get("trial_of"):                                  # 试算的副本（10-30）：管理员页从原结果那一行链过来，不进历史、不进"和以前比"
        summ = ('<div class="notice" style="margin-bottom:14px">'
                + T('<b>这是试算的副本</b>：{what}，别的和<a href="/job/{ref}">原来的结果</a>一样。只给管理员对比用，不进历史。',
                    what=T(TRIALS.get(job.get("trial"), ("", ""))[1]), ref=job["trial_of"]) + '</div>') + summ
    # 10-19 起结果页最后不再放"同一首歌再交一段"：练一阵子才会再交，那时是从首页来的（首页"继续练习"→ /job/<ID>/again）。
    # 以前收藏的 /job/<ID>#add 链接转到那一页
    tail = f"<script>if (location.hash === '#add') location.replace('/job/{jid}/again');</script>"
    tabs = view_tabs(jid, job, v)
    if tabs and v == "cmp":                                  # "和以前比"标签：这一次和前面几次比（交的时候写好，以后不改）
        return page(title, head + tabs + compare_view(jid, job) + tail
                    + home_link())
    # 音高曲线（10-30 你说"是个宝石，却藏在下面"）：挪到谱子下面，自己一张卡片；放录音时竖线在谱子和曲线上一起走。以前在"更多专业测量分析"的 1.4
    parts = [(T("谱子"), score_card(jid, job)), (T("音高曲线"), curves if ('id="cv"' in curves or imgs) else "")]
    cards = "".join(f'<div class="card"><h2>{name}</h2>{body}</div>' for name, body in parts if body)
    cards += f'<div class="card pro-card">{pro_html}</div>'
    if request.query_params.get("print") == "1":
        # 打印用的样子（10-30：PDF 由服务器用无界面浏览器打开这一页存成 PDF，job_report_pdf）：标题、总体、谱子、音高曲线、专业分析，
        # 按钮、反馈、"收藏本页链接"都不要；收起来的说明全部展开；字体载完再等一下，告诉服务器可以存了（window.PRINT_READY）
        head_p = head.split('<div class="sub" style="margin:4px 0 14px">')[0]
        ready = ("<script>document.querySelectorAll('details').forEach(function (d) { d.open = true; });"
                 "window.addEventListener('load', function () { (document.fonts ? document.fonts.ready : Promise.resolve())"
                 ".then(function () { setTimeout(function () { window.PRINT_READY = true; }, 300); }); });</script>")
        return page(title, "<script>window.PRINT_MODE = true;</script>" + head_p + summ + cards + ready, printing=True)
    # 下载 PDF：全页只有这一个，放在标题行的右边（手机上换到标题下面）；10-19 以前上面一个小链接、最下面一张卡片，两处重复
    pdf_btn = (f'<a class="pdf-btn" href="/job/{jid}/report.pdf" title="{T("PDF 里有这一页的全部内容：总体、谱子（带颜色）、更多专业测量分析意见（音高曲线和详细数据）。手机、电脑都能打开，可以转发。")}">'
               '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
               f'<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/></svg>{T("下载 PDF 报告")}</a>')
    head_done = head.replace(f"<h1>{html.escape(title)}</h1>", f'<div class="title-row"><h1>{html.escape(title)}</h1>{pdf_btn}</div>', 1)
    wx_pdf = (f'<div class="wx" id="wx" style="margin:-6px 0 12px">{T("在微信里如果下载不了 PDF，请点右上角 <b>…</b> → <b>在浏览器打开</b>，再点“下载 PDF 报告”。")}</div>'
              "<script>if (/MicroMessenger/i.test(navigator.userAgent)) document.getElementById('wx').style.display = 'block';</script>")
    return page(title, head_done + wx_pdf + tabs + f"""
{summ}
{cards}
{feedback_card(jid, job)}
{tail}
{home_link()}""")


RATINGS = [("right", "✅", "准确"), ("partly", "🤔", "部分对"), ("wrong", "❌", "不准")]
# 反馈框里的灰字（11-03 起：原来框下面那段"怎么用语音输入"压短放进框里，举例去掉）。浏览器自带的灰字（placeholder）放不了图标，
# 所以叠一层自己的灰字，里面画一个和 iPhone 键盘上一样的线条话筒（🎤 在 iPhone 上是手持话筒，对不上）；框里一有字就不显示（CSS :placeholder-shown）
FB_MIC = ('<svg class="kb" viewBox="0 0 24 24" aria-label="mic"><rect x="9" y="2.5" width="6" height="11" rx="3"/>'
          '<path d="M5.5 10.5a6.5 6.5 0 0 0 13 0M12 17v4M8.5 21h7"/></svg>')
FB_VOICE_HINT = "手机上可以点键盘上的{mic}说话输入；说中文，建议用中文键盘。"


def feedback_card(jid, job):
    """结果页最后：对 AI 的反馈：一行"AI 分析得准吗？"和三个小按钮，下面一直有输入框（11-03 起：准不准可以不选，直接写就能交；
    10-19～11-02 要先点"部分对""不准"才展开输入框）。点"准确"、框里没写字，点一下就交；点"部分对""不准"，框上面改问"哪里不对？\""""
    fb = job.get("feedback") or {}
    rating = fb.get("rating")
    opts = "".join(f'<label class="fbopt{" on" if rating == v else ""}"><input type="radio" name="rating" value="{v}"'
                   f'{" checked" if rating == v else ""}><span class="em">{em}</span>{T(t)}</label>' for v, em, t in RATINGS)
    thanks = f'<div class="fbdone" id="fbthanks">{T("已收到，谢谢你的反馈！")}</div>' if fb else ""
    ask, wrong = T("想说的话"), T("哪里不对？")
    return f"""<div class="card fb-card" id="feedback"><form method="post" action="/job/{jid}/feedback" id="fbform">
<div class="fb-row"><b class="fb-ask">{T("AI 分析得准吗？")}</b><div class="fbopts">{opts}</div></div>
{thanks}
<div id="fbmore">
<div class="fbq"><span id="fbqtext" data-wrong="{wrong}">{wrong if rating in ("partly", "wrong") else ask}</span><span class="fbtip">{T("上面准不准可以不选，直接写就行")}</span></div>
<div class="fb-ta"><textarea name="text" rows="2" maxlength="2000" placeholder=" " aria-describedby="fbph">{html.escape(fb.get("text", ""))}</textarea><div class="fb-ph" id="fbph">{T(FB_VOICE_HINT).format(mic=FB_MIC)}</div></div>
<button class="btn fb-btn" type="submit" style="margin-top:10px"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1.1-4.6A8 8 0 1 1 21 12z"/><path d="M8.5 11h7M8.5 14.5h4"/></svg>{T("提交反馈")}</button></div>
</form></div>
<script>(function(){{
  var f = document.getElementById('fbform'), ta = f && f.querySelector('textarea'), q = document.getElementById('fbqtext'), ph = document.getElementById('fbph');
  if (!f) return;
  function fit(){{                                                                 // 框的高度跟着字走：空着时正好放下灰字，写多了变高
    ta.style.height = 'auto';
    var h = ta.scrollHeight + ta.offsetHeight - ta.clientHeight;
    if (!ta.value && ph) h = Math.max(h, ph.offsetHeight);
    ta.style.height = Math.min(h, 320) + 'px';
  }}
  if (ta) {{ fit(); ta.addEventListener('input', fit); window.addEventListener('resize', fit); }}
  f.querySelectorAll('.fbopt input').forEach(function(r){{ r.addEventListener('change', function(){{
    f.querySelectorAll('.fbopt').forEach(function(l){{ l.classList.toggle('on', l.querySelector('input').checked); }});
    if (r.value === 'right' && !(ta && ta.value.trim())) {{ f.requestSubmit ? f.requestSubmit() : f.submit(); return; }}   // 准确：点一下就交
    if (q) q.textContent = q.dataset.wrong;                                         // 部分对、不准：问哪里不对
    if (ta) ta.focus();
  }}); }});
  f.addEventListener('submit', function(e){{                                        // 连点两下只交一次
    if (f.dataset.sent) {{ e.preventDefault(); return; }}
    f.dataset.sent = '1';
  }});
}})();</script>"""


def js_data(obj):
    """放进 <script> 里的 JSON（防止内容里的 </script> 提前结束脚本）"""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def static_url(name):
    """/static/文件?v=修改时间：程序更新后浏览器一定会重新下载，不用旧的缓存"""
    f = os.path.join(HERE, "static", name)
    return f"/static/{name}?v={int(os.path.getmtime(f)) if os.path.exists(f) else 0}"


def vue_scripts():
    """Vue 和两个共用脚本的 <script>：每次拼页面时现算 ?v=（改了 jianpu.js / player.js 不用重启网站，浏览器也会拿新的）"""
    return "".join(f'<script src="{static_url(n)}"></script>' for n in ("vue.global.prod.js", "jianpu.js", "player.js"))

def curve_view(d):
    """音高曲线（新）：数据从 curve_data.py 来，浏览器用 ECharts 现场画（static/curve.js）。没有数据返回空字符串"""
    import curve_data
    try:
        data = curve_data.load(d)
    except Exception:                                        # noqa: BLE001  旧结果缺文件、格式不对：退回图片
        data = None
    if not data:
        return ""
    data = curve_data.use_rmvpe(dict(data), d)               # 黑线用 RMVPE 画（11-04：只改图，没有台阶、少漏测；有伴奏的照旧）
    data = curve_data.fit_view(curve_data.attach_score(data, d))   # 曲线上方那一行谱子的节奏（10-28）；从第一个小节线画起、纵轴多留（10-30）
    data = curve_data.attach_slips(data, d)                  # 调突然变了：小节号下面一条括线，统一说一句（10-28）
    data = curve_data.attach_grades(data, d)                 # 每个音准不准：和"唱准"扣分一个标准（10-28）
    # 调突然变了（10-27，analyze_singing.key_slips）：条按全曲的"1"画，这几个音可能正好压在条上，要和虚线框比
    codes = {n[9] for n in data.get("notes") or [] if len(n) > 9 and n[9]}
    slip_hint = ((f'<div class="hint">{T("橙色括线：调突然变了的地方，括线上写着怎么变的。")}</div>' if data.get("slips") else "")
                 + (f'<div class="hint ctk"><span><i class="bar" style="background:#fff;border:1.5px dashed #e8590c;box-sizing:border-box"></i>'
                    f'{T("橙色虚线框：照旁边几小节的调该唱到的高度。条是按全曲的“1”画的，这几个音要和虚线框比。")}</span></div>' if codes & {1, 2} else ""))
    lead = f'<p class="hint cv-lead">{T("点上面谱子里的“听我唱”或“听示范”，竖线会跟着在谱子和曲线上一起走；放示范时，竖线跳到你唱同一个音的地方（绿色虚线）。黑线是你唱的音高，圆头条是谱上该唱的音。点谱上的音，曲线会滚到那个音。")}</p>'
    return (lead + f'<div class="hint ctk"><span><i style="background:#1f2328"></i>{T("黑线：你唱的音高")}</span>'
            f'<span><i style="background:#9a9384"></i>{T("灰色竖线：每小节开头")}</span></div>'
            f'<div class="hint ctk"><b style="font-weight:600">{T("圆头条是谱子上该唱的音，颜色表示唱得准不准（和上面谱子同一个标准）：")}</b>'
            f'<span><i class="bar" style="background:rgba(64,192,87,.45)"></i>{T("唱准了")}</span>'
            f'<span><i class="bar" style="background:#fab005"></i>{T("偏了一点")}</span>'
            f'<span><i class="bar" style="background:#e03131"></i>{T("偏得多")}</span>'
            f'<span><i class="bar" style="background:#fff;border:1.5px dashed #adb5bd;box-sizing:border-box"></i>{T("没测到")}</span></div>'
            + f'<div class="cv" id="cv"></div><script>window.CURVE = {js_data(data)};</script>'
            # 长说明收起来（10-30：曲线挪到谱子下面，说明全摊开会把图挤到下面），点开才看
            + f'<details class="howto cv-how"><summary>{T("怎么看这张图？")}</summary>' + slip_hint +
            f'<div class="hint">{T("曲线下面一排小柱子：每小节整体唱高（橙色，往上）还是唱低（蓝色，往下）了多少个半音，和全曲的“1”比；不到 0.30 个半音的颜色很淡。一整段都往上，就是那一段整体唱高了；柱子一下子从上面掉到下面，就是调突然掉了。")}</div>'
            f'<div class="hint">{T("右边是频率（Hz），按真实高度标：越往上越密。")}</div>'
            f'<div class="hint">{T("点一下（电脑上把鼠标移上去）条，看这个音偏了多少。黑线压在条上就是唱准了；一整段黑线都在条的上方（或下方），是那一段整体唱高（或唱低）了。条按你唱的“1”的高度来画。左边是简谱唱名：3 和 4、7 和高1 之间是半音，其余相邻两个唱名之间是全音，间距是半音的 2 倍（每条浅色细线是一个半音）。")}</div>'
            '</details>'
            f'<script src="{static_url("echarts.min.js")}"></script><script src="{static_url("curve.js")}"></script>')


CURVE_H = 420   # 音高曲线在网页上显示多高（像素）；原图 684 像素高，约缩到六成，字还看得清


def png_size(path):
    """PNG 图片的宽高（只读文件头 24 个字节）；读不出来返回 None"""
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
        return struct.unpack(">II", head[16:24]) if head[:8] == b"\x89PNG\r\n\x1a\n" else None
    except OSError:
        return None


def curve_strip(jid, d, imgs, geom):
    """音高曲线：分析程序每 7 秒画一张图，这里横着首尾相接成一整条，可以左右滑动。
    每张图左边 lm 像素是唱名标签：只在最左边固定显示一份（滑动时不动），各张图都切掉这一块，
    再按"这张图有几秒"切掉右边多余的空白，接起来就是一条连续的曲线。纵轴范围全曲一样（analyze_singing.py 统一算），所以能接上"""
    lm, pps = geom["lm"], geom["pps"]
    bar_t = {}                                               # 每个小节（分第几遍）的开始时间 = 它第一个音的时间，和图上的绿线一样
    try:
        import csv
        with open(os.path.join(d, "notes.csv"), encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                try:
                    key, t = (int(row["小节"]), int(row.get("第几遍") or 1)), float(row["开始时间(秒)"])
                except (KeyError, ValueError, TypeError):
                    continue
                bar_t[key] = min(t, bar_t.get(key, t))
    except OSError:
        pass
    parts, axis, labels, x0 = [], "", [], 0.0
    for f in imgs:
        m = re.match(r"contour_\d+_([\d.]+)-([\d.]+)s\.png$", f)
        size = png_size(os.path.join(d, f))
        if not m or not size:
            continue
        a, b = float(m.group(1)), float(m.group(2))
        k = CURVE_H / size[1]
        src = f"/job/{jid}/file/{f}"
        img = (f'<img src="{src}" alt="{T("音高曲线")}" loading="lazy" '
               f'style="width:{size[0] * k:.1f}px;height:{CURVE_H}px;margin-left:{-lm * k:.1f}px">')
        parts.append(f'<div class="ct" data-a="{a:g}" data-b="{b:g}" style="width:{(b - a) * pps * k:.1f}px">'
                     f'{img}<i class="ct-line"></i></div>')
        # 小节线离这张图右边太近，图里的"第N小节"会被切掉（画图时就切了）：在同一位置用网页文字补一个完整的，底色盖住残字
        for (bar, pas), t in sorted(bar_t.items()):
            if a <= t < b and (b - t) * pps < 125:
                labels.append(f'<span class="ct-bar" style="left:{x0 + ((t - a) * pps + 5) * k:.1f}px;font-size:{27 * k:.1f}px;'
                              f'top:{1 * k:.1f}px">{T("第{n}小节", n=bar)}' + (f'<small style="font-size:{21 * k:.1f}px">{T("第2遍")}</small>' if pas == 2 else "")
                              + '</span>')
        x0 += (b - a) * pps * k
        if not axis:                                         # 唱名标签：取第一张图的左边 lm 像素
            axis = (f'<div class="ct-axis" style="width:{lm * k:.1f}px"><img src="{src}" alt="" '
                    f'style="width:{size[0] * k:.1f}px;height:{CURVE_H}px"></div>')
    return (f'<div class="ct-scroll" style="height:{CURVE_H + 14}px">{axis}'
            f'<div class="ct-row">{"".join(parts)}{"".join(labels)}</div></div>')


def score_only_page(jid, job):
    """只上传了谱子、没有录音（10-20）：不分析，只有谱子和 AI 示范（普通 AI 声音、电子人声、钢琴，都能下载）"""
    t = song_name(job)
    if job.get("demo_rec"):                                  # 示范带原声（11-09）：原声跟着谱子走、可以下载，下面照样有 AI 示范
        follow = os.path.exists(os.path.join(JOBS, jid, "notes.csv"))
        head = (f'<h1>{T("示范：{t}", t=quote_title(html.escape(t)))}</h1>'
                f'<div class="sub">{T("上传于")} {time.strftime("%Y-%m-%d %H:%M", time.localtime(job["created"]))}</div>'
                '<div class="sub" style="margin:4px 0 10px">'
                + T('上传了谱子和原声：点<b>“▶ 听原声”</b>听原唱，谱子上的竖线跟着走；选好声音点<b>“▶ 听示范”</b>听电脑按谱子唱的。'
                    '原声和示范都可以下载。<br>以后在首页“歌唱示范”的示范库里、<a href="/me">"我的历史"</a>最下面都能找到，也可以收藏本页链接。')
                + ("" if follow else "<br>" + T("原声没能和谱子对上：放原声时竖线不跟着走。")) + '</div>'
                '<div style="height:8px"></div>')
        return page(T("示范：{t}", t=t), head + f'<div class="card"><h2>{T("谱子、原声和示范")}</h2>{score_card(jid, job)}</div>' + home_link())
    head = (f'<h1>{T("AI 示范：{t}", t=quote_title(html.escape(t)))}</h1>'
            f'<div class="sub">{T("上传于")} {time.strftime("%Y-%m-%d %H:%M", time.localtime(job["created"]))}</div>'
            '<div class="sub" style="margin:4px 0 14px">'
            + T('只上传了谱子、没有录音：下面是电脑按谱子唱的示范。选好声音点<b>“▶ 听示范”</b>，'
                '点<b>“下载示范音频”</b>可以把这个声音存下来。想知道自己唱得准不准，回首页把谱子和<b>自己唱的录音</b>一起上传。'
                '<br>以后在<a href="/me">"我的历史"</a>最下面的"AI 示范"里能找到，也可以收藏本页链接。') + '</div>'
)
    return page(T("AI 示范：{t}", t=t), head + f'<div class="card"><h2>{T("谱子和示范")}</h2>{score_card(jid, job)}</div>' + home_link())


def sep_name(job):
    """只分离的那一次叫什么：上传的文件名去掉扩展名"""
    return os.path.splitext(job.get("orig_name") or "")[0].strip() or T("未命名")


def tool_label(job):
    """"我的历史"、管理员页上音频工具那一次的名字：分离的就是文件名；移调的后面加（升高 2 个半音）（11-09）"""
    if job.get("tool") == "transpose":
        return T("{t}（{w}）", t=sep_name(job), w=transpose_word(int(job.get("semis") or 0)))
    if job.get("tool") == "piano":
        return T("{t}（钢琴和其他乐器）", t=sep_name(job))
    return sep_name(job)


def sep_file_name(job, which):
    """下载时的文件名：原文件名_伴奏.mp3 / 原文件名_人声.mp3；原声（11-03）就是原文件名，扩展名照上传的"""
    if which == "orig":
        return re.sub(r'[\\/:*?"<>|\s]+', "_", sep_name(job)) + os.path.splitext(job.get("file") or ".mp3")[1]
    if which == "shift":                                     # 移调后的（11-09）：原文件名_升高2个半音.mp3
        n = int(job.get("semis") or 0)
        return re.sub(r'[\\/:*?"<>|\s]+', "_", sep_name(job) + (T("_升高{n}个半音", n=n) if n > 0 else T("_降低{n}个半音", n=-n))) + ".mp3"
    suffix = {"accomp": T("_伴奏"), "vocals": T("_人声"), "piano": T("_钢琴"), "rest": T("_去掉钢琴")}.get(which, "")   # 钢琴（11-09）
    return re.sub(r'[\\/:*?"<>|\s]+', "_", sep_name(job) + suffix) + ".mp3"


def sep_note(jid, job):
    """分离中页面上"大约要多久"：模型在显卡上约 7 倍速，再加转 mp3（第 22 讲实测 3 分 47 秒的歌 33 秒）"""
    sec = job.get("audio_sec") or audio_seconds(jid, job)
    if job.get("tool") == "piano":                           # 钢琴（11-09）
        return T("把钢琴和其他乐器分开一般要半分钟到一两分钟（前面有人在分的话要多等一会儿），完成后自动显示结果。")
    if not sec:
        return T("把伴奏和人声分开一般要半分钟到几分钟，完成后自动显示结果。")
    est = 15 + sec / 6
    how = T("不到 1 分钟") if est < 50 else T("大约 1 分钟") if est < 80 else T("大约 {n} 分钟", n=max(2, round(est / 60)))
    return T("这段音频 {m} 分 {s} 秒，把伴奏和人声分开{how}（前面有人在分的话要多等一会儿），完成后自动显示结果。",
             m=int(sec) // 60, s=f"{int(sec) % 60:02d}", how=how)


def sep_ahead(jid):
    """分离服务的队里排在这一次前面的还有几段：分析用的都在前面，只分离的按先来后到（和 sep_worker.order 一样）"""
    mine = os.path.join(JOBS, jid, "sep_request.json")
    try:
        t0 = os.path.getmtime(mine)
    except OSError:
        return 0
    n = 0
    for p in glob.glob(os.path.join(JOBS, "*", "sep_request.json")):
        if p == mine:
            continue
        try:
            with open(p, encoding="utf-8") as fh:
                full = json.load(fh).get("mode") in ("full", "piano")
            n += (not full) or os.path.getmtime(p) < t0
        except (OSError, ValueError):
            pass
    return n


def sep_progress(jid, job):
    """只分离的那一次走到哪了：(百分比, 说明)。分离服务已经在做的，按音频长度估的时间慢慢往前走"""
    d = os.path.join(JOBS, jid)
    if job.get("tool") == "transpose":                       # 歌曲移调（11-09）：本机几秒就做完
        if job.get("status") == "running":
            el = time.time() - (job.get("started") or time.time())
            est = 3 + (job.get("audio_sec") or 240) / 40
            return int(5 + 90 * (1 - math.exp(-el / est))), T("正在移调（{used}）", used=elapsed(el))
        return 3, T("马上开始")
    try:
        with open(os.path.join(d, "sep_status.json"), encoding="utf-8") as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        st = {}
    now = time.time()
    if st.get("status") == "working":
        el = now - (st.get("started") or now)
        if job.get("tool") == "piano":                       # 钢琴（11-09）：SW 模型 645 秒的曲子 44 秒，第一次要先载入模型
            est = 20 + (job.get("audio_sec") or 240) / 14
            return int(5 + 90 * (1 - math.exp(-el / est))), T("正在把钢琴和其他乐器分开（{used}）", used=elapsed(el))
        est = 15 + (job.get("audio_sec") or 240) / 6
        return int(5 + 90 * (1 - math.exp(-el / est))), T("正在把伴奏和人声分开（{used}）", used=elapsed(el))
    if os.path.exists(os.path.join(d, "sep_request.json")):
        n = sep_ahead(jid)
        return 3, T("排队中，前面还有 {n} 段", n=n) if n else T("马上开始")
    return 2, T("排队中")


SEP_DL_JS = """<script>
// 下载伴奏 / 人声（11-01）：和"下载示范音频"一样先整个取下来再存，文件名页面自己给；微信里不能下载、IDM 接管时都说一声
document.querySelectorAll('.sep-dl').forEach(function(b){
  b.addEventListener('click', function(){
    var msg = b.parentNode.querySelector('.sv-dlmsg');
    if (/MicroMessenger/i.test(navigator.userAgent)) { msg.textContent = b.getAttribute('data-wx'); return; }   // 这句服务器已经翻好（浏览器的对照表有大小限制）
    b.disabled = true; msg.textContent = T('正在下载…');
    fetch(b.getAttribute('data-url'), {cache: 'no-store'}).then(function(r){ if (!r.ok) throw new Error(T('服务器回了 {n}', {n: r.status})); return r.blob(); })
      .then(function(blob){
        if (!blob || !blob.size) { msg.textContent = T('下载被电脑上的下载工具（比如 IDM）接管了：请在它弹出的窗口里点“开始下载”。'); return; }
        var u = URL.createObjectURL(blob), a = document.createElement('a');
        a.href = u; a.download = b.getAttribute('data-name'); document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function(){ URL.revokeObjectURL(u); }, 60000);
        msg.textContent = T('下载的是：{w}', {w: b.getAttribute('data-what')});
      })
      .catch(function(e){ msg.textContent = T('没能下载：') + (e && e.message || e); })
      .then(function(){ b.disabled = false; });
  });
});
</script>"""
ICON_DL = ('<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" '
           'stroke-linejoin="round" aria-hidden="true"><path d="M7.5 17H6.8A4.3 4.3 0 0 1 6.4 8.4 5.6 5.6 0 0 1 17.3 7.6 4.7 4.7 0 0 1 17.6 17h-1.1"/>'
           '<path d="M12 11.5v9"/><path d="M8.8 17.5l3.2 3.2 3.2-3.2"/></svg>')   # 和"下载示范音频"同一个图标（黄色云朵，static/scoreview.js）


def transpose_page(jid, job, mine):
    """音频工具·歌曲移调（11-09）：原声、移调后各一张卡片，能听、能下载（和分离的页面一个样子）"""
    n = int(job.get("semis") or 0)
    title = T("歌曲移调：{t}", t=sep_name(job))
    head = (f'<h1>{html.escape(title)}</h1><div class="sub">{T("文件：")}{html.escape(job.get("orig_name") or "")}　|　'
            f'{T("上传于")} {time.strftime("%Y-%m-%d %H:%M", time.localtime(job["created"]))}　|　{transpose_word(n)}</div>') + case_line(job)
    st = job.get("status")
    if st in ("queued", "running"):
        return page(title, head + progress_card(jid, job, T("移调一般几秒到半分钟，完成后自动显示结果。")), refresh=10)
    back = home_link("还要给别的歌移调，或者分析自己唱的？", "回首页")
    if st != "done":
        tail = open(os.path.join(JOBS, jid, "log.txt"), encoding="utf-8", errors="replace").read()[-1200:] \
            if os.path.exists(os.path.join(JOBS, jid, "log.txt")) else ""
        return page(title, head + f'<div class="card"><div class="status err">{T("没能移调")}</div>'
                                  f'<p>{T("可能是文件读不出来，或者服务器一时太忙。可以过几分钟再传一次。")}</p>'
                                  f'<details><summary>{T("详细信息（给管理员看）")}</summary><pre style="white-space:pre-wrap;font-size:13.5px">'
                                  f'{html.escape(tail)}</pre></details></div>' + back)
    head += ('<div class="sub" style="margin:4px 0 14px">'
             + T("首页“音频工具”选了“歌曲移调”：整首歌（伴奏和人声一起）{w}，速度不变。比如原来是 1=C，现在是 1={k}。",
                 w=transpose_word(n), k=KEY_NAMES[n % 12])
             + (T("<br>以后在<a href=\"/me\">“我的历史”</a>最下面的“音频工具”里能找到，也可以收藏本页链接。") if mine else "") + '</div>')

    def card(which, h, desc, btn, what):
        url = f"/job/{jid}/sep/{which}"
        return (f'<div class="card sep-card"><h2>{h}</h2><div class="hint" style="margin-top:0">{desc}</div>'
                f'<audio controls preload="metadata" src="{url}"></audio>'
                f'<div class="sv-dlrow"><button type="button" class="pl-btn pl-dl sep-dl" data-url="{url}" '
                f'data-name="{html.escape(sep_file_name(job, which))}" data-what="{html.escape(what)}" '
                f'data-wx="{html.escape(T("微信里不能下载文件：点右上角 … 选“在浏览器打开”，再点下载。"))}">{ICON_DL}{btn}</button>'
                '<span class="sv-dlmsg"></span></div></div>')
    cards = (card("shift", T("移调后（{w}）", w=transpose_word(n)), T("整首歌换了调，速度没变，可以跟着唱。"), T("下载移调后的"),
                  T("移调后的，MP3，192 kbps"))
             + card("orig", T("原声"), T("上传的原始音频，没有处理过，可以对照着听。"), T("下载原声"), T("原声（上传的原文件）")))
    foot = f'<div class="hint" style="margin:4px 2px 0">{T("移调是电脑做的：移得越多，声音越容易有一点发闷或者发虚。请用于教会的练习和敬拜。")}</div>'
    return page(title, head + cards + foot + back + SEP_DL_JS)


PIANO_QUIET_DB = 20   # 钢琴那一路比其他轻这么多 dB：多半没有钢琴


def case_line(job):
    """标成"案例"的（11-09 你要的：试过的例子放到网站上当案例）：页面上写一行说明和出处（CC BY-SA 的录音要注明演奏者和授权）"""
    c = job.get("case")
    if not c:
        return ""
    return f'<div class="sub" style="margin:2px 0 6px"><span class="case-tag">{T("案例")}</span>{html.escape(str(c))}</div>'


def piano_page(jid, job, mine):
    """音频工具·分离钢琴和其他乐器（11-09）：原声、钢琴、其他（原声减去钢琴：小提琴、人声等）各一张卡片，能听、能下载。
    用 BS-RoFormer SW 6 轨里的钢琴一轨（见 AI_professor 第 28 讲：小提琴和钢琴分得没有人声和伴奏那么干净）"""
    title = T("钢琴和其他乐器：{t}", t=sep_name(job))
    st = job.get("status")
    head = (f'<h1>{html.escape(title)}</h1><div class="sub">{T("文件：")}{html.escape(job.get("orig_name") or "")}　|　'
            f'{T("上传于")} {time.strftime("%Y-%m-%d %H:%M", time.localtime(job["created"]))}</div>') + case_line(job)
    back = home_link("还要分离别的曲子，或者分析自己唱的？", "回首页")
    if st in ("queued", "running"):
        return page(title, head + progress_card(jid, job, sep_note(jid, job)), refresh=60)
    if st != "done":
        tail = open(os.path.join(JOBS, jid, "log.txt"), encoding="utf-8", errors="replace").read()[-1200:] \
            if os.path.exists(os.path.join(JOBS, jid, "log.txt")) else ""
        return page(title, head + f'<div class="card"><div class="status err">{T("没能把钢琴和其他乐器分开")}</div>'
                                  f'<p>{T("可能是文件读不出来，或者服务器一时太忙。可以过几分钟再传一次。")}</p>'
                                  f'<details><summary>{T("详细信息（给管理员看）")}</summary><pre style="white-space:pre-wrap;font-size:13.5px">'
                                  f'{html.escape(tail)}</pre></details></div>' + back)
    head += ('<div class="sub" style="margin:4px 0 14px">'
             + T("首页“音频工具”选了“分离钢琴和其他乐器”：下面是网站分开的<b>钢琴</b>和<b>其他</b>（去掉钢琴后剩下的：小提琴、人声、别的乐器），都可以听、可以下载。")
             + (T("<br>以后在<a href=\"/me\">“我的历史”</a>最下面的“音频工具”里能找到，也可以收藏本页链接。") if mine else "") + '</div>')
    ratio = job.get("sep_ratio")
    warn = (f'<div class="warnbox">{T("钢琴那一路几乎没有声音（比其他轻 {n} dB）：这段音频里可能没有钢琴。", n=round(-ratio))}</div>'
            if ratio is not None and ratio <= -PIANO_QUIET_DB else "")
    kb = job.get("sep_kbps") or 192

    def card(which, h, desc, btn, what):
        url = f"/job/{jid}/sep/{which}"
        return (f'<div class="card sep-card"><h2>{h}</h2><div class="hint" style="margin-top:0">{desc}</div>'
                f'<audio controls preload="metadata" src="{url}"></audio>'
                f'<div class="sv-dlrow"><button type="button" class="pl-btn pl-dl sep-dl" data-url="{url}" '
                f'data-name="{html.escape(sep_file_name(job, which))}" data-what="{html.escape(what)}" '
                f'data-wx="{html.escape(T("微信里不能下载文件：点右上角 … 选“在浏览器打开”，再点下载。"))}">{ICON_DL}{btn}</button>'
                '<span class="sv-dlmsg"></span></div></div>')
    cards = (card("orig", T("原声"), T("上传的原始音频，没有处理过，可以和下面分开的两路对照着听。"), T("下载原声"), T("原声（上传的原文件）"))
             + card("piano", T("钢琴"), T("只留下钢琴。"), T("下载钢琴"), T("钢琴，MP3，{k} kbps", k=kb))
             + card("rest", T("其他（去掉钢琴）"), T("去掉了钢琴，剩下小提琴、人声和别的乐器，可以跟着钢琴伴奏之外的声部练，或者单独听旋律。"),
                    T("下载去掉钢琴的"), T("去掉钢琴的，MP3，{k} kbps", k=kb)))
    foot = f'<div class="hint" style="margin:4px 2px 0">{T("分离是电脑做的：钢琴和小提琴这类乐器分得没有人声和伴奏那么干净，钢琴很轻的地方可能留在另一路里。请用于教会的练习和敬拜。")}</div>'
    return page(title, head + warn + cards + foot + back + SEP_DL_JS)


def sep_only_page(jid, job, mine):
    """首页选了"分离伴奏和人声"（11-01）：没有谱子，所以没有简谱、音高图和 PDF；伴奏、人声各一张卡片，能听、能下载"""
    if job.get("tool") == "transpose":                       # 音频工具·歌曲移调（11-09）
        return transpose_page(jid, job, mine)
    if job.get("tool") == "piano":                           # 音频工具·分离钢琴和其他乐器（11-09）
        return piano_page(jid, job, mine)
    title = T("伴奏和人声：{t}", t=sep_name(job))
    st = job.get("status")
    head = (f'<h1>{html.escape(title)}</h1><div class="sub">{T("文件：")}{html.escape(job.get("orig_name") or "")}　|　'
            f'{T("上传于")} {time.strftime("%Y-%m-%d %H:%M", time.localtime(job["created"]))}</div>') + case_line(job)
    if st in ("queued", "running"):
        return page(title, head + progress_card(jid, job, sep_note(jid, job)), refresh=60)
    if st != "done":
        tail = open(os.path.join(JOBS, jid, "log.txt"), encoding="utf-8", errors="replace").read()[-1200:] \
            if os.path.exists(os.path.join(JOBS, jid, "log.txt")) else ""
        return page(title, head + f'<div class="card"><div class="status err">{T("没能把伴奏和人声分开")}</div>'
                                  f'<p>{T("可能是文件读不出来，或者服务器一时太忙。可以过几分钟再传一次。")}</p>'
                                  f'<details><summary>{T("详细信息（给管理员看）")}</summary><pre style="white-space:pre-wrap;font-size:13.5px">'
                                  f'{html.escape(tail)}</pre></details></div>' + home_link("还要分离别的歌，或者分析自己唱的？", "回首页"))
    head += ('<div class="sub" style="margin:4px 0 14px">'
             + T("首页选了“分离伴奏和人声”：下面是网站分开的<b>伴奏</b>和<b>人声</b>，都可以听、可以下载。想知道自己唱得准不准，回首页把谱子和<b>自己唱的录音</b>一起上传。")
             + (T("<br>以后在<a href=\"/me\">“我的历史”</a>最下面的“音频工具”里能找到，也可以收藏本页链接。") if mine else "") + '</div>')
    ratio = job.get("sep_ratio")
    warn = ""
    if ratio is not None and ratio <= -SEP_QUIET_DB:
        warn = f'<div class="warnbox">{T("伴奏那一路几乎没有声音（比人声轻 {n} dB）：这段音频可能本来就是清唱，没有伴奏。", n=round(-ratio))}</div>'
    elif ratio is not None and ratio >= SEP_QUIET_DB:
        warn = f'<div class="warnbox">{T("人声那一路几乎没有声音（比伴奏轻 {n} dB）：这段音频可能是纯音乐，没有人唱。", n=round(ratio))}</div>'
    kb = job.get("sep_kbps") or 192

    def card(which, h, desc, btn, what):
        url = f"/job/{jid}/sep/{which}"
        return (f'<div class="card sep-card"><h2>{h}</h2><div class="hint" style="margin-top:0">{desc}</div>'
                f'<audio controls preload="metadata" src="{url}"></audio>'
                f'<div class="sv-dlrow"><button type="button" class="pl-btn pl-dl sep-dl" data-url="{url}" '
                f'data-name="{html.escape(sep_file_name(job, which))}" data-what="{html.escape(what)}" '
                f'data-wx="{html.escape(T("微信里不能下载文件：点右上角 … 选“在浏览器打开”，再点下载。"))}">{ICON_DL}{btn}</button>'
                '<span class="sv-dlmsg"></span></div></div>')
    # 原声放最上面（11-03 你要的）：上传的原文件，先听整首、再和分开的两路对照
    cards = (card("orig", T("原声"), T("上传的原始音频，没有处理过，可以和下面分开的两路对照着听。"), T("下载原声"), T("原声（上传的原文件）"))
             + card("accomp", T("伴奏"), T("去掉了人声，只留下乐器，可以跟着唱。"), T("下载伴奏"), T("伴奏，MP3，{k} kbps", k=kb))
             + card("vocals", T("人声"), T("去掉了伴奏，只留下歌声，可以单独听旋律。"), T("下载人声"), T("人声，MP3，{k} kbps", k=kb)))
    foot = f'<div class="hint" style="margin:4px 2px 0">{T("分离是电脑做的：人声很轻的地方可能留在伴奏里，合唱、和声都算人声。请用于教会的练习和敬拜。")}</div>'
    return page(title, head + warn + cards + foot + home_link("还要分离别的歌，或者分析自己唱的？", "回首页") + SEP_DL_JS)


def score_card(jid, job):
    """结果页上可交互的简谱：每个音按音程准不准上色，点音看测量数据；"改正谱子错误"进编辑器（只唱了一部分时只显示唱的那几小节）"""
    p = score_path(jid, job)
    if not p or not os.path.exists(p):
        return ""
    data = score_edit.score_json(p)
    if job.get("bar_to"):                                    # 只分析了一段（10-28）：别的小节在 score.txt 里是"不唱"，结果页标"这次没唱"
        a, b = int(job.get("bar_from") or 1), int(job["bar_to"])
        for i, bar in enumerate(data["bars"], 1):
            if not a <= i <= b:
                bar["skip"] = True
    # 合唱谱：同一首歌的其余声部一起排成总谱（11-03 你要的），自己的声部照旧上色、能点，别的声部灰色；
    # 小节数和这次的谱子对不上的（以前认的、自己改过谱子的）不排进来
    mine = sung_part(job)
    parts = []
    for pp, f in sorted(part_scores(jid, job).items(), key=lambda kv: PART_ORDER.index(kv[0])):
        try:
            pd = score_edit.score_json(f) if pp != mine else None
        except Exception:                                    # noqa: BLE001
            pd = None
        if pd and len(pd["bars"]) == len(data["bars"]):
            parts.append({"part": pp, "label": PART_SHORT[pp], "order": PART_ORDER.index(pp), "bars": pd["bars"]})
    m = data["meta"]
    meta = " ".join(x for x in (key_label(m["key"]) if m["key"] in KEYS else "",
                                f"{m['beats_per_bar']:g}/{8 if m['beats_per_bar'] in (6, 9, 12) else 4}",
                                f"♩={m['tempo']}" if m["tempo"] else "") if x)
    c = jianpu_colors = {"ok": "#1f2433", "off": "#f59f00", "bad": "#e03131", "miss": "#adb5bd"}
    # 图例两行（10-21，字放大到和别的说明差不多）：第一行音准的颜色，第二行节奏的"长 / 短"
    legend = ('<div class="sv-legend"><div class="lg-row">'
              f'<span><i style="background:{c["ok"]}"></i>{T("唱准了")}</span><span><i style="background:{c["off"]}"></i>{T("偏了一点")}</span>'
              f'<span><i style="background:{c["bad"]}"></i>{T("偏得多")}</span><span><i style="background:{c["miss"]}"></i>{T("没测到")}</span>'
              + (f'<span><i style="background:#91a7ff"></i>{T("和伴奏同音，测不出")}</span>' if job.get("has_accomp") else "")
              + f'<span><i class="sq"></i>{T("这一段整体唱偏了")}</span><!--pm--></div>'
              + f'<div class="lg-row"><span><b class="rt-key">{T("长")}</b> <b class="rt-key">{T("短")}</b> {T("这个音唱长了、唱短了（点它看几拍）")}</span></div></div>')
    edit = job.get("status") != "running"            # 还在分析时不给改谱子；按钮只在下面的提示里（右上角那个重复，去掉了）
    marks = score_edit.note_marks(os.path.join(JOBS, jid))
    import summary
    summary.grade_marks(marks, os.path.join(JOBS, jid))     # 每个音的颜色：和"唱准"扣分一个标准（10-28，summary.note_grade）
    two = any(m.get("pass_", 1) > 1 for lst in marks.values() for m in lst)   # 整首唱了几遍：图例里说明数字右上角的 ②（10-30，jianpu.passMark）
    if not job.get("score_only") and summary.spread_marks(marks, os.path.join(JOBS, jid)):   # 唱稳扣了散开：谱上紫色 ↑↓（11-04，jianpu.spreadMark）
        legend = legend.replace("<!--pm-->", f'<span><b class="sp">↑↓</b>{T("这一次比你平常唱这个音高（↑）或低（↓）：唱稳扣分的地方")}</span><!--pm-->')
    legend = legend.replace("<!--pm-->", f'<span><b class="pm">①②</b>{T("数字右上角的 ① ②：只有那一遍唱偏了（第 1 遍、第 2 遍）")}</span>' if two else "")
    try:   # 每个音的长短（节奏）：谱上几拍、实际约几拍；长短误差超过 ±30% 的谱子上标"长""短"（10-19）
        for bar, ps, i, _lab, exp, act, ratio in summary.rhythm_pairs(os.path.join(JOBS, jid)):
            for m in marks.get(f"{bar}-{i - 1}", []):
                if m.get("pass_") == ps:
                    m.update(eb=round(exp, 3), rb=float(f"{act:.1f}"),   # 和总评清单里的说法用同一个数
                             rt="long" if ratio > 1 + summary.RHYTHM_TOL else "short" if ratio < 1 - summary.RHYTHM_TOL else "ok")
    except Exception:                                        # noqa: BLE001
        pass
    sung = re.search(r"(\d+) 拍/分", summary.speed_line(os.path.join(JOBS, jid)))   # 这次唱的速度：示范的速度默认用它
    if job.get("score_only"):                                # 只有谱子：没有颜色、图例
        legend = ""
    # 调突然变了（10-28）：谱子上从第几小节到第几小节画一条括线，写一句话（和曲线上一样，summary.slip_spans）
    slips = [] if job.get("score_only") else [[a, b, int(k) if k else 0, i18n.tr(t)] for a, b, k, t in summary.slip_spans(os.path.join(JOBS, jid))]
    view = {"score": data, "parts": parts, "partLabel": PART_SHORT[mine] if mine else "", "partOrder": PART_ORDER.index(mine) if mine else 0,
            "sungBpm": int(sung.group(1)) if sung else 0, "marks": {} if job.get("score_only") else marks, "slips": slips, "scoreOnly": bool(job.get("score_only")), "timeline": score_edit.timeline(marks) + score_edit.mute_timeline(os.path.join(JOBS, jid), data, score_edit.timeline(marks)),
            "audio": f"/job/{jid}/audio" if recording_of(jid, job) else None,
            "sungOne": score_edit.sung_one(os.path.join(JOBS, jid)), "jid": jid, "svs": svs_info(jid),
            "pitch": pitch_fit.summary(p, data["meta"].get("key") or job.get("key") or "C"),   # 上面的循环把 m 用掉了，这里不能用 m
            "curve": curve_geom(os.path.join(JOBS, jid)), "kind": job.get("kind") or "",
            "meta": meta, "legendHtml": legend,            # 谱子紧上方的 1=F 4/4 ♩=84，紧下方的颜色图例和说明（顺序由 scoreview.js 排）
            "title": i18n.title_text((data["meta"].get("title") or job.get("title") or "").strip()),   # 谱子上方居中的歌名（10-26）
            "dlOrig": f"/job/{jid}/sep/orig?dl=1" if job.get("demo_rec") else "",                   # 示范页的下载按钮（11-09）：原声、歌谱
            "dlScore": f"/job/{jid}/score_file" if job.get("score_only") and score_upload_of(jid, job) else "",
            "hintHtml": (('<div class="hint">' + T("谱子是总谱：左边写着声部（S. 女高音、A. 女低音、T. 男高音、B. 男低音；Ⅰ Ⅱ Ⅲ 是第一、第二、第三声部），合在一行的是这几个声部唱的一样。<b>蓝色加粗的是我唱的声部</b>，播放时竖线在这一行走；灰色的是别的声部，对照着看。") + '</div>') if parts else "")
                        + (('<div class="hint">' + (T('灰色并标着"不唱"的小节是前奏、间奏或尾奏，示范不唱。') if any(b.get("mute") and not b.get("skip") for b in data["bars"]) else "")
                         + (T('灰色并标着"这次没唱"的小节，这次录音里没有唱，没有分析。') if any(b.get("skip") for b in data["bars"]) else "") + '</div>')
                        if job.get("score_only") else
                        ('<div class="hint">' + T('每个音的颜色表示它和前后的音唱得准不准，和“唱准”扣分一个标准：黄色偏了 0.55 到 1.10 个半音，红色偏了 1.10 个半音以上；有黄色、红色音的小节，一个小节扣 1 分。不到 0.15 秒的音太短，不算。')
                         + (T('灰色并标着"不唱"的小节是前奏、间奏或尾奏，只是照谱列出，不分析、示范也不唱。') if any(b.get("mute") for b in data["bars"]) else "")
                         + '</div>'))}
    demo_is = T("“听示范”是电脑按谱子唱的示范：下面可以选声音——普通 AI 声音、电子人声或钢琴；点“下载示范音频”可以把选的声音存下来。"
                if job.get("score_only") else
                "“听示范”是电脑按谱子唱的示范：下面可以选声音——克隆我自己的 AI 声音、普通 AI 声音、电子人声或钢琴；点“下载示范音频”可以把选的声音存下来。")
    accomp = (f'<div class="sv-fix">{T("“听原声”放的是上传的原唱录音（原样，有伴奏的连伴奏一起）。")}{demo_is}</div>') if job.get("demo_rec") else (   # 11-09
              f'<div class="sv-fix">{T("这段录音里有钢琴等伴奏：电脑已经把人声单独分离出来做分析，节拍按伴奏的速度计算；“听我唱”放的是分离出的人声加上调轻了的钢琴。")}{demo_is}</div>') if job.get("has_accomp") else (
              f'<div class="sv-fix">{T("“听我唱”放的是我的录音。")}{demo_is}</div>' if recording_of(jid, job) else f'<div class="sv-fix">{demo_is}</div>')
    src = (T("这份谱子用的是谱子库里有人核对过的{song}（和我上传的图片是同一首）。", song=quote_title(html.escape(song_name(job))))
           if job.get("lib_used") else
           T("这份谱子是电脑从我上传的图片里识别出来的，可能会认错。") if from_image(job) else T("这份谱子来自对图片或者 PDF 进行 OCR 识别，可能会有错。"))
    edit_btn = (f'<a class="btn small" href="/job/{jid}/edit" style="padding:2px 10px;font-size:14.5px;vertical-align:middle">{T("✏️ 改正谱子错误")}</a>')
    fix = (f'<div class="sv-fix">{src}'
           + T("如果发现<b>谱子本身和原谱不一样</b>，可以点 {btn} 改正，改好后 AI 示范会按改好的谱子重新做。" if job.get("score_only") else
               "如果发现<b>谱子本身和原谱不一样</b>（而不是自己唱错了），可以点 {btn} 改正，改好后会重新分析。", btn=edit_btn)
           + '</div>') if edit else ""
    # 合唱谱唱的是哪个声部（11-03）：电脑听出来更像另一个声部 → 提示、一个按钮换过来重新分析；换过的写一句按哪个声部分析的
    part_note, hint = "", job.get("part_hint")
    pname = lambda p: T(library.PART_NAMES.get(p, p))
    if hint in PART_ORDER and hint != mine and job.get("status") == "done" and recording_of(jid, job):
        part_note = (f'<div class="warnbox">{T("电脑听你的录音，更像是在唱<b>{p}</b>（和{p}的旋律对得比{q}好）。如果唱的是{p}，可以换过来重新分析：", p=pname(hint), q=pname(mine))}'
                     f'<form method="post" action="/job/{jid}/part_switch" style="display:inline;margin-left:6px"><input type="hidden" name="part" value="{hint}">'
                     f'<button class="btn small" type="submit">{T("换成{p}重新分析", p=pname(hint))}</button></form></div>')
    elif job.get("part_from") in PART_ORDER and mine and job.get("part_from") != mine:
        part_note = f'<div class="sv-fix">{T("这次按<b>{p}</b>分析（原来是{q}；电脑听录音、或者你点了换声部）。", p=pname(mine), q=pname(job["part_from"]))}</div>'
    # 顺序（和通用乐谱一致）：识谱提示 → 伴奏说明 → 播放控制 → 1=F 4/4 ♩=84 → 谱子 → 颜色图例 → 小节编号说明 → 点音提示
    return (f'{part_note}{fix}{accomp}'
            f'<div id="score-view" class="sv-box"></div>'
            f'<script>window.SCORE_VIEW = {js_data(view)};</script>'
            f'{vue_scripts()}<script src="{static_url("scoreview.js")}"></script>')


def curve_geom(d):
    """音高曲线图的几何参数：左边空多少像素、每秒多少像素（新图由分析程序写在 contour_geom.json；老图是 92 / 110）"""
    geom = {"lm": 92, "pps": 110}
    try:
        with open(os.path.join(d, "contour_geom.json"), encoding="utf-8") as fh:
            geom.update(json.load(fh))
    except (OSError, ValueError):
        pass
    return geom


def score_upload_of(jid, job):
    """当初上传的谱子文件（11-09 你要的：示范页"下载歌谱"）：PDF 原件，或截图、照片（存成 score_image.png）。
    从谱子库选的：找这首歌最早从哪一次上传识谱来的（谱子库 versions 的 source）。没有返回 None"""
    cands = [(jid, job)]
    song = library.song_by_value(DATA, job.get("lib_score") or job.get("score"))
    for v in (song or {}).get("versions") or []:
        src = str(v.get("source") or "").removeprefix("edit-")
        if re.fullmatch(r"[0-9a-f]{32}", src):
            try:
                with open(os.path.join(JOBS, src, "job.json"), encoding="utf-8") as fh:
                    cands.append((src, json.load(fh)))
            except (OSError, ValueError):
                pass
    for j, jb in cands:
        p = os.path.join(JOBS, j, jb.get("score_src") or "")
        if jb.get("score_src") and os.path.isfile(p):
            return p
    return None


@app.get("/job/{jid}/score_file")
def job_score_file(jid: str):
    """下载当初上传的谱子（score_upload_of），文件名"歌名_谱子.pdf / .png" """
    job_dir(jid)
    p = score_upload_of(jid, read_job(jid))
    if not p:
        raise HTTPException(404, "没有找到当初上传的谱子文件")
    from urllib.parse import quote
    ext = os.path.splitext(p)[1]
    name = re.sub(r'[\\/:*?"<>|\s]+', "_", song_name(read_job(jid)) + T("_谱子")) + ext
    return FileResponse(p, media_type=mimetypes.guess_type(p)[0] or "application/octet-stream",
                        headers={"Content-Disposition": f"attachment; filename=\"score{ext}\"; filename*=UTF-8''{quote(name)}"})


_DEMOS = {"t": 0.0, "items": []}


def demo_list():
    """首页"听已有的示范"下拉框（11-09）：做好的示范（只有谱子的、带原声的）[(歌名, 有没有原声, 编号), ...]，按歌名排；
    一首歌只列一个：带原声的优先，再挑新的。一分钟内不重新扫"""
    if time.time() - _DEMOS["t"] < 60:
        return _DEMOS["items"]
    best, lib = {}, dict(score_list())                      # 谱子库只读一次（song_name 每次都读）
    for jid in os.listdir(JOBS):
        try:
            with open(os.path.join(JOBS, jid, "job.json"), encoding="utf-8") as fh:
                job = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(job, dict) or not job.get("score_only") or job.get("status") != "done":
            continue
        name = (re.sub(r"（第[\d–-]+小节）$", "", job.get("title") or job.get("score_title") or "") if job.get("custom_score")
                else lib.get(job.get("score"), "")).strip()
        rank = (bool(job.get("demo_rec")), job.get("created") or 0)
        if name and (name not in best or rank > best[name][0]):
            best[name] = (rank, jid)
    _DEMOS.update(t=time.time(), items=sorted(((n, r[0], j) for n, (r, j) in best.items()), key=lambda x: (not x[1], x[0])))   # 有原声的在最上面（11-09）
    return _DEMOS["items"]


def recording_of(jid, job):
    f = os.path.join(JOBS, jid, job.get("file") or "")
    return f if job.get("file") and os.path.exists(f) else None


@app.get("/favicon.ico")
def favicon():
    """浏览器会自动来要网站小图标（标签页、收藏夹）：static/favicon.ico（16/32/48 像素，从 static/logo.svg 生成）"""
    return FileResponse(os.path.join(HERE, "static", "favicon.ico"), media_type="image/x-icon",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/svs_demo")
def svs_demo():
    """AI 歌声试听页（static/svs_demo/index.html 由 node3 上的 /data/svs/tools/make_index.py 生成）"""
    return RedirectResponse("/static/svs_demo/index.html")


# 管理员页、"我的历史"、"谱子可能写错"用的派生数据（10-30，第 21 讲"写时先算好"）：算过的记在内存里，连同算的时候
# 结果文件夹里各文件的修改时间；文件都没变就直接用，变了才重算。后台每 5 分钟把有变化的先算好（refresh_loop），
# 打开管理员页时基本都是现成的（原来 1.9 秒，大半花在每次从 notes.csv 重算分数上）。只放内存：程序一改要重启，旧的自然作废
_derived = {}


def _dir_stamp(d):
    """结果文件夹里小文件（.json、.csv、.md、.txt）的名字和修改时间；录音、音高缓存这些大文件不看"""
    try:
        return tuple(sorted((e.name, e.stat().st_mtime_ns) for e in os.scandir(d) if e.name.endswith((".json", ".csv", ".md", ".txt"))))
    except OSError:
        return None


def derived(kind, d, fn):
    """fn() 算出来的、只看结果文件夹 d 里文件的东西：d 里的文件没变就用上次算的"""
    st = _dir_stamp(d)                                       # 先记修改时间再算：算的中途文件变了，下次对不上会再算
    hit = _derived.get((kind, d))
    if hit is not None and st is not None and hit[0] == st:
        return hit[1]
    v = fn()
    if st is not None:
        _derived[(kind, d)] = (st, v)
    return v


def _job_summary(jid):
    try:
        d = job_dir(jid)
    except HTTPException:
        return None
    s = derived("summary", d, lambda: _calc_job_summary(jid))
    return dict(s) if s else s                               # 调用的地方可能往里加东西，给一份副本


def _calc_job_summary(jid):
    try:
        job = read_job(jid)
        d = job_dir(jid)
    except HTTPException:
        return None
    s = history.summary_of(d, job, score_title(job))
    try:
        import summary
        rh = next((m for m in summary.metrics(d) if m[0] == "节奏"), None)
    except Exception:                                        # noqa: BLE001
        rh = None
    s["rhythm"] = (rh[1], rh[3]) if rh else None
    try:
        import summary
        s["rok"], s["rn"] = summary.rhythm_score(d)              # 节奏准的音（和"唱准的音"同一个思路）
    except Exception:                                        # noqa: BLE001
        s["rok"], s["rn"] = 0, 0
    return s


# 历史表、管理员页共用的几格。报告以音准、节奏为主，速度次要（放最后、灰色）
def _pct_html(s):
    """唱准一格：10-28 起是唱准的分数（超过 95 绿、85–95 黄、不到 85 红，10-30）；测到的音太少、没有分数的，还是唱准的音的比例"""
    if not s or s.get("pct") is None:
        return "—"
    import summary
    if s.get("zhun") is not None:
        return f'<b style="color:{summary.score_color(s["zhun"])}">{T("{v} 分", v=s["zhun"])}</b>'   # 三档颜色（10-30）
    return f'<b style="color:{"#2b8a3e" if s["pct"] >= summary.pct(summary.GREEN) else "#d9480f"}">{s["pct"]}%</b>（{s["ok"]}/{s["n"]}）'


def _tune_text(s):
    """唱稳一格：10-28 起是唱稳的分数；没有分数的还写"调很稳 / 有小节偏几个半音" """
    if not s or not s.get("n"):
        return ""
    if s.get("doubt"):                                       # 谱子可能选错：没打分（10-28）
        return T("谱子可能选错，没打分")
    if s.get("wen") is not None:
        import summary
        return f'<b style="color:{summary.score_color(s["wen"])}">{T("{v} 分", v=s["wen"])}</b>'
    return T("调很稳") if s["worst"] <= 0.7 else T("有小节偏 {x} 半音", x=f"{s['worst']:.2f}")


def _rhythm_pct(s):
    """节奏准的音的百分比；测不出来是 None"""
    return round(100 * s["rok"] / s["rn"]) if s and s.get("rn") else None


def _rhythm_html(s):
    """节奏一格：上面是长短准的分数（和唱准、唱稳一样写"分"、一样三档颜色，11-04 你定的：原来写"95%（98/103）"，旁边却是"91 分"；
    几个音里几个准放在鼠标停留的提示里），下面小字是长短 / 长音的结论"""
    if (s or {}).get("doubt"):                               # 谱子可能选错：节奏也不给分（10-28）
        return "—"
    pct, r = _rhythm_pct(s), (s or {}).get("rhythm")
    import summary
    out = (f'<b style="color:{summary.score_color(pct)}" title="{s["rok"]}/{s["rn"]}">{T("{v} 分", v=pct)}</b>') if pct is not None else ""
    if r:
        out += (f'<br>' if out else "") + f'<small style="color:{"#2b8a3e" if r[1] == "ok" else "#d9480f"}">{html.escape(T(r[0]))}</small>'
    return out or "—"


def _speed_html(s):
    v = (s or {}).get("speed")
    return f'<span class="muted">{v}</span>' if v else ""


@app.get("/me", response_class=HTMLResponse)
def my_history(request: Request, key: str = ""):
    """我的历史：这台浏览器上传过的结果。?key=<编号> 用来在别的手机上接上（把编号写进那台手机的 cookie）"""
    if key and history.SID.match(key) and is_admin_browser(request):
        # 管理员的浏览器打开钥匙链接：不切换身份（10-19）——别人的转到只读查看，自己的直接看自己的历史
        if key == getattr(request.state, "sid", ""):
            return RedirectResponse("/me", status_code=303)
        return RedirectResponse(f"/admin/view/{key}?from=key", status_code=303)
    if key and history.SID.match(key):
        resp = RedirectResponse("/me", status_code=303)
        resp.set_cookie(SID_COOKIE, key, max_age=10 * 365 * 86400, samesite="lax", httponly=True)
        resp.set_cookie(VIAKEY_COOKIE, "1", max_age=10 * 365 * 86400, samesite="lax", httponly=True)
        return resp
    return page(T("我的历史"), history_body(getattr(request.state, "sid", "")))


def history_body(sid, readonly=False):
    """"我的历史"的内容。readonly：管理员"只读查看"（不显示起名字、钥匙链接）"""
    rec = history.load(DATA, sid)
    jobs = []
    for j in person_jobs(sid):                               # 同一台设备上别的浏览器（比如微信里）传的也算
        try:
            jobs.append((j, read_job(j)))
        except (HTTPException, OSError, ValueError):
            pass
    dups = dup_map(jobs)                                     # 同一个录音传了几次：后传的标"重复上传"，不画进进步曲线
    items = [x for x in (_job_summary(j) for j, _ in jobs) if x]
    items.sort(key=lambda x: x["created"])
    when_of = {x["jid"]: time.strftime("%m-%d %H:%M", time.localtime(x["created"])) for x in items}
    name = html.escape(rec.get("name") or "")
    rows = ""
    # 按歌分成一块一块（10-19 你要的）：每首歌一张卡片，里面同一首歌的每次练习按时间从早到晚；最近练过的歌在最前面；
    # 进步曲线放在这首歌的卡片里（重复上传的不画）
    job_of = dict(jobs)
    songs = {}
    for x in items:
        k = song_key(job_of.get(x["jid"], {})) or history.norm_title(x["title"])
        songs.setdefault(k, []).append(x)
    blocks = ""
    for v in sorted(songs.values(), key=lambda v: -v[-1]["created"]):
        rows = ""
        for x in reversed(v):                                # 表格里最新的一次在最上面（10-24 你要的）；上面的折线图还是从左到右按时间
            when = time.strftime("%m-%d %H:%M", time.localtime(x["created"]))
            dupt = (f'<span class="muted" title="{T("和那一次是同一个录音文件")}">' + T("重复上传（同 {when}）", when=when_of.get(dups[x["jid"]], T("以前"))) + '</span>') if x["jid"] in dups else ""
            ns = not_self_text(job_of.get(x["jid"], {}))     # 不是本人的录音（11-09）：注明，不画进进步曲线
            dupt = (f'<b class="notself">{ns}</b>' + ("<br>" if dupt else "") + dupt) if ns else dupt
            extra = T("；").join(t for t in (T(x.get("kind")) if x.get("kind") else "", T("有伴奏") if x["accomp"] else "") if t)
            rows += (f'<tr><td><input type="checkbox" name="pick" value="{x["jid"]}"></td>'
                     f'<td><a href="/job/{x["jid"]}">{when}</a></td><td>{extra}{"<br>" if extra and dupt else ""}{dupt}</td>'
                     f'<td>{_pct_html(x)}</td><td>{_tune_text(x)}</td><td>{_rhythm_html(x)}</td><td>{_speed_html(x)}</td></tr>')
        use = [x for x in v if x["pct"] is not None and x["jid"] not in dups and not job_of.get(x["jid"], {}).get("not_self")]
        scored = all(x.get("zhun") is not None for x in use)  # 都有唱准的分数就画分数（10-28）
        pts = [(x["created"], x["zhun"] if scored else x["pct"]) for x in use]
        trend = (f'<div class="trend">{history.trend_svg(pts, unit="" if scored else "%")}</div>') if len(pts) >= 2 else ""
        title = re.sub(r"（来自谱子截图）|\(from a score photo\)", "", v[-1]["title"]).strip() or v[-1]["title"]
        blocks += (f'<div class="card hist-song"><h2>{html.escape(title)}<span>{T("{n} 次", n=len(v))}</span></h2>{trend}'
                   f'<div class="tbl-wrap"><table class="hist"><tr><th></th><th>{T("时间")}</th><th>{T("说明")}</th><th>{T("唱准")}</th><th>{T("唱稳")}</th><th>{T("节奏")}</th>'
                   f'<th class="muted">{T("速度（拍/分）")}</th></tr>{rows}</table></div></div>')
    own_part = "" if readonly else f"""<div class="card"><form method="post" action="/me/name" class="pl-bar"><label>{T("给自己起个名字（可不填）")}
<input type="text" name="name" maxlength="20" value="{name}" style="width:10em;display:inline-block;margin-left:6px"></label>
<button class="btn small" type="submit">{T("保存")}</button></form>
</div>
<div class="card keep" id="keep"><h2>{T("📌 保存好你的历史链接")}</h2>
<p>{T("换了手机、清了微信缓存、换了浏览器，网站就认不出你了。<b>把下面这个链接存好</b>，以后点它就能接上你的全部历史：")}</p>
<div class="keep-link"><input type="text" readonly value="{SITE_URL}/me?key={sid}" id="keeplink" onclick="this.select()">
<button class="btn" type="button" id="keepcopy">{T("复制链接")}</button></div>
<ol class="keep-steps">{T("<li>点<b>复制链接</b>；</li><li>打开微信，发给<b>文件传输助手</b>（或者存到微信<b>收藏</b>里）；</li><li>以后找不到历史了，<b>在微信里</b>点这个链接就行。不要复制到手机自带的浏览器里打开（可能会被拦下来）。</li>")}</ol>
<div class="hint">{T("这个链接等于你的钥匙，<b>只给自己用，别发给别人、别发到群里</b>：别人点了，网站就会把那个人当成你——能看到你的全部录音，那个人以后上传的也会算到你名下。")}</div></div>
<script>(function(){{ var b = document.getElementById('keepcopy'), i = document.getElementById('keeplink'); if (!b) return;
b.addEventListener('click', function(){{ i.select(); var ok = false;
  try {{ if (navigator.clipboard && window.isSecureContext) {{ navigator.clipboard.writeText(i.value); ok = true; }} else ok = document.execCommand('copy'); }} catch (e) {{}}
  b.textContent = ok ? T('已复制 ✓') : T('请长按上面的链接复制'); setTimeout(function(){{ b.textContent = T('复制链接'); }}, 2500); }}); }})();</script>"""
    demos = demo_rows(sid)
    seps = demo_rows(sid, "seps")                            # 只分离伴奏和人声的（11-01）
    who_h = T("{name}的历史", name=name) if name else (T("这个人的历史") if readonly else T("我的历史"))
    if items:
        sub = (T("你上传过的结果，共 {n} 次", n=len(items)) + (T("；另有 {n} 个 AI 示范（只上传了谱子）", n=len(demos)) if demos else "")
               + (T("；另有 {n} 次伴奏分离", n=len(seps)) if seps else "") + T('。勾选两次点"对比"，可以看每一小节的变化。'))
    elif seps:
        sub = T("还没有上传过练习录音；伴奏分离（和 AI 示范）在下面。")
    else:
        sub = T("还没有上传过录音；有 {n} 个 AI 示范（只上传了谱子），在下面。", n=len(demos)) if demos else T("还没有上传过。")
    body = f"""<h1>{who_h}</h1>
<div class="sub">{sub}</div>
{own_part}
<form method="get" action="/compare" id="cmp">
{blocks or ('' if demos or seps else f'<div class="card"><p>{T("还没有上传过。")}</p></div>')}
<div class="card cmp-bar" id="cmpbar"{'' if items else ' hidden'}><button class="btn" type="submit" id="cmpbtn" disabled>{T("对比勾选的两次")}</button><span class="hint" id="cmphint" style="display:inline;margin-left:10px">{T("勾选两次（同一首歌的最有意义），看每一小节的变化。点时间打开那一次的结果。")}</span></div></form>
<script>
(function(){{var f=document.getElementById('cmp'),b=document.getElementById('cmpbtn'),bar=document.getElementById('cmpbar'),h=document.getElementById('cmphint');function u(){{var c=f.querySelectorAll('input[name=pick]:checked');b.disabled=c.length!==2;if(bar)bar.classList.toggle('pinned',c.length>0);if(h)h.textContent=c.length===1?T('再勾一次'):(c.length===2?T('点按钮看两次的对比'):(c.length>2?T('只能勾两次'):T('勾选两次（同一首歌的最有意义），看每一小节的变化。点时间打开那一次的结果。')));}}
f.addEventListener('change',u);f.addEventListener('submit',function(e){{var c=f.querySelectorAll('input[name=pick]:checked');if(c.length!==2){{e.preventDefault();return;}}
e.preventDefault();location.href='/compare?a='+c[0].value+'&b='+c[1].value;}});}})();
</script>{demo_card(demos)}{sep_card(seps)}"""
    return body


def demo_rows(sid, key="demos"):
    """这个人（和连在一起的浏览器）只上传了谱子的 AI 示范（key="seps"：只分离伴奏和人声的）：[(编号, job)]，新的在前"""
    out = []
    if not history.SID.match(sid or ""):
        return out
    for x in {sid} | linked_sids(sid):
        for j in history.load(DATA, x).get(key, []):
            try:
                out.append((j, read_job(j)))
            except (HTTPException, OSError, ValueError):
                pass
    return sorted(out, key=lambda t: -t[1].get("created", 0))


def demo_card(demos):
    """"我的历史"最下面：AI 示范（只上传了谱子）"""
    if not demos:
        return ""
    def state(j, jb):
        if jb.get("status") == "ocr":
            return T("正在识谱")
        st = svs_info(j).get("status")
        return T("示范做好了") if st == "done" else T("正在生成") if st in ("pending", "working") else "—"
    rows = "".join(f'<tr><td><a href="/job/{j}">{time.strftime("%m-%d %H:%M", time.localtime(jb.get("created", 0)))}</a></td>'
                   f'<td><a href="/job/{j}">{quote_title(html.escape(song_name(jb)))}</a></td><td>{state(j, jb)}</td></tr>' for j, jb in demos)
    return (f'<div class="card hist-song"><h2>{T("AI 示范（只上传了谱子）")}<span>{T("{n} 个", n=len(demos))}</span></h2>'
            f'<div class="hint" style="margin-top:0">{T("没有录音，只有电脑按谱子唱的示范（普通 AI 声音、电子人声、钢琴），可以听、可以下载。")}</div>'
            f'<div class="tbl-wrap"><table class="hist"><tr><th>{T("时间")}</th><th>{T("曲目")}</th><th>{T("示范")}</th></tr>{rows}</table></div></div>')


def sep_card(seps):
    """"我的历史"最下面：只分离伴奏和人声的（11-01）"""
    if not seps:
        return ""
    def state(jb):
        st = jb.get("status")
        tr = jb.get("tool") == "transpose"                   # 移调；分钢琴和分伴奏一样叫"分好了""正在分离"
        return (T("移好了") if tr else T("分好了")) if st == "done" else (T("正在移调") if tr else T("正在分离")) if st in ("queued", "running") else T("没有成功")

    def what(jb):
        return {"transpose": T("歌曲移调"), "piano": T("分离钢琴和其他乐器")}.get(jb.get("tool"), T("分离伴奏和人声"))
    rows = "".join(f'<tr><td><a href="/job/{j}">{time.strftime("%m-%d %H:%M", time.localtime(jb.get("created", 0)))}</a></td>'
                   f'<td>{what(jb)}</td><td><a href="/job/{j}">{html.escape(tool_label(jb))}</a></td><td>{state(jb)}</td></tr>' for j, jb in seps)
    return (f'<div class="card hist-song"><h2>{T("音频工具")}<span>{T("{n} 个", n=len(seps))}</span></h2>'
            f'<div class="hint" style="margin-top:0">{T("首页“音频工具”里分离伴奏和人声、歌曲移调、分离钢琴的：都可以听、可以下载。不是练习，不算进上面的记录。")}</div>'
            f'<div class="tbl-wrap"><table class="hist"><tr><th>{T("时间")}</th><th>{T("做了什么")}</th><th>{T("文件")}</th><th>{T("状态")}</th></tr>{rows}</table></div></div>')


@app.post("/job/{jid}/claim")
def job_claim(jid: str, request: Request):
    """以前（没有"我的历史"之前）上传的结果：拿着链接的人可以把它记到自己名下"""
    job = read_job(jid)
    job_dir(jid)
    sid = getattr(request.state, "sid", "")
    if not job.get("owner") and history.SID.match(sid or ""):
        write_job(jid, owner=sid)
        history.add(DATA, sid, jid)
    return RedirectResponse(f"/job/{jid}", status_code=303)


@app.post("/me/name")
def my_name(request: Request, name: str = Form("")):
    history.set_name(DATA, getattr(request.state, "sid", ""), name)
    return RedirectResponse("/me", status_code=303)


@app.get("/compare", response_class=HTMLResponse)
def compare(a: str = "", b: str = ""):
    """两次结果并排：每小节的偏移和准的比例，哪里进步了、哪里退步了"""
    xa, xb = _job_summary(a), _job_summary(b)
    if not xa or not xb:
        raise HTTPException(404, "没有这两次结果")
    if xa["created"] > xb["created"]:
        xa, xb = xb, xa                                      # 早的在左、晚的在右
    same = history.norm_title(xa["title"]) == history.norm_title(xb["title"])
    one_rec = same and pitch_sig(xa["jid"]) and pitch_sig(xa["jid"]) == pitch_sig(xb["jid"])
    def head(x, tag):
        pct = f"{x['pct']}%（{x['ok']}/{x['n']}）" if x["pct"] is not None else "—"
        score = T("谱子可能选错，没打分") if x.get("doubt") else (f'{T("唱准")} <b>{T("{v} 分", v=x["zhun"])}</b> · {T("唱稳")} <b>{T("{v} 分", v=x["wen"])}</b>' if x.get("zhun") is not None
                 else f'{T("唱准的音")} <b>{pct}</b>')                # 10-28 起看唱准、唱稳的分数
        return (f'<div class="cmp-h"><div class="tl">{T(tag)}</div><a href="/job/{x["jid"]}">{html.escape(x["title"])}</a><br>'
                f'{time.strftime("%Y-%m-%d %H:%M", time.localtime(x["created"]))}<br>{score}'
                + (f'<br>{T("速度")} {T(x["speed"]) if isinstance(x["speed"], str) else x["speed"]}' if x["speed"] else "") + '</div>')
    rows = ""
    for bar, ps, x, y, change in history.compare_rows(xa, xb):
        cell = lambda v: (T("{off}　{ok}/{n} 准", off=history.fmt_off(v["off"]), ok=v["ok"], n=v["n"]) if v and v["n"] else (T("没测到") if v else "—"))
        cls = {"好多了": "up", "好一些": "up", "差了不少": "down", "差了一些": "down"}.get(change, "")
        rows += f'<tr><td>{bar}{T("（第 {n} 遍）", n=ps) if ps > 1 else ""}</td><td>{cell(x)}</td><td>{cell(y)}</td><td class="{cls}">{T(change)}</td></tr>'
    ups = sum(1 for r in history.compare_rows(xa, xb) if r[4] in ("好多了", "好一些"))
    downs = sum(1 for r in history.compare_rows(xa, xb) if r[4] in ("差了不少", "差了一些"))
    verdict = ""
    if xa.get("zhun") is not None and xb.get("zhun") is not None:   # 10-28 起比唱准的分数
        diff = xb["zhun"] - xa["zhun"]
        verdict = (T("后一次比前一次唱准多了 {n} 分", n=diff) if diff > 0 else T("后一次比前一次唱准少了 {n} 分", n=-diff) if diff < 0 else T("两次唱准一样")) + \
            T("；{up} 个小节进步，{down} 个小节退步。", up=ups, down=downs)
    elif xa["pct"] is not None and xb["pct"] is not None:
        diff = xb["pct"] - xa["pct"]
        verdict = (T("后一次比前一次唱准的音多了 {n} 个百分点", n=diff) if diff > 0 else T("后一次比前一次少了 {n} 个百分点", n=-diff) if diff < 0 else T("两次唱准的比例一样")) + \
            T("；{up} 个小节进步，{down} 个小节退步。", up=ups, down=downs)
    if one_rec:
        sub = T("<b>这两次是同一个录音文件传了两次</b>，测出来的数据一模一样，所以没有变化；想看进步，请重新唱一遍再传。")
    else:
        sub = (T("同一首歌的两次。") if same else T("<b>注意：两次不是同一首歌</b>，小节号对不上，只能比总体。")) + verdict
    body = f"""<h1>{T("两次对比")}</h1>
<div class="sub">{sub}</div>
<div class="card"><div class="cmp-heads">{head(xa, "前一次")}{head(xb, "后一次")}</div></div>
<div class="card"><h2>{T("每一小节")}</h2><div class="hint">{T('偏移：这一小节整体比谱子高（+）或低（−）了几个半音，超过 ±0.70 标 ⚠️；"准"是扣掉附近整体偏移后唱准的音数。')}</div>
<table class="hist"><tr><th>{T("小节")}</th><th>{T("前一次")}</th><th>{T("后一次")}</th><th>{T("变化")}</th></tr>{rows}</table></div>
<div style="margin:10px 0"><a class="btn gray" href="/me">{T("返回我的历史")}</a></div>"""
    return page(T("两次对比"), body)


@app.get("/job/{jid}/svs")
def job_svs(jid: str):
    job_dir(jid)
    return svs_info(jid)


@app.post("/job/{jid}/svs_pick")
async def job_svs_pick(jid: str, request: Request):
    """记一下大家听示范时选了哪个声音（看哪些声音受欢迎）：追加到 DATA/svs_picks.jsonl"""
    job_dir(jid)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    voice = str(body.get("voice", ""))[:20]
    with open(os.path.join(DATA, "svs_picks.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"jid": jid, "voice": voice, "t": time.time()}, ensure_ascii=False) + "\n")
    return {"ok": True}


@app.post("/job/{jid}/svs_one")
async def job_svs_one(jid: str, request: Request):
    """换"1"的高度（10-23）：某个 AI 声音按网页上选的高度（mine 我唱的 / high 调号女声 / low 调号男声低一组）重做一份。
    原来就是这个高度的、已经做好的，直接说好了；没有就放一个 svs_var_ 请求给后台程序（歌声合成/svs_worker.py），网页去轮询 /svs"""
    d = job_dir(jid)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    fid, one, lyr = str(body.get("voice", "")), str(body.get("one", "")), bool(body.get("lyr"))
    if not SVS_ONE.fullmatch(one) or not re.fullmatch(r"[a-z]{2,10}", fid):
        raise HTTPException(400, "参数不对")
    try:
        with open(os.path.join(d, "svs_status.json"), encoding="utf-8") as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        raise HTTPException(409, "示范还没有做好")
    v = next((x for x in st.get("voices", []) if x["id"] == fid), None)
    lazy = v is None and any(x["id"] == fid for x in st.get("lazy", []))   # 一开始没做的声音（10-23）
    if lazy:
        v = next(x for x in st["lazy"] if x["id"] == fid)
    job = read_job(jid)
    score = score_path(jid, job)
    if not v or not v.get("voice") or (lyr and not v.get("lyr") and (v["voice"] in SVS_ONLY_SOLFEGE or not score_lyrics(score or "").strip("-_ "))):
        raise HTTPException(400, "这个声音换不了高度")
    default = one == svs_default_one(v, score_edit.sung_one(d))
    if default and not lazy and (not lyr or v.get("lyr")):
        return {"ok": True, "ready": True}                  # 原来就有的那一份
    midi = v["one_midi"] if (lazy and default) else svs_one_midi(jid, job, one)
    if midi is None or not score or not os.path.exists(score):
        raise HTTPException(400, "算不出这个高度")
    base = lazy and default and not lyr                     # 没做的声音按原来的高度做：就是它本来的那一份
    name = f"{fid}_base" if base else f"{fid}_{one}" + ("_lyr" if lyr else "")
    if os.path.exists(os.path.join(d, f"demo_{fid}.mp3" if base else f"demo_{name}.mp3")):
        return {"ok": True, "ready": True}
    req_p = os.path.join(d, f"svs_var_{name}.json")
    if os.path.exists(req_p):                                # 已经排着（比如后台补做的）：挪到最前面（后台最后点的先做，按文件时间）
        try:
            os.utime(req_p)
        except OSError:
            pass
    else:
        made = [f for f in os.listdir(d) if f.startswith("svs_var_") or re.fullmatch(r"demo_[a-z]+_(mine|high|low|[ud]\d+)(_lyr)?\.mp3", f)]
        if len(made) >= SVS_VAR_MAX:
            raise HTTPException(429, "这次结果换高度的次数太多了")
        req = {"id": fid, "voice": v["voice"], "one": one, "one_midi": midi, "lyrics": lyr, "base": base, "score": os.path.abspath(score), "created": time.time()}
        if job.get("has_accomp") and os.path.exists(os.path.join(d, "vocals.mp3")):
            req["audio"] = os.path.join(d, "vocals.mp3")
        with open(req_p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(req, fh, ensure_ascii=False)
        os.replace(req_p + ".tmp", req_p)
    return {"ok": True, "pending": True}


@app.get("/job/{jid}/demo/{which}")
def job_demo(jid: str, which: str, dl: str = ""):
    """AI 示范的 MP3（fixed = 固定的 AI 歌手，clone = 克隆本人的声音）。dl=1：当附件下载（10-20），文件名是 曲名_声音_唱谱（或唱词）.mp3"""
    d = job_dir(jid)
    if not re.fullmatch(r"[a-z0-9_]{2,20}", which):                # 换了高度的带数字：qixuan_d2_lyr
        raise HTTPException(404, "没有这个文件")
    p = os.path.join(d, f"demo_{which}.mp3")
    if not os.path.exists(p):
        raise HTTPException(404, "还没有生成")
    if not dl:
        return FileResponse(p, media_type="audio/mpeg")
    from urllib.parse import quote
    base = which[:-4] if which.endswith("_lyr") else which
    label = next((v["label"] for v in svs_info(jid).get("voices", []) if v["id"] == base), base)
    name = re.sub(r'[\\/:*?"<>|\s]+', "_", f"{song_name(read_job(jid))}_{label}{T('_唱词') if which.endswith('_lyr') else T('_唱谱')}") + ".mp3"
    return FileResponse(p, media_type="audio/mpeg", headers={"Content-Disposition": f"attachment; filename=\"demo.mp3\"; filename*=UTF-8''{quote(name)}"})


@app.get("/job/{jid}/sep/{which}")
def job_sep_file(jid: str, which: str, dl: str = ""):
    """只分离伴奏和人声的结果（11-01）：accomp = 伴奏、vocals = 人声、orig = 上传的原文件（11-03）。
    dl=1：当附件下载，文件名是 原文件名_伴奏.mp3 / 原文件名.扩展名"""
    d = job_dir(jid)
    if which not in ("accomp", "vocals", "orig", "shift", "piano", "rest"):
        raise HTTPException(404, "没有这个文件")
    job = read_job(jid)
    if which == "orig":
        if not (job.get("sep_only") or job.get("demo_rec")) or not job.get("file"):   # 示范的原声也能下载（11-09）
            raise HTTPException(404, "没有这个文件")
        p = os.path.join(d, os.path.basename(job["file"]))
        mt = mimetypes.guess_type(p)[0] or "application/octet-stream"
    elif which == "shift":                                   # 歌曲移调的结果（11-09）
        p, mt = os.path.join(d, "shifted.mp3"), "audio/mpeg"
    elif which in ("piano", "rest"):                         # 分离钢琴的结果（11-09）
        p, mt = os.path.join(d, f"sep_{which}.mp3"), "audio/mpeg"
    else:
        p, mt = os.path.join(d, f"sep_{which}.mp3"), "audio/mpeg"
    if not os.path.exists(p):
        raise HTTPException(404, "还没有生成")
    if not dl:
        return FileResponse(p, media_type=mt)
    from urllib.parse import quote
    name = sep_file_name(job, which)
    ext = os.path.splitext(p)[1]
    return FileResponse(p, media_type=mt, headers={"Content-Disposition": f"attachment; filename=\"{which}{ext}\"; filename*=UTF-8''{quote(name)}"})


@app.get("/job/{jid}/audio")
def job_audio(jid: str):
    """这次的录音（MP3），结果页上回放用；30 天后和结果一起删除。
    有伴奏的录音放分离出来的人声（vocals.mp3）：听自己唱的时候不被钢琴盖住（规则：分析用什么，回放就放什么）"""
    d = job_dir(jid)
    job = read_job(jid)
    f = recording_of(jid, job)
    for name in ("play.mp3", "vocals.mp3"):                 # 人声 + 轻钢琴 → 只有人声 → 原录音（示范的原声放原样，11-09）
        if job.get("has_accomp") and not job.get("demo_rec") and os.path.exists(os.path.join(d, name)):
            f = os.path.join(d, name)
            break
    if not f:
        raise HTTPException(404, "这次的录音没有保留")
    return FileResponse(f, media_type="audio/mpeg" if f.endswith(".mp3") else None)


DOUBT_OK = os.path.join(DATA, "doubt_ok.json")     # 管理员对照原谱确认过没写错的音：{歌: [[小节, 第几个有音高的音, 谱上的音], ...]}（10-27）


def _doubt_ok():
    try:
        with open(DOUBT_OK, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def doubt_positions(found, data):
    """可能写错的音 → 加上在这份谱子里的位置（bi、ni，从 0 数）；这份谱子这个位置已经不是那个音了（改过了）的不要"""
    import score_doubt
    out, bars = [], data.get("bars") or []
    for x in found:
        if x["bar"] > len(bars):
            continue
        notes = bars[x["bar"] - 1]["notes"]
        pitched = [i for i, n in enumerate(notes) if n.get("d") != "0"]
        if x["k"] > len(pitched):
            continue
        n = notes[pitched[x["k"] - 1]]
        semi = score_doubt.DEG.get(n.get("d"), 0) + {"#": 1, "b": -1}.get(n.get("acc") or "", 0) + 12 * int(n.get("oct") or 0)
        if semi == score_doubt.semitone(x["label"]):
            out.append(dict(x, bi=x["bar"] - 1, ni=pitched[x["k"] - 1]))
    return out


_doubt_memo = [None, None]


def _doubt_stamp():
    """doubt_groups 用到的文件的修改时间：每个结果的 job.json、notes.csv、voice.json，历史、设备文件（认人），谱子库，确认过没写错的记录"""
    out = []
    for j in sorted(os.listdir(JOBS)):
        for f in ("job.json", "notes.csv", "voice.json"):
            try:
                out.append((j, f, os.stat(os.path.join(JOBS, j, f)).st_mtime_ns))
            except OSError:
                pass
    for sub in (os.path.join(DATA, "history"), DEVICES, os.path.join(DATA, "library", "songs")):
        try:
            out.append(tuple(sorted((e.name, e.stat().st_mtime_ns) for e in os.scandir(sub))))
        except OSError:
            out.append(None)
    try:
        out.append(os.stat(DOUBT_OK).st_mtime_ns)
    except OSError:
        out.append(None)
    return tuple(out)


def doubt_groups():
    """谱子可能写错的音（score_doubt.py，10-27）：{歌: (曲名, 最近一次结果的编号, [可能写错的音...])}。
    每首歌每个人用最近一次分析完的结果；管理员确认过没写错的、谱子库里现在那一版这个位置已经改成别的音的，不列。
    要翻所有结果、认人（1 秒多）：用到的文件都没变就用上次算的（10-30）"""
    st = _doubt_stamp()
    if _doubt_memo[0] != st:
        _doubt_memo[:] = [st, _doubt_groups()]
    return _doubt_memo[1]


def _doubt_groups():
    import score_doubt
    latest = {}
    for jid in os.listdir(JOBS):
        try:
            job = read_job(jid)
        except Exception:                                    # noqa: BLE001
            continue
        if job.get("status") != "done" or job.get("score_only") or job.get("sep_only") or job.get("trial_of"):
            continue
        key = song_key(job)
        if not key:
            continue
        who = person_key(job.get("owner")) or jid
        cur = latest.setdefault(key, {}).get(who)
        if cur is None or job.get("created", 0) > cur[0]:
            latest[key][who] = (job.get("created", 0), jid, job)
    ok = _doubt_ok()
    out = {}
    for key, people in latest.items():
        if len(people) < score_doubt.MIN_PEOPLE:
            continue
        found = score_doubt.find([(who, os.path.join(JOBS, jid)) for who, (_, jid, _) in people.items()])
        seen = {tuple(x) for x in ok.get(key, [])}
        found = [x for x in found if (x["bar"], x["k"], x["label"]) not in seen]
        lib = os.path.join(DATA, "library", "songs", key[4:] + ".score.txt") if key.startswith("lib:") else ""
        if found and lib and os.path.exists(lib):
            try:
                found = doubt_positions(found, score_edit.score_json(lib))
            except Exception:                                # noqa: BLE001
                pass
        if found:
            _, jid, job = max(people.values(), key=lambda x: x[0])
            out[key] = (score_title(job), jid, found)
    return out


def doubts_for_editor(job, data):
    """这首歌可能写错的音，换成编辑器里的位置；谱子这个位置已经改成别的音了的不列"""
    key = song_key(job)
    if not key:
        return []
    try:
        return doubt_positions(doubt_groups().get(key, (None, None, []))[2], data)
    except Exception:                                        # noqa: BLE001
        return []


def doubts_confirmed(job, data):
    """管理员确认谱子无误时：这首歌现在列着的"可能写错"的音（这份谱子里还是那个音的），记成确认过没写错，以后不再列（10-27）"""
    key = song_key(job)
    found = doubts_for_editor(job, data)
    if not key or not found:
        return 0
    ok = _doubt_ok()
    have = {tuple(x) for x in ok.get(key, [])}
    ok[key] = [list(x) for x in have | {(x["bar"], x["k"], x["label"]) for x in found}]
    with open(DOUBT_OK + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(ok, fh, ensure_ascii=False)
    os.replace(DOUBT_OK + ".tmp", DOUBT_OK)
    return len(found)


def edit_data(jid, job, p=None):
    """编辑器打开时给的谱子（保存时也拿它比有没有改，10-27）"""
    d = os.path.join(JOBS, jid)
    data = score_edit.score_json(p or score_path(jid, job))
    if job.get("custom_score") and job.get("visual"):        # 识谱来的：编辑整首（只唱了一部分时，结果页上只显示唱的那几小节）
        full = os.path.join(d, f"_full_{secrets.token_hex(4)}.score.txt")
        sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
        import score_ocr  # noqa: E402
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(score_ocr.visual_to_score(job.get("title") or "", job.get("key") or "C",
                                               float(job.get("beats_per_bar") or 4), int(job.get("tempo") or 0), job["visual"])[0])
        try:
            data = score_edit.score_json(full)
        finally:
            os.remove(full)
    return data


@app.get("/job/{jid}/edit", response_class=HTMLResponse)
def job_edit(jid: str, request: Request):
    """谱子编辑器：纠正识谱认错的谱子"""
    d = job_dir(jid)
    job = read_job(jid)
    p = score_path(jid, job)
    if job.get("status") not in ("done", "error") or not p or not os.path.exists(p):
        return RedirectResponse(f"/job/{jid}", status_code=303)
    data = edit_data(jid, job, p)
    has_audio = "true" if recording_of(jid, job) else "false"
    pages = page_imgs(jid, job) if from_image(job) else ""
    orig = (f'<details class="ed-orig"><summary>{T("对照原谱（点开）")}</summary>{pages}</details>' if pages else "")
    body = f"""<h1>{T("改正谱子错误")}</h1>
<div class="sub">{T("纠正识谱认错的地方（音高、高低音点、时值、小节）。改完保存，会用改好的谱子重新分析这段录音，并把它作为一份参考加进谱库。")}</div>
{orig}
<div class="card"><div id="editor"></div></div>
<script>window.EDITOR = {{"jid": "{jid}", "score": {js_data(data)}, "hasAudio": {has_audio}, "fromImage": {"true" if from_image(job) and ocr_enabled() else "false"}, "scoreOnly": {"true" if job.get("score_only") else "false"}, "isAdmin": {"true" if is_admin_browser(request) else "false"}, "doubts": {js_data(doubts_for_editor(job, data))}}};</script>
{vue_scripts()}<script src="{static_url("editor.js")}"></script>"""
    return page(T("改正谱子错误"), body)


def _page_files(jid, job):
    d = os.path.join(JOBS, jid)
    return [n for n in (job.get("pages") or ["score_image.png"]) if re.fullmatch(r"[\w\-.]+\.png", n) and os.path.exists(os.path.join(d, n))]


@app.get("/job/{jid}/score_lines")
def job_score_lines(jid: str):
    """编辑器"从原谱插入一行"（10-23）：原谱每一页的图片和上面每一行文字的位置（music：八成是音符行）"""
    d = job_dir(jid)
    job = read_job(jid)
    if not from_image(job):
        raise HTTPException(400, "这份谱子不是看图识谱来的")
    sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
    import score_ocr  # noqa: E402
    from PIL import Image
    out = []
    for n, name in enumerate(_page_files(jid, job)):
        im = Image.open(os.path.join(d, name)).convert("RGB")
        lines, ch = score_ocr.page_lines(im)
        out.append({"page": n, "url": f"/job/{jid}/file/{name}", "w": im.width, "h": im.height, "ch": round(ch), "lines": lines})
    return {"pages": out}


@app.post("/job/{jid}/ocr_region")
async def job_ocr_region(jid: str, request: Request):
    """编辑器"从原谱插入一行"（10-23）：认原谱上的一块（page、top、bottom 是像素），返回认出的小节（编辑器的格式）。
    和整页识谱同样的模型和参数，只认这一块；算一次识谱次数。大约 15–40 秒"""
    d = job_dir(jid)
    job = read_job(jid)
    if not from_image(job) or not ocr_enabled():
        raise HTTPException(400, "这份谱子不是看图识谱来的")
    try:
        body = await request.json()
        page_i, top, bottom = int(body.get("page", 0)), int(body.get("top", 0)), int(body.get("bottom", 0))
    except (ValueError, TypeError):
        raise HTTPException(400, "参数不对")
    pages = _page_files(jid, job)
    if not (0 <= page_i < len(pages)) or bottom - top < 10:
        raise HTTPException(400, "参数不对")
    if not take_ocr_quota():
        raise HTTPException(429, T("今天的识谱次数（{n} 次）已经用完了，请明天再试，或者从谱子库里选曲目", n=OCR_DAILY_LIMIT))
    header = dict(title=job.get("title") or "", key=job.get("key") or "C", beats_per_bar=float(job.get("beats_per_bar") or 4),
                  tempo=int(job.get("tempo") or 0))

    def work():
        sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
        import score_ocr  # noqa: E402
        from PIL import Image
        im = Image.open(os.path.join(d, pages[page_i])).convert("RGB")
        crop = im.crop((0, max(0, top), im.width, min(im.height, bottom)))

        def read(fast):
            text = score_ocr.recognize_region(crop, OCR_BASE_URL, OCR_MODEL, ocr_key(), header,
                                              second=(OCR_SECOND_BASE_URL, OCR_SECOND_MODEL, ocr_key()) if OCR_SECOND_MODEL else None,
                                              max_tokens=OCR_MAX_TOKENS, think_max_tokens=OCR_THINK_MAX_TOKENS, workers=OCR_WORKERS, fast=fast)
            tmp = os.path.join(d, f"_region_{secrets.token_hex(3)}.score.txt")
            try:
                with open(tmp, "w", encoding="utf-8") as fh:
                    fh.write(text)
                bars = jianpu.parse(tmp)
                # 拍数不对的小节：拍数多了的都算；少了的，一行的第一、最后一小节可能是弱起、半小节，不算
                beats = [sum(n[3] for n in b["notes"]) for b in bars]
                bpb = score_ocr.A.bar_beats(header["beats_per_bar"])
                bad = sum(x > bpb + 1e-6 or (0 < k < len(beats) - 1 and x < bpb - 1e-6) for k, x in enumerate(beats))
                return score_edit.score_json(tmp)["bars"], bad
            finally:
                os.remove(tmp)
        bars, bad = read(True)                               # 先用快速模式（几秒钟）
        if bad:                                              # 有小节拍数不对（比如漏了一条小节线，两小节并成一个）：思考模式再认一遍，取对得多的
            try:
                bars2, bad2 = read(False)
                if bars2 and bad2 < bad:
                    bars = bars2
            except Exception:                                # noqa: BLE001
                pass
        return bars
    try:
        bars = await asyncio.to_thread(work)
    except Exception as e:                                   # noqa: BLE001
        return JSONResponse({"ok": False, "error": T("这一块没认出来：{e}", e=str(e)[:120])}, status_code=200)
    if not bars:
        return {"ok": False, "error": T("这一块里没有找到音符，换一块试试。")}
    return {"ok": True, "bars": bars}


def library_vote(jid, job, data, visual, was_library, verified):
    """给谱库投一票：识谱来的、或者谱库里大家上传的曲子（程序自带的谱子不动）。同一次结果只算最后一次修改。
    改过并保存的是人核对过的（10-26）：谱子库以它为准（只删剩一小部分的不算核对，见 library.add_version）；verified="admin"：管理员确认的（10-27）"""
    if not (job.get("custom_score") or was_library):
        return None
    m = data["meta"]
    try:
        sys.path.insert(0, os.path.join(ROOT, "看图识谱"))
        import score_ocr  # noqa: E402
        return library.add_version(DATA, m["title"], job.get("part") or "", m["key"], m["beats_per_bar"], m["tempo"], visual,
                                   f"edit-{jid}", lambda t, k, b, tp, v: score_ocr.visual_to_score(t, k, b, tp, v)[0],
                                   person=person_key(job.get("owner")), verified=verified, image=job.get("score_hash"))
    except Exception:                                        # noqa: BLE001
        return None


@app.post("/job/{jid}/score")
async def job_save_score(jid: str, request: Request):
    """编辑器保存：写谱子文件，给谱库投一票，有录音就重新分析"""
    d = job_dir(jid)
    job = read_job(jid)
    if job.get("status") not in ("done", "error"):
        return JSONResponse({"ok": False, "error": T("现在正在分析，请分析完再改")}, status_code=409)
    try:
        data, err = score_edit.clean(await request.json())
    except ValueError:
        data, err = None, "数据格式不对"
    if err:
        return JSONResponse({"ok": False, "error": score_edit.err_text(err)}, status_code=400)
    m = data["meta"]
    visual = score_edit.data_to_visual(data)
    was_library = str(job.get("score", "")).startswith("lib:")
    # 有没有改（10-27 你定的）：打开编辑器、什么都没改就点保存，不算核对过——不保存、不重新分析、谱子库不算数；
    # 管理员（打开过管理员页的浏览器）没改就保存 = 确认这份谱子是对的：谱子库以它为准，压过别人的核对和投票
    admin = is_admin_browser(request)
    try:
        before, _ = score_edit.clean(edit_data(jid, job))
        changed = before is None or score_edit.data_to_score(before) != score_edit.data_to_score(data)
    except Exception:                                        # noqa: BLE001  比不了就当改过
        changed = True
    if not changed and not admin:
        return {"ok": True, "unchanged": True}
    if not changed:
        sid = library_vote(jid, job, data, visual, was_library, "admin")
        cleared = doubts_confirmed(job, data)
        return {"ok": True, "confirmed": bool(sid), "title": m["title"], "cleared": cleared, "url": f"/job/{jid}"}
    with open(os.path.join(d, "score.txt"), "w", encoding="utf-8") as fh:
        fh.write(score_edit.data_to_score(data))
    library_vote(jid, job, data, visual, was_library, "admin" if admin else True)
    if admin:                                                # 管理员改过保存：没改的那几个"可能写错"的音也算确认过
        doubts_confirmed(job, data)
    both = [x for x, j in group_members(jid, job) if x == jid or j.get("status") in ("done", "error")]   # 同一首歌的每一次是同一份谱子：一起改
    text = score_edit.data_to_score(data)
    for x in both:
        xd = os.path.join(JOBS, x)
        if x != jid:
            with open(os.path.join(xd, "score.txt"), "w", encoding="utf-8") as fh:
                fh.write(text)
        drop_old_results(xd)                                 # 旧的分析结果作废
        xj = write_job(x, custom_score=True, score="", title=m["title"], key=m["key"], beats_per_bar=m["beats_per_bar"],
                       tempo=m["tempo"], visual=visual, score_title=m["title"], bar_from=None, bar_to=None,
                       edited=time.time(), summary2_tried=None)
        if recording_of(x, xj):
            enqueue(x)
        elif xj.get("score_only"):                           # 只有谱子：重做 AI 示范
            svs_request(x)
    return {"ok": True, "url": f"/job/{jid}"}


def ensure_summary(jid, job):
    """上线简评之前分析的结果没有简评：第一次打开时补写（约 5 秒），只试一次"""
    d = os.path.join(JOBS, jid)
    import summary as summary_mod
    old = summary_mod.load(d)
    if (old and old.get("v") == 5) or job.get("summary5_tried") or not ocr_enabled():
        return                                               # 已经是现在的写法（唱得好 / 还可以改进 / 下一步建议）
    score = score_path(jid, job)
    if not score or not os.path.exists(os.path.join(d, "report.md")):
        return
    write_job(jid, summary5_tried=True)
    try:
        import summary
        summary.write_summary(d, score, OCR_BASE_URL, OCR_MODEL, ocr_key(), timeout=60)
    except Exception:                                        # noqa: BLE001
        pass


@app.get("/job/{jid}/file/{name}")
def job_file(jid: str, name: str):
    d = job_dir(jid)
    if not re.fullmatch(r"[\w\-.]+\.(png|md|csv|txt)", name) or name in ("log.txt", "ocr_raw.txt", "job.json"):
        raise HTTPException(404, "没有这个文件")
    p = os.path.join(d, name)
    if not os.path.exists(p):
        raise HTTPException(404, "没有这个文件")
    return FileResponse(p)


@app.post("/job/{jid}/feedback")
def job_feedback(jid: str, rating: str = Form(""), text: str = Form("")):
    """保存反馈：记在这次结果里，另外追加到 DATA/feedback.jsonl（结果 30 天后删除，反馈一直留着）"""
    job_dir(jid)
    job = read_job(jid)
    rating = rating if rating in dict((v, t) for v, _, t in RATINGS) else ""
    text = text.replace("\r\n", "\n").strip()[:2000]
    old = job.get("feedback") or {}
    if (rating or text) and (rating, text) != (old.get("rating", ""), old.get("text", "")):   # 和上次交的一模一样（连点两下）不再记一遍
        fb = dict(rating=rating, text=text, time=time.time())
        write_job(jid, feedback=fb)
        d = os.path.join(JOBS, jid)
        try:  # 把当时 AI 写的总体评价一起存下来，以后对照着看错在哪里
            ai = json.load(open(os.path.join(d, "summary.json"), encoding="utf-8"))
        except (OSError, ValueError):
            ai = None
        rec = dict(fb, job=jid, nickname=job.get("nickname", ""), score=score_title(job), part=job.get("part", ""),
                   custom_score=bool(job.get("custom_score")), bars=[job.get("bar_from"), job.get("bar_to")], ai=ai,
                   when=time.strftime("%Y-%m-%d %H:%M", time.localtime(fb["time"])))
        with lock, open(os.path.join(DATA, "feedback.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return RedirectResponse(f"/job/{jid}#feedback", status_code=303)


# PDF 报告（10-30 你选的）：服务器用无界面浏览器（Playwright + Chromium，装在 /data/singing/ms-playwright）打开结果页的打印样子
# （?print=1），存成 PDF——网页和 PDF 永远一样（谱子有弧线、颜色、①②，曲线按纸宽分几段）。以前是 report_pdf.py 用 Python 另排一份
PW_BROWSERS = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/data/singing/ms-playwright")
SELF_URL = os.environ.get("SELF_URL", "http://127.0.0.1:9998")    # 网站自己（uvicorn）；不经 nginx，不进访问日志
PRINT_W = 1000                    # 打印页按多宽排（CSS 像素）；A4 左右各留 10 毫米，内容宽 190 毫米 ≈ 718 像素，缩放 718 / 1000 放进去（正文印出来约 11.5 磅）
pdf_slots = threading.Semaphore(2)   # 同时最多做两份（每份一个浏览器，几秒、两三百 MB 内存）


def print_pdf(jid, out):
    """打开 SELF_URL/job/<jid>?print=1（和下载的人同一种语言），等页面画完（window.PRINT_READY）存成 A4 的 PDF，页脚写第几页"""
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", PW_BROWSERS)
    from playwright.sync_api import sync_playwright
    lang = "en" if i18n.is_en() else "zh"
    tmp = out + ".tmp"
    with pdf_slots, sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            ctx = browser.new_context(viewport={"width": PRINT_W, "height": 1200}, extra_http_headers={"Accept-Language": "en" if lang == "en" else "zh-CN"})
            ctx.add_cookies([{"name": i18n.COOKIE, "value": lang, "url": SELF_URL}])
            pg = ctx.new_page()
            pg.emulate_media(media="print")
            pg.goto(f"{SELF_URL}/job/{jid}?print=1", wait_until="load", timeout=60000)
            pg.wait_for_function("window.PRINT_READY === true", timeout=30000)
            pg.pdf(path=tmp, format="A4", print_background=True, scale=round(718 / PRINT_W, 3),
                   margin={"top": "12mm", "bottom": "14mm", "left": "10mm", "right": "10mm"}, display_header_footer=True,
                   header_template="<span></span>",
                   footer_template='<div style="width:100%;text-align:center;font-size:9px;color:#868e96">'
                                   '<span class="pageNumber"></span> / <span class="totalPages"></span></div>')
        finally:
            browser.close()
    os.replace(tmp, out)


@app.get("/job/{jid}/report.pdf")
def job_report_pdf(jid: str):
    """完整报告：第一次下载时生成，存在任务文件夹里；结果的数据或画网页的程序比它新就重新生成"""
    d = job_dir(jid)
    job = read_job(jid)
    if job.get("status") != "done":
        raise HTTPException(404, "还没有分析完")
    out = os.path.join(d, "report_en.pdf" if i18n.is_en() else "report.pdf")
    import curve_data
    import summary
    mt = lambda f: os.path.getmtime(f) if os.path.exists(f) else 0
    newest = max([mt(os.path.join(d, f)) for f in ("job.json", "notes.csv", "report.md", "rhythm_report.md", "rhythm_notes.csv", "curve.json",
                                                    "summary.json", "summary_en.json", "vibrato.json")]
                 + [mt(__file__), mt(summary.__file__), mt(curve_data.__file__), mt(os.path.join(HERE, "i18n_en.py"))]
                 + [mt(os.path.join(HERE, "static", f)) for f in ("site.css", "jianpu.js", "curve.js", "scoreview.js", "player.js")])
    if not os.path.exists(out) or os.path.getmtime(out) < newest:
        ensure_summary(jid, job)
        try:
            print_pdf(jid, out)
        except Exception as e:                                   # noqa: BLE001
            print(f"PDF 没生成：{jid} {e}", flush=True)
            raise HTTPException(503, T("PDF 暂时生成不了，请过一会儿再试。"))
    return FileResponse(out, filename=T("视唱分析报告") + ".pdf", media_type="application/pdf")


@app.post("/job/{jid}/delete", response_class=HTMLResponse)
def job_delete(jid: str):
    d = job_dir(jid)
    if read_job(jid).get("status") == "running":
        raise HTTPException(409, "正在分析中，请分析完再删除")
    with lock:
        if jid in queue_order:
            queue_order.remove(jid)
    shutil.rmtree(d, ignore_errors=True)
    return page(T("已删除"), f'<div class="card"><div class="status ok">{T("已删除。")}</div>'
                        f'<p><a class="btn" href="/">{T("回到首页")}</a></p></div>')


# ---------------------------------------------------------------- 管理员页面（10-19）
# 只有管理员能看：nginx 对 /admin 开头的网址要用户名 + 密码（auth_basic，密码文件 /etc/nginx/singing-admin.htpasswd，管理员自己设），
# 通过后 nginx 把用户名放进 X-Admin-User 头转过来；别的网址 nginx 会把这个头清空，外面的人伪造不了。
# 内容：每个人一行的总览、最近活动、上传失败和反馈、操作记录；每个人一个标签页：每首歌一块，同一首歌的多次练习按时间一行一行。
# 操作（都先备份、记在操作记录里，可以撤销最近一次）：拆开、合并、把结果移给别人（也用来给没记名的老结果找主人）；
# "只读查看"：只读的"我的历史"，不用打开别人的钥匙链接（打开会把你的设备记成那个人的，10-19 出过）
ADMIN_UNDO = os.path.join(DATA, "admin_undo")
TRASH = os.path.join(DATA, "trash")                  # 管理员删除的结果先放这里（10-24）：能撤销，TRASH_DAYS 天后才真正删掉
TRASH_DAYS = 30
ADMIN_LOG = os.path.join(DATA, "admin_actions.jsonl")


def require_admin(request: Request):
    if not request.headers.get("x-admin-user"):
        raise HTTPException(403, "没有权限")


def admin_token():
    """管理员页上表单的暗号：别的网站骗你的浏览器提交表单时拿不到它"""
    p = os.path.join(DATA, "admin_secret")
    try:
        with open(p, encoding="utf-8") as fh:
            sec = fh.read().strip()
    except OSError:
        sec = ""
    if not sec:
        sec = secrets.token_hex(16)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(sec)
        os.chmod(p, 0o600)
    return hashlib.sha256(("admin-form:" + sec).encode()).hexdigest()[:24]


ADMIN_DEV_COOKIE = "admindev"


def admin_dev_token():
    """管理员浏览器的记号：打开过管理员页（输过密码）的浏览器都带着它；用服务器上的密钥算出来，别人伪造不了"""
    return hashlib.sha256(("admin-device:" + admin_token()).encode()).hexdigest()[:32]


def is_admin_browser(request):
    return secrets.compare_digest(request.cookies.get(ADMIN_DEV_COOKIE, ""), admin_dev_token())


def mark_admin_browser(resp):
    resp.set_cookie(ADMIN_DEV_COOKIE, admin_dev_token(), max_age=10 * 365 * 86400, samesite="lax", httponly=True)
    return resp


def check_admin_form(request, t):
    require_admin(request)
    if not secrets.compare_digest(t or "", admin_token()):
        raise HTTPException(403, "页面过期了，请刷新管理员页再操作")


def _dev_info(key):
    try:
        with open(os.path.join(DEVICES, key + ".json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _dev_text(devs):
    out = []
    for d in devs:
        i = d.get("info") or {}
        t = " ".join(x for x in (i.get("model") or "", i.get("os") or "", T(i.get("browser") or "")) if x)
        if t and t not in out:
            out.append(t)
    return "；".join(out) or "—"


def _when(t, fmt="%m-%d %H:%M"):
    return time.strftime(fmt, time.localtime(t)) if t else ""


def admin_people():
    """把所有浏览器编号按"同一个人"（linked_sids）分组；没记名的老结果（10-15 之前）单独一组。最近活动的在前。
    算的时候历史文件读过的记住、每个编号的设备只算一次（只读，算完就丢）"""
    _links.memo = {}
    try:
        with history.reading():
            return _admin_people()
    finally:
        _links.memo = None


def _admin_people():
    sids = history.all_sids(DATA)
    seen, people = set(), []
    for sid in sids:
        if sid in seen:
            continue
        group = {x for x in linked_sids(sid) if x in sids} | {sid}
        seen |= group
        recs = {x: history.load(DATA, x) for x in group}
        name = next((r.get("name") for r in recs.values() if r.get("name")), "")
        gender = next((r.get("gender") for r in recs.values() if r.get("gender")), "")
        devs, keys, per_sid = [], set(), {}
        for x, r in recs.items():
            mine = []
            for k in r.get("devices", []):
                d = _dev_info(k)
                if d:
                    mine.append(d)
                    if k not in keys:
                        keys.add(k)
                        devs.append(d)
            per_sid[x] = dict(devices=mine, jobs=len(r.get("jobs", [])), name=r.get("name") or "",
                              first=min([d.get("first", 0) for d in mine] or [0]))
        jobs = {}
        for r in recs.values():
            for j in r.get("jobs", []):
                try:
                    jobs[j] = read_job(j)
                except (HTTPException, OSError, ValueError):
                    pass
        if not jobs and not name and not any(r.get("demos") or r.get("seps") for r in recs.values()):
            continue                                         # 只打开过网站、没上传、没要过 AI 示范、没分离过、也没起名字的，不列
        main = max(group, key=lambda x: (per_sid[x]["jobs"], bool(per_sid[x]["name"])))
        demos = [j for x in group for j in history.load(DATA, x).get("demos", [])]
        seps = [j for x in group for j in history.load(DATA, x).get("seps", [])]
        people.append(dict(sids=sorted(group), main=main, per_sid=per_sid, name=name, gender=gender, devices=devs, demos=demos, seps=seps,
                           jobs=sorted(jobs.items(), key=lambda t: t[1].get("created", 0))))
    owned = {j for p in people for j, _ in p["jobs"]}
    orphans = []
    for j in os.listdir(JOBS):
        if re.fullmatch(r"[0-9a-f]{32}", j) and j not in owned:
            try:
                jb = read_job(j)
            except (HTTPException, OSError, ValueError):
                continue
            if not jb.get("owner"):
                orphans.append((j, jb))
    if orphans:
        people.append(dict(sids=[], main="", per_sid={}, name=T("（没记名的老结果）"), devices=[], orphan=True,
                           jobs=sorted(orphans, key=lambda t: t[1].get("created", 0))))
    for p in people:
        ts = [jb.get("created", 0) for _, jb in p["jobs"]]
        p["last"] = max(ts + [d.get("last", 0) for d in p["devices"]] or [0])
        p["first"] = min(ts + [d.get("first", 0) for d in p["devices"]] or [0])
        p["label"] = (p["name"] or (T("无名") + " " + p["main"][:4] if p["main"] else T("无名"))) + \
            ({"male": T("·男"), "female": T("·女")}.get(p.get("gender", ""), ""))
        p["dups"] = dup_map(p["jobs"])
        p["flags"], p["odd"] = ([], {}) if p.get("orphan") else person_flags(p)
    people.sort(key=lambda p: (bool(p.get("orphan")), -p["last"]))
    return people


# 管理员页顶上的提醒（10-30，第 21 讲"出了问题要能报警"；你定的只在管理员页显示，不往外发）
ALERT_SERVICES = os.environ.get("ALERT_SERVICES", "singing-sep singing-svs vllm-qwen vllm-gemma-fp8 netmon gpulog").split()
SERVICE_NAMES = {"singing-sep": "伴奏分离", "singing-svs": "AI 示范", "vllm-qwen": "识谱、写总评的大模型（Qwen）",
                 "vllm-gemma-fp8": "识谱复核、翻英文的大模型（Gemma）", "netmon": "带宽记录", "gpulog": "显卡记录"}
DISK_WARN, DISK_BAD = 0.85, 0.95   # 硬盘用到这么多：黄色提醒、红色提醒
FAIL_RUN = 3                       # 最近连续这么多段都失败：多半是程序或后台服务出了问题


def system_failure(job):
    """这段失败是网站这边的问题（"谱子图认不出"这种图本身的问题不算）"""
    return job.get("status") == "error" and not (job.get("ocr_failed") and str(job.get("ocr_error") or "").startswith(OCR_NO_RETRY))


def admin_alerts(people):
    """[(红色?, 提醒), ...]：最近失败的分析、快满的硬盘、没在运行的后台服务"""
    out, now = [], time.time()
    seq = sorted((jb for p in people for _, jb in p["jobs"] if jb.get("status") == "done" or system_failure(jb)),
                 key=lambda jb: jb.get("finished") or jb.get("created", 0))
    run = next((i for i, jb in enumerate(reversed(seq)) if not system_failure(jb)), len(seq))
    recent = [jb for jb in seq if system_failure(jb) and now - (jb.get("finished") or 0) < 86400]
    if run >= FAIL_RUN:
        out.append((True, T("最近连续 {n} 段都失败了，多半是程序或后台服务出了问题，请看“最近活动”", n=run)))
    elif recent:
        out.append((False, T("最近 24 小时有 {n} 段失败，见“最近活动”", n=len(recent))))
    seen = set()
    for path in ("/", DATA):
        try:
            dev, u = os.stat(path).st_dev, shutil.disk_usage(path)
        except OSError:
            continue
        if dev in seen:
            continue
        seen.add(dev)
        if u.used / u.total >= DISK_WARN:
            out.append((u.used / u.total >= DISK_BAD, T("硬盘 {path} 用了 {pct}%，还剩 {free} GB", path=path, pct=round(100 * u.used / u.total), free=u.free // 2 ** 30)))
    try:
        r = subprocess.run(["systemctl", "is-active", *ALERT_SERVICES], capture_output=True, text=True, timeout=5)
        for name, state in zip(ALERT_SERVICES, r.stdout.split()):
            if state not in ("active", "reloading"):
                out.append((state != "activating", T("后台服务 {name}（{what}）没在运行：{state}", name=name, what=T(SERVICE_NAMES.get(name, name)), state=state)))
    except (OSError, subprocess.SubprocessError):          # 不是 systemd 的机器（本机调试）
        pass
    return out


def alerts_html(alerts):
    if not alerts:
        return f'<div class="adm-ok">{T("✓ 没发现问题：后台服务都在运行，硬盘够用，最近没有分析失败。")}</div>'
    return '<div class="adm-alerts">' + "".join(f'<div class="{"bad" if red else "warn"}">⚠ {html.escape(t)}</div>' for red, t in alerts) + "</div>"


def _fem(v):
    """这段声纹像女声的把握（男女分类器，和 voice_gender 同一个）；没有分类器、维数不对返回 None"""
    try:
        mt = os.path.getmtime(GENDER_MODEL)
        if _gender_model.get("mtime") != mt:
            _gender_model.update(json.load(open(GENDER_MODEL, encoding="utf-8")), mtime=mt)
    except (OSError, ValueError):
        return None
    w, b = _gender_model["w"], _gender_model["b"]
    if len(v) != len(w):
        return None
    z = sum(a * c for a, c in zip(w, v)) + b
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


def person_flags(p):
    """可疑的地方：某几次录音不像这个人自己的声音（可能是别人用这台手机传的，或者传的是别人的录音）；同一个人里有两个浏览器声音不像。
    返回 (提示, {不像的录音: "女声" / "男声" / ""})。
    这个人自己的声音（10-30）：所有录音的声纹取平均，去掉离平均远的再取一次；离它不到 VOICE_DIFF 的录音标"声音不像"，
    男女分类器和这个人大多数录音相反的写出女声 / 男声。分不出谁是多数（不像的超过一半）就不标。
    以前看"和其他任何一段都不像"才标：负责人用自己电脑传了原唱、老师乙录音转谱的四段女声，别人的录音彼此像（0.97），一段都没标出来，
    反倒是浏览器之间"声音不像"，像是要把那台电脑拆开（那台电脑上还有负责人自己唱的三段）。浏览器之间比较时先去掉不像的录音"""
    import numpy as np
    flags, odd = [], {}
    vs = {}
    for j, jb in p["jobs"]:
        v = voice_of(j)
        if v and j not in p["dups"] and not jb.get("not_self"):   # 标过不是本人的不算（11-09）
            vs[j] = np.array(v)
    cos = lambda a, b: float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
    if len(vs) >= 3:
        core = list(vs)
        for _ in range(2):
            c = np.mean([vs[j] for j in core], axis=0)
            core = [j for j in vs if cos(vs[j], c) >= VOICE_DIFF]
            if len(core) <= len(vs) / 2:
                core = None
                break
        if core:
            fem = {j: _fem(list(v)) for j, v in vs.items()}
            mids = sorted(f for j, f in fem.items() if j in core and f is not None)
            mid = mids[len(mids) // 2] if mids else None
            for j in vs:
                if j not in core:
                    f = fem[j]
                    odd[j] = ("女声" if f is not None and mid is not None and f >= 0.9 and mid <= 0.3 else
                              "男声" if f is not None and mid is not None and f <= 0.1 and mid >= 0.7 else "")
    by_sid = {x: [j for j in history.load(DATA, x).get("jobs", []) if j in vs and j not in odd] for x in p["sids"]}
    sids = [x for x in p["sids"] if by_sid[x]]
    for a_i, a in enumerate(sids):
        for b in sids[a_i + 1:]:
            sim = voice_sim(by_sid[a], by_sid[b])
            if sim is not None and sim < VOICE_DIFF:
                flags.append(T("浏览器 {a} 和 {b} 的声音不像（相似度 {sim}，同一个人一般 0.6 以上），可能是两个人，可以用下面的“拆开”", a=a[:8], b=b[:8], sim=f"{sim:.2f}"))
    if odd:
        flags.append(T("有 {n} 次录音的声音不像这个人自己的声音（表里标了“声音不像”），可能是别人用这台手机传的，或者传的是别人的录音，可以用下面的“移给”或“标为不是本人”", n=len(odd)))
    return flags, odd


# 试算的副本（10-30，第 19 讲）：复制一个结果、换一种算法重算，网址不同，原来的不动。
# job.json 里 trial_of = 原结果，trial = 哪种试算；不在任何人的历史里，管理员页在原结果那一行附上链接
TRIALS = {"vibrato": ("颤音试算", "颤音宽的音改用 RMVPE 测的颤音中心，重算了唱准、唱稳")}
_trials = {}


def trial_copies():
    """{原结果: [(副本, 哪种试算), ...]}。结果文件夹有增减（JOBS 的修改时间变了）才重新翻一遍"""
    try:
        mt = os.path.getmtime(JOBS)
    except OSError:
        return {}
    if _trials.get("mtime") != mt:
        out = {}
        for j in sorted(os.listdir(JOBS)):
            try:
                with open(os.path.join(JOBS, j, "job.json"), encoding="utf-8") as fh:
                    jb = json.load(fh) or {}
            except (OSError, ValueError):
                continue
            if isinstance(jb, dict) and jb.get("trial_of"):
                out.setdefault(jb["trial_of"], []).append((j, jb.get("trial") or ""))
        _trials.update(mtime=mt, map=out)
    return _trials["map"]


def admin_cols():
    return (f'<th>{T("谱/词")}</th><th>{T("状态")}</th><th>{T("唱准")}</th><th>{T("唱稳")}</th><th>{T("节奏")}</th>'
            f'<th class="muted">{T("速度（拍/分）")}</th><th>{T("备注")}</th><th>{T("反馈")}</th>')


def _uploads(p):
    """管理员页一个人上传了几次（11-03 你要的）：分析、AI 示范、伴奏分离都算（以前只算分析）。返回 (总数, "分析 6 · 示范 1 · 分离 1")，没有的类型不写；
    只有一种类型时不写分类。删掉的（结果文件夹没了）不算"""
    have = lambda js: sum(1 for j in js if os.path.isdir(os.path.join(JOBS, j)))
    n = [(T("分析 {n}", n=len(p["jobs"])), len(p["jobs"])), (T("示范 {n}", n=have(p.get("demos") or [])), have(p.get("demos") or [])),
         (T("分离 {n}", n=have(p.get("seps") or [])), have(p.get("seps") or []))]
    kinds = [t for t, c in n if c]
    return sum(c for _, c in n), (" · ".join(kinds) if len(kinds) > 1 or (kinds and not p["jobs"]) else "")


def _uploads_html(p):
    total, parts = _uploads(p)
    parts = " · ".join(f'<span style="white-space:nowrap">{x}</span>' for x in parts.split(" · ")) if parts else ""   # 窄的时候在"·"处折行
    return f'{total}' + (f'<div class="muted" style="font-size:13px">{parts}</div>' if parts else "")


def _job_row(jid, job, person=None, check=False, odd=None, dup_of=None, when_of=None):
    """一次上传的一行：（勾选）、时间、（谁）、曲目、唱谱/唱词、状态、唱准、音准、节奏、速度、备注、反馈"""
    st = job.get("status")
    s = _job_summary(jid) if st == "done" else None
    pct, miss = match_stats(os.path.join(JOBS, jid)) if st == "done" else (None, None)
    notes = []
    if pct is not None and pct < 0.65 and miss > 0.12 and not job.get("mismatch"):
        notes.append(f'<b style="color:#d9480f">{T("录音和谱对不上")}</b>')
    if dup_of:
        notes.append(f'<span class="muted">{T("重复上传（同 {when}）", when=(when_of or {}).get(dup_of, T("以前")))}</span>')
    # odd：None = 像；"" = 不像、男女说不准；"女声""男声" = 不像、而且和这个人相反（10-30）。
    # 11-03 修：以前写 if odd，"" 当成了"像"，男女说不准的那几段整个"声音不像"都没标（上面的提醒却算进了次数）
    if job.get("not_self"):                                  # 不是本人的录音（11-09）：声音不像是应该的，不再标
        notes.append(f'<b style="color:#1c7ed6">{not_self_text(job)}</b>')
    elif odd is not None and odd is not False:
        notes.append(f'<b style="color:#d9480f">{T("声音不像")}</b>' + (f'（{T(odd)}）' if isinstance(odd, str) and odd else ""))
    if job.get("claimed_by_admin") or job.get("moved_by_admin"):
        notes.append(f'<span class="muted">{T("管理员归的")}</span>')
    for t, kind in trial_copies().get(jid, []):              # 试算的副本：链接 + 试算后的分数
        ts = _job_summary(t)
        notes.append(f'<a href="/job/{t}" target="_blank">{T(TRIALS.get(kind, ("试算",))[0])}</a>'
                     + T("：唱准 {a}，唱稳 {b}", a=_pct_html(ts), b=_tune_text(ts)))
    status = T({"done": "完成", "error": "失败", "need_part": "等选声部", "ocr": "识谱中", "queued": "排队",
                "running": "分析中"}.get(st, st or ""))
    if st == "error":
        status += T("（没认出谱子）") if job.get("ocr_failed") else T("（分析出错）")
    fb = job.get("feedback") or {}
    rate = T(dict((v, t) for v, _, t in RATINGS).get(fb.get("rating"), ""))
    fb_t = html.escape((rate + " " + (fb.get("text") or "")).strip()[:60])
    kind = {"solfege": T("唱谱"), "lyrics": T("唱词")}.get(job.get("kind") or "", "")
    return ("<tr>" + (f'<td><input type="checkbox" name="j" value="{jid}"></td>' if check else "")
            + f"<td class=\"t\">{_when(job.get('created'))}</td>" + (f"<td>{person}</td>" if person is not None else "")
            + f'<td><a href="/job/{jid}" target="_blank">{html.escape(score_title(job))}</a></td><td>{kind}</td><td>{status}</td>'
            + f"<td>{_pct_html(s)}</td><td>{_tune_text(s)}</td><td>{_rhythm_html(s)}</td><td>{_speed_html(s)}</td>"
            + f'<td>{T("；").join(notes)}</td><td>{fb_t}</td></tr>')


# ---- 操作：先备份，再改；记进操作记录；可以撤销最近一次
def admin_snapshot(jobs):
    os.makedirs(ADMIN_UNDO, exist_ok=True)
    snap = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    d = os.path.join(ADMIN_UNDO, snap)
    shutil.copytree(os.path.join(DATA, "history"), os.path.join(d, "history"))
    if os.path.isdir(GROUPS):
        shutil.copytree(GROUPS, os.path.join(d, "groups"))
    else:
        os.makedirs(os.path.join(d, "groups"))
    os.makedirs(os.path.join(d, "jobs"))
    for j in set(jobs):
        src = os.path.join(JOBS, j)
        if not re.fullmatch(r"[0-9a-f]{32}", j) or not os.path.isdir(src):
            continue
        os.makedirs(os.path.join(d, "jobs", j))
        for f in ("job.json", "progress.json"):
            if os.path.exists(os.path.join(src, f)):
                shutil.copy2(os.path.join(src, f), os.path.join(d, "jobs", j, f))
    return snap


def admin_log(request, action, text, snap, t0, **extra):
    before = set(os.listdir(os.path.join(ADMIN_UNDO, snap, "groups")))
    now = set(os.listdir(GROUPS)) if os.path.isdir(GROUPS) else set()
    rec = dict(time=time.time(), user=request.headers.get("x-admin-user", ""), action=action, text=text, snap=snap, t0=t0,
               new_groups=sorted(now - before), undone=False, **extra)
    with lock, open(ADMIN_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def admin_actions():
    out = []
    try:
        with open(ADMIN_LOG, encoding="utf-8") as fh:
            for line in fh:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _group_jobs(jids):
    """这些结果所在练习组里的全部结果（拆开、移交会动到它们）"""
    out = set(jids)
    for j in jids:
        try:
            out |= {x for x, _ in group_members(j, read_job(j))}
        except (HTTPException, OSError, ValueError):
            pass
    return out


def admin_restore(a):
    """撤销一次操作：浏览器记录、练习组、结果的归属恢复到操作前；操作以后新传的结果、新登记的设备保留。
    删除（10-24）：先把回收站里的结果搬回 jobs/，再按备份恢复记录"""
    d = os.path.join(ADMIN_UNDO, a["snap"])
    if a.get("action") == "delete":
        for j in a.get("jobs", []):
            src, dst = os.path.join(TRASH, a["snap"], j), os.path.join(JOBS, j)
            if re.fullmatch(r"[0-9a-f]{32}", j) and os.path.isdir(src) and not os.path.exists(dst):
                shutil.move(src, dst)
    created = lambda j: (read_job(j).get("created", 0) if os.path.exists(os.path.join(JOBS, j, "job.json")) else 0)
    for f in os.listdir(os.path.join(d, "history")):
        if not f.endswith(".json") or not history.SID.match(f[:-5]):
            continue
        sid = f[:-5]
        with open(os.path.join(d, "history", f), encoding="utf-8") as fh:
            snap = json.load(fh)
        cur = history.load(DATA, sid)
        snap["jobs"] = snap.get("jobs", []) + [j for j in cur.get("jobs", []) if j not in snap.get("jobs", []) and created(j) > a["t0"]]
        snap["devices"] = snap.get("devices", []) + [k for k in cur.get("devices", []) if k not in snap.get("devices", [])]
        snap["demos"] = snap.get("demos", []) + [j for j in cur.get("demos", []) if j not in snap.get("demos", [])]
        snap["seps"] = snap.get("seps", []) + [j for j in cur.get("seps", []) if j not in snap.get("seps", [])]
        if a.get("action") != "name":                       # 改名字（和性别）的操作撤销时用备份里的，别的操作保留现在的
            snap["name"] = cur.get("name", snap.get("name", ""))
            snap["gender"] = cur.get("gender", snap.get("gender", ""))
        with history._lock:
            history._save(DATA, sid, snap)
    with group_lock:
        os.makedirs(GROUPS, exist_ok=True)
        for f in os.listdir(os.path.join(d, "groups")):
            shutil.copy2(os.path.join(d, "groups", f), os.path.join(GROUPS, f))
        for f in a.get("new_groups", []):
            if re.fullmatch(r"[0-9a-f]{32}\.json", f) and os.path.exists(os.path.join(GROUPS, f)):
                os.remove(os.path.join(GROUPS, f))
    for j in os.listdir(os.path.join(d, "jobs")):
        if not os.path.exists(os.path.join(JOBS, j, "job.json")):
            continue
        with open(os.path.join(d, "jobs", j, "job.json"), encoding="utf-8") as fh:
            sj = json.load(fh)
        write_job(j, owner=sj.get("owner"), group=sj.get("group"), moved_by_admin=sj.get("moved_by_admin"), not_self=sj.get("not_self"))
        vn = os.path.join(JOBS, j, "voice_not_self.json")    # 撤销"标为不是本人"（11-09）：声纹放回去
        if not sj.get("not_self") and os.path.exists(vn) and not os.path.exists(os.path.join(JOBS, j, "voice.json")):
            os.replace(vn, os.path.join(JOBS, j, "voice.json"))
            _voice_cache.pop(j, None)
        pp = os.path.join(d, "jobs", j, "progress.json")
        if os.path.exists(pp) and not os.path.exists(os.path.join(JOBS, j, "progress.json")):
            shutil.copy2(pp, os.path.join(JOBS, j, "progress.json"))


def _delete_btn(demo=False, sep=False):
    """管理页上的"删除勾选的结果"（10-24）：先弹窗确认；进回收站、能撤销"""
    ask = T("确定删除勾选的这些结果吗？会先放进回收站，{d} 天内可以撤销。", d=TRASH_DAYS)
    js = f"var n=this.form.querySelectorAll('input[name=j]:checked').length;if(!n){{alert(T('请先勾选要删除的结果'));return false;}}return confirm({json.dumps(ask)});"
    return (f'<button class="btn small danger" type="submit" formaction="/admin/delete" onclick="{html.escape(js)}">'
            f'{T("删除勾选的 AI 示范") if demo else T("删除勾选的伴奏分离") if sep else T("删除勾选的结果")}</button>'
            f'<span class="hint" style="display:inline;margin-left:8px">{T("测试的、传错的可以删：先放进回收站，{d} 天内可以在“操作记录”里撤销，之后才真正删掉。", d=TRASH_DAYS)}</span>')


def _sids(text):
    return [x for x in (text or "").split(",") if history.SID.match(x)]


def _back(msg):
    from urllib.parse import quote
    return RedirectResponse("/admin?msg=" + quote(msg), status_code=303)


def _label_of(sids):
    for x in sids:
        n = history.load(DATA, x).get("name")
        if n:
            return n
    return T("无名") + " " + sids[0][:4] if sids else T("无名")


@app.post("/admin/split")
def admin_split(request: Request, t: str = Form(""), grp: str = Form(""), sid: list[str] = Form([])):
    """把一个人里勾选的浏览器拆成另一个人"""
    check_admin_form(request, t)
    group = _sids(grp)
    part = [x for x in sid if x in group]
    rest = [x for x in group if x not in part]
    if not part or not rest:
        return _back(T("拆开：要勾选一部分浏览器（不能一个不选，也不能全选）"))
    jobs = [j for x in group for j in history.load(DATA, x).get("jobs", [])]
    t0 = time.time()
    snap = admin_snapshot(_group_jobs(jobs))
    unlink_sides(set(rest), set(part))
    admin_log(request, "split", f"把 {_label_of(group)} 里的浏览器 {'、'.join(x[:8] for x in part)} 拆成另一个人", snap, t0)
    return _back(T("已拆开：浏览器 {ids} 成了另一个人", ids=T("、").join(x[:8] for x in part)))


@app.post("/admin/merge")
def admin_merge(request: Request, t: str = Form(""), p: list[str] = Form([])):
    """勾选的几个人合并成一个人"""
    check_admin_form(request, t)
    groups = [g for g in (_sids(x) for x in p) if g]
    if len(groups) < 2:
        return _back(T("合并：至少勾选两个人"))
    t0 = time.time()
    snap = admin_snapshot([])
    labels = [_label_of(g) for g in groups]
    for a_i, ga in enumerate(groups):
        for gb in groups[a_i + 1:]:
            for a in ga:
                history.remove_not_me(DATA, a, gb)
                history.add_merged(DATA, a, gb)
            for b in gb:
                history.remove_not_me(DATA, b, ga)
                history.add_merged(DATA, b, ga)
    admin_log(request, "merge", "合并：" + "、".join(labels), snap, t0)
    return _back(T("已合并：") + T("、").join(labels))


@app.post("/admin/move")
def admin_move(request: Request, t: str = Form(""), to: str = Form(""), j: list[str] = Form([])):
    """把勾选的结果移给某个人（也用来给没记名的老结果找主人）"""
    check_admin_form(request, t)
    jids = [x for x in j if re.fullmatch(r"[0-9a-f]{32}", x) and os.path.exists(os.path.join(JOBS, x, "job.json"))]
    if not jids or not history.SID.match(to or ""):
        return _back(T("移给：要勾选结果，并选好移给谁"))
    t0 = time.time()
    snap = admin_snapshot(_group_jobs(jids))
    for jid in jids:
        kind = read_job(jid)
        if kind.get("sep_only") or kind.get("score_only"):   # 伴奏分离、AI 示范（11-03）：记在"我的历史"另外两块，不进练习组
            rm, add = (history.remove_sep, history.add_sep) if kind.get("sep_only") else (history.remove_demo, history.add_demo)
            for x in history.all_sids(DATA):
                rm(DATA, x, jid)
            add(DATA, to, jid)
            write_job(jid, owner=to, moved_by_admin=time.time())
            continue
        for x in history.all_sids(DATA):
            history.remove_job(DATA, x, jid)
        history.add(DATA, to, jid)
        write_job(jid, owner=to, moved_by_admin=time.time())
        group_remove(jid)                                    # 从原来的练习组里拿出来（剩下不到两次就不算组了）
    admin_log(request, "move", f"把 {len(jids)} 次结果移给 {_label_of([to])}", snap, t0)
    return _back(T("已把 {n} 次结果移给 {who}", n=len(jids), who=_label_of([to])))


@app.post("/admin/not_self")
def admin_not_self(request: Request, t: str = Form(""), note: str = Form(""), j: list[str] = Form([])):
    """把勾选的结果标成"不是本人"（11-09 你定的：测试用的、别人的录音，谁上传归谁，备注写明不是本人）：
    还在这个人的"我的历史"里、注明不是本人；不画进进步曲线，不算声纹（voice.json 改名 voice_not_self.json），从练习组里拿出来"""
    check_admin_form(request, t)
    jids = [x for x in dict.fromkeys(j) if re.fullmatch(r"[0-9a-f]{32}", x) and os.path.exists(os.path.join(JOBS, x, "job.json"))]
    if not jids:
        return _back(T("标为不是本人：要先勾选结果"))
    note = re.sub(r"\s+", " ", note).strip()[:30] or True
    t0 = time.time()
    snap = admin_snapshot(_group_jobs(jids))
    for jid in jids:
        group_remove(jid)
        write_job(jid, not_self=note)
        v = os.path.join(JOBS, jid, "voice.json")
        if os.path.exists(v):
            os.replace(v, os.path.join(JOBS, jid, "voice_not_self.json"))
            _voice_cache.pop(jid, None)
    admin_log(request, "not_self", f"把 {len(jids)} 次结果标成不是本人" + (f"（{note}）" if note is not True else ""), snap, t0)
    return _back(T("已把 {n} 次结果标成不是本人", n=len(jids)))


@app.post("/admin/delete")
def admin_delete(request: Request, t: str = Form(""), j: list[str] = Form([])):
    """删除勾选的结果（10-24）：不真删——整个结果文件夹搬进回收站（data/trash/<操作编号>/），从各浏览器的记录、练习组里拿掉；
    记进管理操作，能撤销；回收站里的 TRASH_DAYS 天后由 cleanup_loop 真正删掉。正在分析的不能删"""
    check_admin_form(request, t)
    jids = [x for x in dict.fromkeys(j) if re.fullmatch(r"[0-9a-f]{32}", x) and os.path.exists(os.path.join(JOBS, x, "job.json"))]
    if not jids:
        return _back(T("删除：要先勾选结果"))
    busy = [x for x in jids if read_job(x).get("status") in ("queued", "running", "ocr")]
    if busy:
        return _back(T("有 {n} 次结果正在分析，请分析完再删", n=len(busy)))
    t0 = time.time()
    snap = admin_snapshot(_group_jobs(jids))
    titles = []
    for jid in jids:
        job = read_job(jid)
        titles.append(song_name(job))
        for x in history.all_sids(DATA):
            history.remove_job(DATA, x, jid)
            history.remove_demo(DATA, x, jid)
            history.remove_sep(DATA, x, jid)
        gid = job.get("group")
        if gid:                                              # 从练习组里拿出来（剩下不到两次就不算组了），和"移过去"一样
            p = os.path.join(GROUPS, gid + ".json")
            with group_lock:
                try:
                    with open(p, encoding="utf-8") as fh:
                        g = json.load(fh)
                except (OSError, ValueError):
                    g = None
                if g:
                    g["jobs"] = [x for x in g.get("jobs", []) if x != jid]
                    if len(g["jobs"]) >= 2:
                        with open(p + ".tmp", "w", encoding="utf-8") as fh:
                            json.dump(g, fh, ensure_ascii=False)
                        os.replace(p + ".tmp", p)
                    else:
                        os.remove(p)
                        for x in g["jobs"]:
                            write_job(x, group=None)
        with lock:
            if jid in queue_order:
                queue_order.remove(jid)
        os.makedirs(os.path.join(TRASH, snap), exist_ok=True)
        shutil.move(os.path.join(JOBS, jid), os.path.join(TRASH, snap, jid))
    what = "、".join(f"《{x}》" for x in titles[:3]) + (f" 等 {len(titles)} 次" if len(titles) > 3 else "")
    admin_log(request, "delete", f"删除 {len(jids)} 次结果（{what}），放进回收站，{TRASH_DAYS} 天后真正删掉", snap, t0, jobs=jids)
    return _back(T("已删除 {n} 次结果，放进了回收站（{d} 天内可以在“操作记录”里撤销）", n=len(jids), d=TRASH_DAYS))


@app.post("/admin/name")
def admin_name(request: Request, t: str = Form(""), grp: str = Form(""), name: str = Form(""), gender: str = Form("")):
    """管理员给一个人起名字、标男女（这个人用过的每个浏览器都记上，以后哪个浏览器打开"我的历史"都显示这个名字）。
    男女（10-20 加）：AI 示范用男声还是女声，也是男女分类器的标准答案"""
    check_admin_form(request, t)
    group = _sids(grp)
    if not group:
        return _back(T("改名字：没有这个人"))
    t0 = time.time()
    snap = admin_snapshot([])
    old = _label_of(group)
    gender = gender if gender in ("male", "female") else ""
    for x in group:
        history.set_name(DATA, x, name, gender)
    new = (name.strip()[:20] or "（不填名字）") + "，" + GENDER_NAME[gender]
    admin_log(request, "name", f"把 {old} 改成 {new}", snap, t0)
    shown = (name.strip()[:20] or T("（不填名字）")) + T("，") + T(GENDER_NAME[gender])
    return _back(T("已把 {old} 改成 {new}", old=old, new=shown))


GENDER_NAME = {"male": "男", "female": "女", "": "性别没标"}


@app.post("/admin/undo")
def admin_undo(request: Request, t: str = Form(""), snap: str = Form("")):
    """撤销最近一次操作（只能从最近的往前一次一次撤）"""
    check_admin_form(request, t)
    acts = admin_actions()
    last = next((a for a in reversed(acts) if not a.get("undone")), None)
    if not last or last.get("snap") != snap:
        return _back(T("只能撤销最近一次还没撤销的操作"))
    admin_restore(last)
    for a in acts:
        if a.get("snap") == snap:
            a["undone"] = time.time()
    with lock, open(ADMIN_LOG + ".tmp", "w", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(a, ensure_ascii=False) + "\n" for a in acts))
    os.replace(ADMIN_LOG + ".tmp", ADMIN_LOG)
    return _back(T("已撤销：") + last.get("text", ""))


def key_copy_html(sid):
    """管理员用：这个人的钥匙链接 + 复制按钮（10-21）。本人换了手机、历史找不到了，管理员复制了发给本人"""
    js = ("var i=this.previousElementSibling,b=this,ok=false;i.select();"
          "try{if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(i.value);ok=true;}else ok=document.execCommand('copy');}catch(e){}"
          "b.textContent=ok?T('已复制 ✓'):T('请长按链接复制');setTimeout(function(){b.textContent=T('复制钥匙链接');},2500);")
    return (f'<div class="keep-link adm-key"><input type="text" readonly value="{SITE_URL}/me?key={sid}" onclick="this.select()">'
            f'<button class="btn small" type="button" onclick="{js}">{T("复制钥匙链接")}</button></div>'
            f'<div class="hint" style="margin:-4px 0 8px">{T("<b>只发给本人</b>（比如本人换了手机、历史找不到了）：别人的手机打开会被当成本人，以后传的练习会混进本人的历史。你自己登录过管理员页的浏览器打开不会切换身份。")}</div>')


@app.get("/admin/view/{sid}", response_class=HTMLResponse)
def admin_view(sid: str, request: Request):
    """只读查看：只读的"我的历史"，不改你自己的身份"""
    require_admin(request)
    if not history.SID.match(sid):
        raise HTTPException(404, "没有这个人")
    head = (T("你在管理员的浏览器上打开了别人的钥匙链接，网站认出是你，已经自动改成只读查看，你自己的身份没有变。")
            if request.query_params.get("from") == "key" else T("管理员只读查看（不会改变你自己的身份）。"))
    note = f'<div class="notice">{head}<a href="/admin">{T("回管理员页")}</a>　<a href="/me">{T("我自己的历史")}</a></div>' + key_copy_html(sid)
    return mark_admin_browser(page(T("只读查看"), note + history_body(sid, readonly=True)))


NOTSAME = os.path.join(DATA, "admin_notsame.json")   # 管理员否定过的"可能是同一个人"：{"pairs": [[编号, 编号], ...]}
_level_cache = {}


def sung_level(jid):
    """这段录音平时唱多高：测到的每个音实际唱的音高（MIDI）的中位数；测到的音太少返回 None。按 notes.csv 的修改时间缓存"""
    p = os.path.join(JOBS, jid, "notes.csv")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return None
    hit = _level_cache.get(jid)
    if hit and hit[0] == mt:
        return hit[1]
    import csv
    hz = []
    with open(p, encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            try:
                h = float(row.get("实唱(Hz)") or "")
            except ValueError:
                continue
            if h > 0:
                hz.append(h)
    hz.sort()
    v = 69 + 12 * math.log2(hz[len(hz) // 2] / 440) if len(hz) >= 8 else None
    _level_cache[jid] = (mt, v)
    return v


def notsame_pairs():
    try:
        with open(NOTSAME, encoding="utf-8") as fh:
            return json.load(fh).get("pairs", [])
    except (OSError, ValueError):
        return []


def same_person_suggestions(people, limit=10):
    """"可能是同一个人"的建议（10-23）：把声音、平时唱的音高、男女、微信、手机型号、练的歌、像不像换了手机这些线索合起来打分，
    只列出来给管理员确认，不自动合并。每条线索 (分, 一句大白话)；总分 2 以上、至少一条真能认人的线索、又没有"明显不是"（−3）的才列。
    管理员否定过的不再列"""
    import numpy as np
    rejected = notsame_pairs()
    cand = [p for p in people if not p.get("orphan") and p["jobs"]]
    feat = {}
    for p in cand:
        jobs = [j for j, _ in p["jobs"] if j not in p["dups"]]
        vs = [np.array(v) / (np.linalg.norm(v) + 1e-9) for v in (voice_of(j) for j in jobs) if v]
        g = p.get("gender") or ""
        if not g and vs:                                     # 没标男女：分类器有把握（0.3 以下 / 0.7 以上）才算
            r = voice_gender(p["main"])
            if r and r[1]:
                g = "female" if r[0] >= 0.7 else "male" if r[0] <= 0.3 else ""
        lv = [x for x in (sung_level(j) for j in jobs) if x is not None]
        infos = [d.get("info") or {} for d in p["devices"]]
        feat[p["main"]] = dict(vs=vs, g=g, lv=float(np.median(lv)) if lv else None,
                              wx={i.get("mmwebid") for i in infos if i.get("mmwebid")},
                              # 手机型号：iPhone / iPad 网页读不出具体型号（都叫 iPhone），不算线索
                              ph={" ".join(x for x in ((i.get("os") or "").split(" ")[0], i.get("model") or "") if x) for i in infos
                                  if i.get("model") and i.get("model") not in ("iPhone", "iPad")},
                              songs={song_name(jb) for _, jb in p["jobs"]})
    out = []
    for i, a in enumerate(cand):
        for b in cand[i + 1:]:
            if any((x in a["sids"] and y in b["sids"]) or (x in b["sids"] and y in a["sids"]) for x, y in rejected):
                continue
            fa, fb = feat[a["main"]], feat[b["main"]]
            ev = []
            if fa["vs"] and fb["vs"]:
                m = float(np.mean([x @ y for x in fa["vs"] for y in fb["vs"]]))
                ev.append((3 if m >= 0.80 else 2 if m >= 0.70 else 1 if m >= 0.60 else -3 if m < VOICE_DIFF else 0,
                           T("声音相似度 {s}（两边各 {a}、{b} 段；同一个人一般 0.8 以上，不同的人一般 0.5 以下）", s=f"{m:.2f}", a=len(fa["vs"]), b=len(fb["vs"]))))
            if fa["g"] and fb["g"]:
                ev.append((-3, T("一个女声、一个男声")) if fa["g"] != fb["g"] else (0.5, T("都是女声") if fa["g"] == "female" else T("都是男声")))
            if fa["lv"] is not None and fb["lv"] is not None:
                d = abs(fa["lv"] - fb["lv"])
                if d <= 3:
                    ev.append((1, T("平时唱的音高差不多（差 {n} 个半音）", n=f"{d:.1f}")))
                elif d >= 7:
                    ev.append((-2, T("平时唱的音高差得多（差 {n} 个半音）", n=f"{d:.1f}")))
            if fa["wx"] & fb["wx"]:
                ev.append((3, T("同一个微信（微信给网页的编号一样）")))
            if fa["ph"] & fb["ph"]:
                ev.append((0.5, T("手机型号一样：{m}", m="、".join(sorted(fa["ph"] & fb["ph"])))))
            com = fa["songs"] & fb["songs"]
            if com:
                ev.append((0.5, T("练过同一首歌：{s}", s="、".join(sorted(com)[:3]))))
            gap = max(a["first"] - b["last"], b["first"] - a["last"])
            if 0 < gap <= 30 * 86400:
                ev.append((0.5, T("一边停用后一个月内另一边才开始用，像是换了手机或浏览器")))
            score = sum(x for x, _ in ev)
            # 至少要有一条真能认人的线索：声音 0.70 以上，或同一个微信，或声音 0.60 以上又像换了手机。
            # "都是女声、练同一首歌、唱得差不多高"诗班里很多人都这样，光凭这些不列（10-23 学员庚和学员丙就是这样，2.5 分）
            voice = ev[0][0] if fa["vs"] and fb["vs"] else 0
            strong = voice >= 2 or bool(fa["wx"] & fb["wx"]) or (voice >= 1 and 0 < gap <= 30 * 86400)
            if score >= 2 and strong and not any(x <= -3 for x, _ in ev):
                out.append(dict(a=a, b=b, score=score, ev=ev))
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def suggestions_html(people, tok):
    """管理员页"总览"最上面的"可能是同一个人（请确认）"一块"""
    idx = {p["main"]: i for i, p in enumerate(people) if not p.get("orphan")}
    who = lambda p: f'<a href="#p{idx[p["main"]]}" class="adm-go" data-tab="p{idx[p["main"]]}">{html.escape(p["label"])}</a>'
    rows = ""
    for sg in same_person_suggestions(people):
        a, b = sg["a"], sg["b"]
        evs = "".join(f'<li class="{"pos" if x > 0 else "neg" if x < 0 else ""}">{"+" if x > 0 else ""}{x:g}　{html.escape(t)}</li>' for x, t in sg["ev"])
        level = T("把握较大") if sg["score"] >= 4 else T("有可能")
        rows += (f'<div class="sg-row"><div class="sg-who">{who(a)}　{T("和")}　{who(b)}<span class="sg-score">{level}（{sg["score"]:g} {T("分")}）</span></div>'
                 f'<ul class="sg-ev">{evs}</ul><div class="sg-ops">'
                 f'<form method="post" action="/admin/merge" style="display:inline"><input type="hidden" name="t" value="{tok}">'
                 f'<input type="hidden" name="p" value="{",".join(a["sids"])}"><input type="hidden" name="p" value="{",".join(b["sids"])}">'
                 f'<button class="btn small" type="submit">{T("是同一个人，合并")}</button></form>'
                 f'<form method="post" action="/admin/notsame" style="display:inline"><input type="hidden" name="t" value="{tok}">'
                 f'<input type="hidden" name="a" value="{a["main"]}"><input type="hidden" name="b" value="{b["main"]}">'
                 f'<button class="btn small gray" type="submit">{T("不是，不再提示")}</button></form></div></div>')
    rej = notsame_pairs()
    rej_h = ""
    if rej:
        items = "".join(f'<li>{html.escape(_label_of([x]))}　{T("和")}　{html.escape(_label_of([y]))}　'
                        f'<form method="post" action="/admin/notsame" style="display:inline"><input type="hidden" name="t" value="{tok}">'
                        f'<input type="hidden" name="a" value="{x}"><input type="hidden" name="b" value="{y}"><input type="hidden" name="undo" value="1">'
                        f'<button class="btn small gray" type="submit">{T("恢复提示")}</button></form></li>' for x, y in rej)
        rej_h = f'<details class="sg-rej"><summary>{T("已经否定过的 {n} 条", n=len(rej))}</summary><ul>{items}</ul></details>'
    body = rows or f'<p>{T("现在没有要确认的。")}</p>'
    return (f'<div class="card"><h2>{T("可能是同一个人（请确认）")}</h2>'
            f'<div class="hint" style="margin-bottom:8px">{T("电脑把声音、平时唱的音高、男女、微信、手机型号、练的歌这些线索合起来估的，只是建议，不会自动合并。确认是同一个人就点“合并”（可以在“操作记录”里撤销）；不是就点“不再提示”。")}</div>'
            f'{body}{rej_h}</div>')


@app.post("/admin/notsame")
def admin_notsame(request: Request, t: str = Form(""), a: str = Form(""), b: str = Form(""), undo: str = Form("")):
    """"可能是同一个人"的建议：管理员说"不是"（以后不再提示）；undo=1 恢复提示"""
    check_admin_form(request, t)
    if not (history.SID.match(a) and history.SID.match(b)):
        return _back(T("参数不对"))
    pairs = [x for x in notsame_pairs() if sorted(x) != sorted([a, b])] + ([] if undo else [[a, b]])
    with lock:
        with open(NOTSAME + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"pairs": pairs}, fh)
        os.replace(NOTSAME + ".tmp", NOTSAME)
    return _back((T("已恢复提示：") if undo else T("已记下不是同一个人：")) + _label_of([a]) + T("、") + _label_of([b]))


FEATURES = [("analyze", "分析我唱的"), ("demo", "歌唱示范"), ("separate", "分离伴奏和人声"), ("transpose", "歌曲移调"),
            ("piano", "分离钢琴和其他乐器")]


def _mmss(sec):
    try:
        sec = int(round(float(sec)))
    except (TypeError, ValueError):
        return ""
    return f"{sec // 60}:{sec % 60:02d}"


def feature_panes(people):
    """管理员页"按功能"（11-09 你要的：不同人上传是一个维度，不同功能是另一个维度）：每样功能一个标签，所有人用这个功能的都列在一起；
    谁：点名字到这个人的标签页；标成"案例"的排在最前面。返回 (标签, 标签页)"""
    rows = {k: [] for k, _ in FEATURES}
    for i, p in enumerate(people):
        for j, jb in p["jobs"]:
            rows["analyze"].append((j, jb, p, i))
        for key in ("demos", "seps"):
            for j in p.get(key) or []:
                try:
                    jb = read_job(j)
                except (HTTPException, OSError, ValueError):
                    continue
                k = "demo" if key == "demos" else jb.get("tool") if jb.get("tool") in ("transpose", "piano") else "separate"
                rows[k].append((j, jb, p, i))
    who = lambda p, i: f'<a href="#p{i}" class="adm-go" data-tab="p{i}">{html.escape(p["label"])}</a>'
    state = {"done": "完成", "error": "失败", "queued": "排队", "running": "处理中", "ocr": "识谱中", "need_part": "等选声部"}
    case = lambda jb: f'<span class="case-tag" title="{html.escape(str(jb["case"]))}">{T("案例")}</span>' if jb.get("case") else ""
    when_of = {j: _when(jb.get("created")) for v in rows.values() for j, jb, _, _ in v}
    tabs, panes = [], []
    for k, name in FEATURES:
        v = sorted(rows[k], key=lambda t: (not t[1].get("case"), -(t[1].get("created") or 0)))
        tabs.append(f'<button type="button" class="adm-tab feat" data-tab="f-{k}">{T(name)}<small>{len(v)}</small></button>')
        if not v:
            tbl = f"<p>{T('还没有。')}</p>"
        elif k == "analyze":
            tbl = (f'<table class="hist"><tr><th>{T("时间")}</th><th>{T("谁")}</th><th>{T("曲目")}</th>{admin_cols()}</tr>'
                   + "".join(_job_row(j, jb, who(p, i), odd=p["odd"].get(j), dup_of=p["dups"].get(j), when_of=when_of) for j, jb, p, i in v)
                   + "</table>")
        elif k == "demo":
            def svs_t(j):
                st = svs_info(j).get("status")
                return T("做好了") if st == "done" else T("正在生成") if st in ("pending", "working") else "—"
            tbl = (f'<table class="hist"><tr><th>{T("时间")}</th><th>{T("谁")}</th><th>{T("曲目")}</th><th>{T("原声")}</th><th>{T("AI 示范")}</th><th>{T("状态")}</th></tr>'
                   + "".join(f'<tr><td class="t">{_when(jb.get("created"))}</td><td>{who(p, i)}</td>'
                             f'<td>{case(jb)}<a href="/job/{j}" target="_blank">{quote_title(html.escape(song_name(jb)))}</a></td>'
                             f'<td>{T("有") if jb.get("demo_rec") else "—"}</td><td>{svs_t(j)}</td><td>{T(state.get(jb.get("status"), jb.get("status") or ""))}</td></tr>'
                             for j, jb, p, i in v) + "</table>")
        else:
            tbl = (f'<table class="hist"><tr><th>{T("时间")}</th><th>{T("谁")}</th><th>{T("文件")}</th><th>{T("长度")}</th><th>{T("状态")}</th></tr>'
                   + "".join(f'<tr><td class="t">{_when(jb.get("created"))}</td><td>{who(p, i)}</td>'
                             f'<td>{case(jb)}<a href="/job/{j}" target="_blank">{html.escape(tool_label(jb))}</a></td>'
                             f'<td>{_mmss(jb.get("audio_sec"))}</td><td>{T(state.get(jb.get("status"), jb.get("status") or ""))}</td></tr>'
                             for j, jb, p, i in v) + "</table>")
        n_case = sum(1 for _, jb, _, _ in v if jb.get("case"))
        sub = T("所有人用“{f}”的记录，共 {n} 次", f=T(name), n=len(v)) + (T("，其中案例 {n} 个（排在最前面）", n=n_case) if n_case else "") + T("。点名字到这个人的页面。")
        panes.append(f'<div class="adm-pane" id="pane-f-{k}"><div class="card"><h2>{T(name)}</h2><div class="hint" style="margin-top:0">{sub}</div>'
                     f'<div class="tbl-wrap">{tbl}</div></div></div>')
    return "".join(tabs), "".join(panes)


@app.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request, msg: str = ""):
    require_admin(request)
    tok = admin_token()
    people = admin_people()
    n_jobs = sum(len(p["jobs"]) for p in people)
    who = {jid: p["label"] for p in people for jid, _ in p["jobs"]}
    when_of = {jid: _when(jb.get("created")) for p in people for jid, jb in p["jobs"]}
    targets = "".join(f'<option value="{p["main"]}">{html.escape(p["label"])}{T("（{n} 次）", n=len(p["jobs"]))}</option>'
                      for p in people if not p.get("orphan"))
    # 总览：每个人一行，可以勾选合并
    rows, gforms = "", ""
    for i, p in enumerate(people):
        if p.get("orphan"):
            continue
        # 性别：每行一个下拉框，选了就保存（10-20 加：原来只在各人页里，你在总览上找不到）。
        # 这些行在"合并"那个表单里面，表单不能套表单，所以保存用的小表单放在表格外面，下拉框用 form="…" 连过去
        gforms += (f'<form id="g{i}" method="post" action="/admin/name" style="display:none"><input type="hidden" name="t" value="{tok}">'
                   f'<input type="hidden" name="grp" value="{",".join(p["sids"])}"><input type="hidden" name="name" value="{html.escape(p["name"])}"></form>')
        gsel = (f'<select name="gender" form="g{i}" onchange="this.form.submit()" title="{T("选了就保存")}" style="min-width:4.6em">' + "".join(
            f'<option value="{g}"{" selected" if p.get("gender", "") == g else ""}>{T(t)}</option>'
            for g, t in (("", "没标"), ("female", "女"), ("male", "男"))) + '</select>')
        songs = {}
        for _, jb in p["jobs"]:
            songs[score_title(jb)] = songs.get(score_title(jb), 0) + 1
        last = next((_job_summary(j) for j, jb in reversed(p["jobs"]) if jb.get("status") == "done"), None)
        song_t = T("；").join(f"{html.escape(x)} ×{c}" if c > 1 else html.escape(x) for x, c in songs.items()) or "—"
        rows += (f'<tr><td><input type="checkbox" name="p" value="{",".join(p["sids"])}"></td>'
                 f'<td class="nm"><a href="#p{i}" class="adm-go" data-tab="p{i}">{html.escape(p["label"])}</a></td><td>{gsel}</td>'
                 f'<td>{html.escape(_dev_text(p["devices"]))}</td><td class="t">{_when(p["first"])}</td><td class="t">{_when(p["last"])}</td>'
                 f'<td>{_uploads_html(p)}</td><td class="songs">{song_t}</td><td>{_pct_html(last)}</td><td>{_rhythm_html(last)}</td>'
                 f'<td>{"<b style=color:#d9480f>⚠ " + str(len(p["flags"])) + "</b>" if p["flags"] else ""}</td></tr>')
    # 总览里不再放"复制钥匙链接"（10-21 加的；11-03 你说总览上不用放）：要发钥匙链接，进这个人的页面里复制（key_copy_html）
    overview = (f'<form method="post" action="/admin/merge"><input type="hidden" name="t" value="{tok}">'
                f'<table class="hist"><tr><th></th><th>{T("人")}</th><th>{T("性别")}</th><th>{T("手机 / 浏览器")}</th><th>{T("第一次")}</th><th>{T("最近")}</th><th>{T("上传")}</th>'
                f'<th>{T("练的歌")}</th><th>{T("最近一次唱准")}</th><th>{T("最近一次节奏")}</th><th>{T("可疑")}</th></tr>{rows}</table>'
                f'<div style="margin-top:10px"><button class="btn small" type="submit">{T("合并勾选的人")}</button>'
                f'<span class="hint" style="display:inline;margin-left:8px">{T("确实是同一个人、网站没认出来时用（比如换了手机）。")}</span></div>'
                f'<div class="hint" style="margin-top:6px">{T("“性别”一栏选了就保存（和各人页里“名字”旁边的是同一个）：AI 示范照它选男声女声，也是检验电脑判断男女准不准的标准答案。")}</div></form>' + gforms)
    # 最近活动
    allj = sorted(((j, jb, p) for p in people for j, jb in p["jobs"]), key=lambda t: -t[1].get("created", 0))[:200]
    activity = (f'<table class="hist"><tr><th>{T("时间")}</th><th>{T("谁")}</th><th>{T("曲目")}</th>{admin_cols()}</tr>'
                + "".join(_job_row(j, jb, html.escape(who.get(j, "")), odd=p["odd"].get(j), dup_of=p["dups"].get(j), when_of=when_of)
                          for j, jb, p in allj) + "</table>")
    # 上传失败（自己测试用的 curl、扫描程序不列）、反馈
    fails = []
    try:
        with open(os.path.join(DATA, "upload_errors.log"), encoding="utf-8") as fh:
            for line in fh:
                f = line.rstrip("\n").split("\t")
                if len(f) >= 6 and not f[5].startswith(("curl", "python")) and (f[2] == "/upload" or f[2].endswith(("/add", "/part"))):
                    fails.append(f)
    except OSError:
        pass
    fail_t = (f'<table class="hist"><tr><th>{T("时间")}</th><th>{T("网址")}</th><th>{T("原因")}</th><th>{T("手机 / 浏览器")}</th></tr>'
              + "".join(f"<tr><td>{html.escape(f[0][5:16])}</td><td>{html.escape(f[2])}</td><td>{html.escape(f[4][:90])}</td>"
                        f"<td>{html.escape(f[5][:100])}</td></tr>" for f in reversed(fails[-100:])) + "</table>") if fails else f"<p>{T('没有。')}</p>"
    fbs = []
    try:
        with open(os.path.join(DATA, "feedback.jsonl"), encoding="utf-8") as fh:
            for line in fh:
                try:
                    fbs.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    rates = dict((v, T(x)) for v, _, x in RATINGS)
    fb_t = (f'<table class="hist"><tr><th>{T("时间")}</th><th>{T("谁")}</th><th>{T("曲目")}</th><th>{T("准不准")}</th><th>{T("意见")}</th></tr>'
            + "".join(f'<tr><td>{_when(f.get("time"))}</td><td>{html.escape(who.get(f.get("job"), ""))}</td>'
                      f'<td><a href="/job/{html.escape(str(f.get("job", "")))}" target="_blank">{html.escape(f.get("score") or "")}</a></td>'
                      f'<td>{rates.get(f.get("rating"), "")}</td><td>{html.escape(f.get("text") or "")}</td></tr>'
                      for f in reversed(fbs)) + "</table>") if fbs else f"<p>{T('没有。')}</p>"
    # 谱子可能写错的音（10-27）：三个以上不同的人在同一个音上都唱成了同一个别的音
    try:
        dgs = doubt_groups()
    except Exception:                                        # noqa: BLE001
        dgs = {}
    doubt_t = (f'<table class="hist"><tr><th>{T("曲目")}</th><th>{T("位置")}</th><th>{T("谱上写的")}</th><th>{T("大家唱成了")}</th><th>{T("几个人")}</th><th></th></tr>'
               + "".join(f'<tr><td>{html.escape(title)}</td><td>{T("第 {b} 小节第 {k} 个音", b=x["bar"], k=x["k"])}</td><td>{html.escape(x["label"])}</td>'
                         f'<td>{html.escape(x["like"])}</td><td>{T("{n} 个人里有 {m} 个", n=x["of"], m=x["n"])}</td>'
                         f'<td><a href="/job/{jid}/edit" target="_blank">{T("对照原谱看")}</a></td></tr>'
                         for title, jid, found in dgs.values() for x in found) + "</table>"
               f'<p class="hint">{T("三个以上不同的人在同一首歌的同一个音上，都唱成了同一个别的音：多半是谱子写错了。请打开编辑器对照原谱看；谱子真错了就改好保存，没错就不用管。")}</p>'
               ) if dgs else f"<p>{T('没有。')}</p>"
    # 操作记录
    acts = admin_actions()
    last_open = next((a for a in reversed(acts) if not a.get("undone")), None)
    act_rows = "".join(
        f'<tr><td>{_when(a.get("time"), "%m-%d %H:%M:%S")}</td><td>{html.escape(a.get("text", ""))}</td>'
        f'<td>{T("已撤销（{when}）", when=_when(a["undone"])) if a.get("undone") else ""}'
        + (f'<form method="post" action="/admin/undo" style="display:inline"><input type="hidden" name="t" value="{tok}">'
           f'<input type="hidden" name="snap" value="{html.escape(a["snap"])}"><button class="btn small gray" type="submit">{T("撤销")}</button></form>'
           if a is last_open else "") + "</td></tr>" for a in reversed(acts))
    act_t = (f'<table class="hist"><tr><th>{T("时间")}</th><th>{T("做了什么")}</th><th></th></tr>{act_rows}</table>'
             f'<p class="hint">{T("每次操作前都把要改的记录备份在服务器的 admin_undo 文件夹里；只能从最近一次开始往前撤。")}</p>') if acts else f"<p>{T('还没有操作过。')}</p>"
    # 每个人一个标签页
    tabs, panes = [], []
    for i, p in enumerate(people):
        by_song = {}
        for jid, jb in p["jobs"]:
            by_song.setdefault(song_key(jb) or score_title(jb), []).append((jid, jb))
        blocks = "".join(f'<div class="card adm-song"><h3>{html.escape(score_title(v[-1][1]))}<span>{T("{n} 次", n=len(v))}</span></h3>'
                         f'<div class="tbl-wrap"><table class="hist"><tr><th></th><th>{T("时间")}</th><th>{T("曲目")}</th>{admin_cols()}</tr>'
                         + "".join(_job_row(j, jb, check=True, odd=p["odd"].get(j), dup_of=p["dups"].get(j), when_of=when_of) for j, jb in reversed(v))   # 最新的在上面（10-24）
                         + "</table></div></div>"
                         for v in sorted(by_song.values(), key=lambda v: -v[-1][1].get("created", 0)))
        flags = ('<div class="warnbox">' + "<br>".join(html.escape(x) for x in p["flags"]) + "</div>") if p["flags"] else ""
        if p.get("orphan"):
            head_ = f'<div class="sub">{T("10-15 之前还没有“我的历史”，这些结果没记是谁传的。认出是谁的，勾选后移过去。")}</div>'
            split = ""
        else:
            head_ = (f'<div class="sub">{T("手机 / 浏览器：")}{html.escape(_dev_text(p["devices"]))}　|　{T("第一次")} {_when(p["first"], "%Y-%m-%d %H:%M")}　|　'
                     f'{T("最近")} {_when(p["last"], "%Y-%m-%d %H:%M")}　|　{T("上传 {n} 次", n=_uploads(p)[0])}{T("（{parts}）", parts=_uploads(p)[1]) if _uploads(p)[1] else ""}　|　'
                     f'<a href="/admin/view/{p["main"]}" target="_blank">{T("只读查看这个人的历史")}</a></div>' + key_copy_html(p["main"]) +
                     f'<form method="post" action="/admin/name" class="pl-bar adm-name"><input type="hidden" name="t" value="{tok}">'
                     f'<input type="hidden" name="grp" value="{",".join(p["sids"])}"><label>{T("名字")} '
                     f'<input type="text" name="name" maxlength="20" value="{html.escape(p["name"])}" placeholder="{T("比如：负责人")}"></label>'
                     f'<label>{T("性别")} <select name="gender">' + "".join(
                         f'<option value="{g}"{" selected" if p.get("gender", "") == g else ""}>{T(t)}</option>'
                         for g, t in (("", "没标"), ("female", "女"), ("male", "男"))) + '</select></label>'
                     f'<button class="btn small" type="submit">{T("保存")}</button>'
                     f'<span class="hint" style="display:inline;margin-left:8px">{T("名字只有管理员页和本人的“我的历史”里看得到；性别用来给 AI 示范选男声女声、检验电脑判断的男女。")}</span></form>')
            srows = "".join(f'<tr><td><input type="checkbox" name="sid" value="{x}"></td><td><code>{x[:8]}</code></td>'
                            f'<td>{html.escape(_dev_text(p["per_sid"][x]["devices"]))}</td><td>{p["per_sid"][x]["jobs"]}</td>'
                            f'<td>{html.escape(p["per_sid"][x]["name"])}</td><td>{_when(p["per_sid"][x]["first"])}</td></tr>' for x in p["sids"])
            split = (f'<div class="card"><h3 style="margin-top:0">{T("这个人用过的浏览器")}</h3>'
                     f'<form method="post" action="/admin/split"><input type="hidden" name="t" value="{tok}"><input type="hidden" name="grp" value="{",".join(p["sids"])}">'
                     f'<div class="tbl-wrap"><table class="hist"><tr><th></th><th>{T("编号")}</th><th>{T("手机 / 浏览器")}</th><th>{T("上传")}</th><th>{T("名字")}</th><th>{T("第一次")}</th></tr>{srows}</table></div>'
                     f'<div style="margin-top:8px"><button class="btn small" type="submit">{T("把勾选的拆成另一个人")}</button>'
                     f'<span class="hint" style="display:inline;margin-left:8px">{T("网站把两个人当成了一个人时用；拆开后不会再自动连上。")}</span></div></form></div>') if len(p["sids"]) > 1 else ""
        tabs.append(f'<button type="button" class="adm-tab{" warn" if p["flags"] else ""}" data-tab="p{i}">{html.escape(p["label"])}<small>{_uploads(p)[0]}</small></button>')
        demos_h = ""
        if p.get("demos"):                                   # 只上传了谱子的 AI 示范（10-20）
            ds = []
            for j in p["demos"]:
                try:
                    ds.append((j, read_job(j)))
                except (HTTPException, OSError, ValueError):
                    pass
            # AI 示范、伴奏分离不是练习（11-03 你要的）：换一种样子和上面的分析结果分开——左边色带、浅色底、标题前色块标签、一行一格的列表（site.css .adm-extra）
            demos_h = (f'<div class="card adm-extra demo"><h3><span class="tag">{T("AI 示范")}</span>{T("只上传了谱子，没有录音")}'
                       f'<small>{T("{n} 次", n=len(ds))}</small></h3><ul class="adm-list">' + "".join(
                f'<li><label class="when"><input type="checkbox" name="j" value="{j}">{_when(jb.get("created"))}</label>'
                f'<a href="/job/{j}" target="_blank">{quote_title(html.escape(song_name(jb)))}</a></li>'
                for j, jb in sorted(ds, key=lambda t: -t[1].get("created", 0))) + f'</ul>{_delete_btn(demo=True)}</div>')
        seps_h = ""
        if p.get("seps"):                                    # 只分离伴奏和人声的（11-01）
            ss = []
            for j in p["seps"]:
                try:
                    ss.append((j, read_job(j)))
                except (HTTPException, OSError, ValueError):
                    pass
            seps_h = (f'<div class="card adm-extra sep"><h3><span class="tag">{T("音频工具")}</span>{T("分离伴奏和人声、歌曲移调，不是练习")}'
                      f'<small>{T("{n} 次", n=len(ss))}</small></h3><ul class="adm-list">' + "".join(
                f'<li><label class="when"><input type="checkbox" name="j" value="{j}">{_when(jb.get("created"))}</label>'
                f'<a href="/job/{j}" target="_blank">{html.escape(tool_label(jb))}</a></li>'
                for j, jb in sorted(ss, key=lambda t: -t[1].get("created", 0))) + f'</ul>{_delete_btn(sep=True)}</div>')
        # 一个人的分析结果、AI 示范、伴奏分离都在同一个表单里（11-03）：勾了哪一类，用最下面（勾了会粘在屏幕底部）的"移给""删除"都行。
        # 以前 AI 示范、伴奏分离各是一个表单，勾了伴奏分离去点上面那一栏的"移过去"，什么也没带上，提示"要勾选结果"
        move = (f'<form method="post" action="/admin/move"><input type="hidden" name="t" value="{tok}">{blocks}{demos_h}{seps_h}'
                # 勾了结果以后这一栏粘在屏幕底部、写着勾了几个（11-03：结果多的人这一栏在一页最下面，勾了找不到"移过去"在哪）
                f'<div class="card adm-ops" data-fmt="{html.escape(T("已勾选 {n} 个结果："))}"><b class="adm-cnt"></b>{T("把上面勾选的结果移给")} <select name="to">{targets}</select> '
                f'<button class="btn small" type="submit">{T("移过去")}</button>'
                f'<span class="hint" style="display:inline;margin-left:8px">{T("别人用这台手机传的、或者没记名的老结果找到主人时用。")}</span>'
                f'<div style="margin-top:10px">{T("备注")} <input type="text" name="note" maxlength="30" placeholder="{html.escape(T("比如：原唱，女声"))}" style="width:11em;display:inline-block"> '
                f'<button class="btn small" type="submit" formaction="/admin/not_self">{T("标为不是本人")}</button>'
                f'<span class="hint" style="display:inline;margin-left:8px">{T("测试用的、别人的录音：还归上传的人，“我的历史”里注明不是本人，不画进进步曲线，不算声纹，不和本人的练习比。")}</span></div>'
                f'<div style="margin-top:10px">{_delete_btn()}</div></div></form>') if (p["jobs"] or demos_h or seps_h) else ""
        panes.append(f'<div class="adm-pane" id="pane-p{i}"><h2>{html.escape(p["label"])}</h2>{head_}{flags}{split}'
                     f'{move or "<p>" + T("还没有上传。") + "</p>"}</div>')
    n_people = len([p for p in people if not p.get("orphan")])
    ftabs, fpanes = feature_panes(people)                    # 按功能（11-09）
    note = f'<div class="notice">{html.escape(msg)}</div>' if msg else ""
    js = ("<script>(function(){"
          "function show(t){document.querySelectorAll('.adm-tab').forEach(function(b){b.classList.toggle('on',b.getAttribute('data-tab')===t);});"
          "document.querySelectorAll('.adm-pane').forEach(function(p){p.classList.toggle('on',p.id==='pane-'+t);});}"
          "document.querySelectorAll('.adm-tab, .adm-go').forEach(function(b){b.addEventListener('click',function(e){e.preventDefault();"
          "var t=b.getAttribute('data-tab');show(t);history.replaceState(null,'','/admin#'+t);window.scrollTo(0,0);});});"
          "var h=location.hash.slice(1);if(h&&document.getElementById('pane-'+h))show(h);"
          # 手机上表格变成卡片（11-03）：每一格前面写列名，从表头抄过来
          "document.querySelectorAll('.adm-pane table.hist').forEach(function(t){var h=t.rows[0]&&[].map.call(t.rows[0].cells,function(c){return c.textContent.trim();});if(!h)return;"
          "[].slice.call(t.rows,1).forEach(function(r){[].forEach.call(r.cells,function(c,i){if(h[i])c.setAttribute('data-label',h[i]);});});});"
          "document.querySelectorAll('form[action=\"/admin/move\"]').forEach(function(f){var ops=f.querySelector('.adm-ops');if(!ops)return;"
          "var up=function(){var n=f.querySelectorAll('input[name=j]:checked').length;ops.classList.toggle('on',n>0);"
          "ops.querySelector('.adm-cnt').textContent=n?ops.getAttribute('data-fmt').replace('{n}',n):'';};f.addEventListener('change',up);up();});"
          "})();</script>")
    # 退出登录（10-20 加）：管理员页用的是浏览器自带的用户名密码框（HTTP Basic），浏览器自己记着密码，没有真正的"退出"。
    # 通行的办法：点了以后用一个故意错的用户名密码请求一次 /admin/logout，浏览器就把记着的那个换成错的，再打开 /admin 会重新问密码
    logout = (f'<button type="button" class="pdf-btn" id="adm-logout" title="{T("退出管理员登录：再打开管理员页要重新输入用户名和密码")}">'
              '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
              f'<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="M16 17l5-5-5-5"/><path d="M21 12H9"/></svg>{T("退出登录")}</button>'
              '<script>document.getElementById("adm-logout").addEventListener("click", function(){'
              'var x = new XMLHttpRequest(); x.open("GET", "/admin/logout?" + Date.now(), true, "logout", "logout");'
              'x.onloadend = function(){ location.href = "/"; }; x.send(); });</script>')
    body = (f'<div class="title-row"><h1>{T("管理员")}</h1>{logout}</div><div class="sub">'
            + T('共 {p} 个人、{j} 次上传。时间是北京时间。这一页要用户名和密码才能打开。看别人的历史请用各人页里的“只读查看这个人的历史”，<b>不要打开别人的钥匙链接</b>。', p=n_people, j=n_jobs)
            + f'　<a href="/me" target="_blank">{T("我自己的历史（普通页面）")}</a>　<a href="/" target="_blank">{T("首页")}</a></div>' + note
            + alerts_html(admin_alerts(people))
            + f'<div class="adm-tabs"><button type="button" class="adm-tab on" data-tab="all">{T("总览")}</button>'
            f'<button type="button" class="adm-tab" data-tab="act">{T("最近活动")}</button><button type="button" class="adm-tab" data-tab="fb">{T("失败和反馈")}</button>'
            f'<button type="button" class="adm-tab{" warn doubt" if dgs else ""}" data-tab="doubt">{T("谱子可能写错")}{f" ({sum(len(v[2]) for v in dgs.values())})" if dgs else ""}</button>'
            f'<button type="button" class="adm-tab" data-tab="log">{T("操作记录")}</button>'
            f'<span class="adm-sep">{T("按功能：")}</span>{ftabs}<span class="adm-sep">{T("每个人：")}</span>' + "".join(tabs) + "</div>"
            + f'<div class="adm-pane on" id="pane-all">{suggestions_html(people, tok)}<div class="card"><h2>{T("每个人")}</h2><div class="tbl-wrap">{overview}</div></div></div>'
            + f'<div class="adm-pane" id="pane-act"><div class="card"><h2>{T("最近活动（最近 200 次上传）")}</h2><div class="tbl-wrap">{activity}</div></div></div>'
            + f'<div class="adm-pane" id="pane-fb"><div class="card"><h2>{T("上传失败")}</h2><div class="tbl-wrap">{fail_t}</div></div>'
            + f'<div class="card"><h2>{T("反馈")}</h2><div class="tbl-wrap">{fb_t}</div></div></div>'
            + f'<div class="adm-pane" id="pane-doubt"><div class="card"><h2>{T("谱子可能写错的音")}</h2><div class="tbl-wrap">{doubt_t}</div></div></div>'
            + f'<div class="adm-pane" id="pane-log"><div class="card"><h2>{T("操作记录")}</h2><div class="tbl-wrap">{act_t}</div></div></div>'
            + fpanes + "".join(panes) + js)
    return mark_admin_browser(page(T("管理员"), body, wide=True))
