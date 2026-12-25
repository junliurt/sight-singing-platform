# -*- coding: utf-8 -*-
"""
"我的历史"和"两次对比"：不用登录，按浏览器记人。
  第一次打开网站时发一个私密编号（cookie：sid，十年有效），上传的结果记在 DATA/history/<sid>.json 里；
  换手机时打开 /me?key=<sid> 就接上。每次结果的分析摘要（曲目、准的比例、每小节偏移）从结果文件夹里现算，不另存。
"""
import csv
import html
import json
import math
import os
import re
import threading
import time

_lock = threading.Lock()
SID = re.compile(r"^[0-9a-f]{32}$")


def _path(data, sid):
    d = os.path.join(data, "history")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{sid}.json")


# 只读的大计算（管理员页把所有浏览器分成人）里同一个文件要读几十万次：这段时间里按线程记住读过的（10-23）。
# 用 with history.reading(): ...；里面不能改历史（改了也只在这一次里看不到）
_local = threading.local()


class reading:
    def __enter__(self):
        _local.cache = {}

    def __exit__(self, *exc):
        _local.cache = None


def load(data, sid):
    if not sid or not SID.match(sid):
        return {"name": "", "jobs": []}
    cache = getattr(_local, "cache", None)
    if cache is not None and sid in cache:
        return cache[sid]
    try:
        with open(_path(data, sid), encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        rec = {"name": "", "jobs": []}
    if cache is not None:
        cache[sid] = rec
    return rec


def _save(data, sid, rec):
    p = _path(data, sid)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False)
    os.replace(tmp, p)


def add(data, sid, jid):
    """一次上传记到这个人名下"""
    if not sid or not SID.match(sid):
        return
    with _lock:
        rec = load(data, sid)
        if jid not in rec["jobs"]:
            rec["jobs"].append(jid)
        _save(data, sid, rec)


def add_demo(data, sid, jid):
    """只上传了谱子、要 AI 示范的那一次（10-20）：记在这个人名下的 demos 里——不进 jobs（jobs 是练习，
    分组、和以前比、声纹、管理员页都按"有录音"处理它们）"""
    if not sid or not SID.match(sid):
        return
    with _lock:
        rec = load(data, sid)
        rec.setdefault("demos", [])
        if jid not in rec["demos"]:
            rec["demos"].append(jid)
        _save(data, sid, rec)


def add_sep(data, sid, jid):
    """只分离伴奏和人声的那一次（11-01）：记在 seps 里，和 demos 一样不进 jobs（不是练习，录音多半也不是本人唱的）"""
    if not sid or not SID.match(sid):
        return
    with _lock:
        rec = load(data, sid)
        rec.setdefault("seps", [])
        if jid not in rec["seps"]:
            rec["seps"].append(jid)
        _save(data, sid, rec)


def add_device(data, sid, key):
    """这个浏览器在哪台设备上（设备编号见 app.py 的 device_of）"""
    if not sid or not SID.match(sid) or not key:
        return
    with _lock:
        rec = load(data, sid)
        devs = rec.setdefault("devices", [])
        if key not in devs:
            devs.append(key)
            _save(data, sid, rec)


def add_not_me(data, sid, others):
    """点了"不是我"：这个浏览器以后不再和这些浏览器算作同一个人"""
    if not sid or not SID.match(sid):
        return
    with _lock:
        rec = load(data, sid)
        nm = rec.setdefault("not_me", [])
        for o in others:
            if o != sid and SID.match(o) and o not in nm:
                nm.append(o)
        _save(data, sid, rec)


def _edit_list(data, sid, field, others, add):
    """管理员操作用：往这个浏览器记录的某个列表（not_me / merged）里加上或去掉一些编号"""
    if not sid or not SID.match(sid):
        return
    with _lock:
        rec = load(data, sid)
        cur = rec.get(field, [])
        if add:
            new = cur + [o for o in others if o != sid and SID.match(o) and o not in cur]
        else:
            new = [x for x in cur if x not in others]
        if new != cur:
            rec[field] = new
            _save(data, sid, rec)


def add_merged(data, sid, others):
    """管理员点了"合并"：这个浏览器和 others 算同一个人（设备、声音都没连上的时候用）"""
    _edit_list(data, sid, "merged", others, True)


