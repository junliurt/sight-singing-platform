# -*- coding: utf-8 -*-
"""
建一页测试专用的分析结果（10-22）：端到端测试原来用负责人自己的一次练习当测试页，那一页哪天删了测试就全挂，
也不该拿真人的练习反复测。现在测试自己上传一段"标准答案已知"的演唱，建自己的页。

录音从哪来——第一次试的是 synth.py 合成的纯泛音，网站的伴奏判断把它当成了乐器（整段都是"伴奏"），分出来的人声是空的，
分析报错"录音里几乎测不到歌声"。所以改用 AI 歌手唱的示范当录音（很像真人，网站当人声处理）：
  1. 以测试身份只传谱子，建一页练习曲一的 AI 示范，拿到绮萱（DiffSinger）唱的 MP3 和每个音的时间表；
  2. 用变调（librosa 的 pitch_shift）造"已知的错误"：第 3 小节第 2 个音调高 1 个半音，第 20 小节整小节调低 1 个半音；
  3. 把它当录音，在首页选谱库里的练习曲一上传，等分析和 AI 示范做好。

其他讲究：
  - 用一个单独的测试身份（cookie 里的 sid），名字叫"自动测试（不是用户）"，管理员页上一眼认得出；
  - **拦下 static/fp.js**（收集设备特征的脚本）：测试用的 Edge 跑在负责人的电脑上，设备特征可能和负责人自己的浏览器一样，
    网站会把两者认成同一个人，测试录音就混进负责人的"我的历史"了；
  - 分析出错马上停（看 /job/<编号>/progress 的 status），不空等。
结果写进 测试/测试页.json；以后 conftest.py 默认用这一页。

用法：python 测试/建测试页.py          （已经有、而且页面还在，就什么都不做；加 --new 强制重建）
"""
import json
import os
import secrets
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.environ.get("SING_SITE", "http://127.0.0.1:8090")
INFO = os.path.join(HERE, "测试页.json")
NAME = "自动测试（不是用户）"
SONG = "练习曲一"
NOTE_UP = (3, 1, 1)          # 第 3 小节第 1 遍、第 2 个有音高的音：调高 1 个半音
BAR_DOWN = (20, 1)           # 第 20 小节第 1 遍：整小节调低 1 个半音
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(path, binary=False):
    with NO_PROXY.open(SITE + path, timeout=60) as r:
        data = r.read()
    return data if binary else json.loads(data.decode("utf-8"))


def wait(jid, need_voices=("fixed",), limit=1200):
    """等分析做完、要的 AI 示范做好；出错就停"""
    t0 = time.time()
    while time.time() - t0 < limit:
        st = get(f"/job/{jid}/progress")["status"]
        if st == "error":
            raise SystemExit(f"这一页分析出错了：{SITE}/job/{jid}")
        voices = [v["id"] for v in get(f"/job/{jid}/svs").get("voices", [])] if st == "done" else []
        print(f"  {time.time() - t0:.0f} 秒：{st}；AI 示范：{voices}", flush=True)
        if st == "done" and all(v in voices for v in need_voices):
            return
        time.sleep(15)
    raise SystemExit(f"{limit // 60} 分钟还没做好：{SITE}/job/{jid}")


def upload(pg, audio=None):
    """在首页像真人一样上传：谱库里的快嘴练习，有录音就选上录音（没有就是"只要谱子"）"""
    pg.goto(f"{SITE}/", timeout=60000)
    pg.click("label.choice:has(input[value=__library__])")
    pg.select_option("select[name=library_song]", label=SONG)
    if audio:
        pg.set_input_files("input[type=file][name=file]", audio)
    pg.click("#go-btn")
    pg.wait_for_url("**/job/**", timeout=120000)
    return pg.url.rsplit("/", 1)[-1].split("?")[0]