def remove_merged(data, sid, others):
    _edit_list(data, sid, "merged", others, False)


def remove_not_me(data, sid, others):
    _edit_list(data, sid, "not_me", others, False)


def remove_job(data, sid, jid):
    """管理员把一次结果移给别人：从这个浏览器的记录里去掉"""
    if not sid or not SID.match(sid):
        return
    with _lock:
        rec = load(data, sid)
        if jid in rec.get("jobs", []):
            rec["jobs"] = [j for j in rec["jobs"] if j != jid]
            _save(data, sid, rec)


def remove_demo(data, sid, jid):
    """管理员删除一次只传了谱子的 AI 示范（10-24）：从这个浏览器的记录里去掉"""
    if not sid or not SID.match(sid):
        return
    with _lock:
        rec = load(data, sid)
        if jid in rec.get("demos", []):
            rec["demos"] = [j for j in rec["demos"] if j != jid]
            _save(data, sid, rec)


def remove_sep(data, sid, jid):
    """管理员删除一次只分离伴奏和人声的结果（11-01）"""
    if not sid or not SID.match(sid):
        return
    with _lock:
        rec = load(data, sid)
        if jid in rec.get("seps", []):
            rec["seps"] = [j for j in rec["seps"] if j != jid]
            _save(data, sid, rec)


def all_sids(data):
    d = os.path.join(data, "history")
    return [f[:-5] for f in os.listdir(d) if f.endswith(".json") and SID.match(f[:-5])] if os.path.isdir(d) else []


def set_name(data, sid, name, gender=None):
    """名字；gender（管理员标的男 / 女："male" / "female"，"" = 没标；None = 不改）：AI 示范选男声女声、男女分类器的标准答案"""
    if not sid or not SID.match(sid):
        return
    with _lock:
        rec = load(data, sid)
        rec["name"] = re.sub(r"[\r\n<>]", "", name or "").strip()[:20]
        if gender is not None:
            rec["gender"] = gender if gender in ("male", "female") else ""
        _save(data, sid, rec)