def make_recording(demo_jid, out_wav):
    """AI 示范的 MP3 → 按时间表把两处变调 → WAV"""
    import librosa
    import numpy as np
    import soundfile as sf
    svs = get(f"/job/{demo_jid}/svs")
    mp3 = out_wav.replace(".wav", "_demo.mp3")
    open(mp3, "wb").write(get(f"/job/{demo_jid}/demo/fixed", binary=True))
    y, sr = librosa.load(mp3, sr=22050, mono=True)
    tl = sorted(svs["timeline"], key=lambda e: e[3])                       # [[小节, 第几遍, 第几个音, 开始秒], ...]
    starts = [e[3] for e in tl] + [len(y) / sr]

    def span(pred):
        idx = [i for i, e in enumerate(tl) if pred(e)]
        return starts[idx[0]], starts[idx[-1] + 1]

    def shift(a, b, steps):
        i, j = int(a * sr), int(b * sr)
        seg = librosa.effects.pitch_shift(y[i:j], sr=sr, n_steps=steps)
        fade = min(int(0.01 * sr), len(seg) // 4)                         # 两头各 10 毫秒淡入淡出，接缝不出咔哒声
        ramp = np.linspace(0, 1, fade)
        seg[:fade] = seg[:fade] * ramp + y[i:i + fade] * (1 - ramp)
        seg[-fade:] = seg[-fade:] * ramp[::-1] + y[j - fade:j] * (1 - ramp[::-1])
        y[i:j] = seg

    shift(*span(lambda e: tuple(e[:3]) == NOTE_UP), 1.0)
    shift(*span(lambda e: tuple(e[:2]) == BAR_DOWN), -1.0)
    sf.write(out_wav, y, sr)


def main(force=False):
    from playwright.sync_api import sync_playwright
    info = json.load(open(INFO, encoding="utf-8")) if os.path.exists(INFO) else {}
    if info.get("jid") and not force:
        try:
            if get(f"/job/{info['jid']}/progress")["status"] == "done":
                print("测试页还在：", info["jid"])
                return info["jid"]
        except Exception:                                    # noqa: BLE001  页面没了就重建
            pass
    sid = info.get("sid") or secrets.token_hex(16)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", headless=True, args=["--no-proxy-server"])
        ctx = b.new_context(viewport={"width": 1000, "height": 1000}, locale="zh-CN")
        ctx.add_cookies([{"name": "sid", "value": sid, "url": SITE}])
        ctx.route("**/static/fp.js*", lambda route: route.fulfill(status=200, body="/* 测试：不收集设备特征 */",
                                                                    headers={"Content-Type": "application/javascript"}))
        pg = ctx.new_page()
        pg.goto(f"{SITE}/me", timeout=60000)                 # 给测试身份起名字
        pg.fill("input[name=name]", NAME)
        pg.click("form[action='/me/name'] button[type=submit]")
        pg.wait_for_timeout(1000)
        demo = info.get("demo_jid")
        try:
            ok = demo and get(f"/job/{demo}/progress")["status"] == "done"
        except Exception:                                    # noqa: BLE001
            ok = False
        if not ok:
            demo = upload(pg)                                # 1. 只传谱子，要一份 AI 示范
            print("AI 示范页：", demo)
        wait(demo, ("fixed",))
        wav = os.path.join(tempfile.mkdtemp(), "自动测试_快嘴练习.wav")
        make_recording(demo, wav)                            # 2. 变调造错误
        jid = upload(pg, wav)                                # 3. 当录音上传
        print("测试页：", jid)
        wait(jid, ("clone", "fixed"))
        b.close()
    json.dump({"sid": sid, "jid": jid, "demo_jid": demo, "name": NAME, "created": time.strftime("%Y-%m-%d %H:%M"),
               "errors_put_in": {"note_up_1": list(NOTE_UP), "bar_down_1": list(BAR_DOWN)}},
              open(INFO, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("测试页：", f"{SITE}/job/{jid}", "（已写进 测试/测试页.json）")
    return jid


if __name__ == "__main__":
    main(force="--new" in sys.argv)