# ---------------------------------------------------------------- 一次结果的摘要
def bar_stats(job_dir):
    """notes.csv → {(小节, 第几遍): dict(n=有音高的音数, ok=准的音数, fit=偏差在 0.7 以内的音数, off=这一小节整体偏移, miss=没测到的)}；
    没有分析结果返回 {}。ok 和谱子上的颜色、"唱准"扣分一个标准（10-28，summary.note_grade：黄、红的音不算准）；
    fit 是判断录音和谱子对不对得上用的（app.match_stats，门槛按 0.7 定的，不跟着改）"""
    import summary
    out, devs = {}, {}
    for row, g in summary.note_grades(job_dir):
        try:
            key = (int(row["小节"]), int(row["第几遍"]))
        except (KeyError, ValueError):
            continue
        d, dev = row.get("扣掉小节整体偏移后(半音)") or "", row.get("偏差(半音)") or ""
        st = out.setdefault(key, dict(n=0, ok=0, fit=0, off=None, miss=0))
        try:
            v = float(d.replace("+", ""))
        except ValueError:
            st["miss"] += 1
            continue
        st["n"] += 1
        st["ok"] += g not in ("off", "bad")
        st["fit"] += abs(v) <= 0.7
        try:
            devs.setdefault(key, []).append(float(dev.replace("+", "")))
        except ValueError:
            pass
    for key, vs in devs.items():
        vs.sort()
        out[key]["off"] = vs[len(vs) // 2]
    return out


def summary_of(job_dir, job, title):
    """历史列表里一行需要的东西"""
    bars = bar_stats(job_dir)
    n = sum(b["n"] for b in bars.values())
    ok = sum(b["ok"] for b in bars.values())
    worst = max((abs(b["off"]) for b in bars.values() if b["off"] is not None), default=0.0)
    speed = None
    try:                                                     # 唱准、唱稳两个分数（10-28，summary.pitch_points）：历史表、两次对比都看它
        import summary
        pp = summary.pitch_points(job_dir)
        doubt = summary.score_doubt(job_dir)                 # 谱子可能选错：不给分（10-28）
    except Exception:                                        # noqa: BLE001
        pp, doubt = None, ""
    if doubt:
        pp = None
    try:
        m = re.search(r"速度：约 \*\*每分钟 (\d+) 拍", open(os.path.join(job_dir, "report.md"), encoding="utf-8").read())
        speed = int(m.group(1)) if m else None
    except OSError:
        pass
    return dict(jid=job.get("id"), created=job.get("created", 0), title=title, status=job.get("status"),
                n=n, ok=ok, pct=round(100 * ok / n) if n and not doubt else None, worst=round(worst, 2), speed=speed, doubt=doubt,
                zhun=pp["zhun"] if pp else None, wen=pp["wen"] if pp else None,
                accomp=bool(job.get("has_accomp")), bars=bars,
                kind={"solfege": "唱谱", "lyrics": "唱词"}.get(job.get("kind") or "", ""))


def norm_title(t):
    return re.sub(r"[（(].*?[）)]|\s+", "", t or "")


def trend_svg(points, w=420, h=120, unit="%"):
    """[(时间, 百分比或分数), ...] → 一张小折线图（SVG），横轴按次序，纵轴 0–100；unit：点上数字后面的单位（分数不写单位）"""
    pts = [(i, p) for i, (_, p) in enumerate(points) if p is not None]
    if len(pts) < 2:
        return ""
    lm, rm, tm, bm = 34, 10, 10, 22
    xs = lambda i: lm + (w - lm - rm) * i / max(1, len(points) - 1)
    ys = lambda p: tm + (h - tm - bm) * (1 - p / 100)
    path = " ".join(f"{'M' if k == 0 else 'L'}{xs(i):.1f},{ys(p):.1f}" for k, (i, p) in enumerate(pts))
    dots = "".join(f'<circle cx="{xs(i):.1f}" cy="{ys(p):.1f}" r="3.5" fill="#4c6ef5"/>'
                   f'<text x="{xs(i):.1f}" y="{ys(p) - 7:.1f}" font-size="11" text-anchor="middle" fill="#4b5263">{p}{unit}</text>' for i, p in pts)
    grid = "".join(f'<line x1="{lm}" x2="{w - rm}" y1="{ys(v):.1f}" y2="{ys(v):.1f}" stroke="#e3e7ef"/>'
                   f'<text x="{lm - 6}" y="{ys(v) + 4:.1f}" font-size="10" text-anchor="end" fill="#8a90a0">{v}</text>' for v in (50, 75, 100))
    labels = "".join(f'<text x="{xs(i):.1f}" y="{h - 6}" font-size="10" text-anchor="middle" fill="#8a90a0">{time.strftime("%m-%d", time.localtime(t))}</text>'
                     for i, (t, _) in enumerate(points))
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" style="max-width:{w}px;display:block">{grid}'
            f'<path d="{path}" fill="none" stroke="#4c6ef5" stroke-width="2"/>{dots}{labels}</svg>')


# ---------------------------------------------------------------- 两次对比
def compare_rows(a, b):
    """两次结果的每小节并排：[(小节, 遍, A 偏移, A 准/总, B 偏移, B 准/总, 变化)]"""
    keys = sorted(set(a["bars"]) | set(b["bars"]))
    rows = []
    for k in keys:
        x, y = a["bars"].get(k), b["bars"].get(k)
        fx = (x["ok"] / x["n"]) if x and x["n"] else None
        fy = (y["ok"] / y["n"]) if y and y["n"] else None
        change = ""
        if fx is not None and fy is not None:
            # 先四舍五入再比（10-22，单元测试抓到的）：0.6 − 0.5 在计算机里是 0.09999999999999998，
            # 正好提高 10 个百分点却没过 0.1 这条线，说成了"差不多"
            d = round(fy - fx, 6)
            if d >= 0.25:
                change = "好多了"
            elif d >= 0.1:
                change = "好一些"
            elif -d >= 0.25:
                change = "差了不少"
            elif -d >= 0.1:
                change = "差了一些"
            else:
                change = "差不多"
        rows.append((k[0], k[1], x, y, change))
    return rows


def fmt_off(v):
    if v is None:
        return "—"
    return f"{v:+.2f}" + (" ⚠️" if abs(v) > 0.7 else "")
