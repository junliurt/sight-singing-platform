# -*- coding: utf-8 -*-
"""
在本机算声纹（2026-10-21）：白天往 node3 传大文件只有几十 KB/s，所以大的数据集在这台电脑上算，
只把结果（每段录音几百个数）传上去。做法和网站完全一样：ffmpeg 解码成 16 kHz 单声道 → voice_embed 的去静音、
80 维 fbank、6 秒一段隔 3 秒 → 每段一个向量、平均、归一化。三个模型（现在的 ResNet34、CAM++、ERes2NetV2）共用解码和特征。

数据（都不解压，直接从压缩包里读）：
  vocal92    百度网盘的分卷 zip（Vocal92.z01…z03 + Vocal92.zip）。92 人，每人 5–31 首歌，每首有"清唱"和"朗读"；
             只算清唱。**没有男女标注**，只用来检验认人。歌手按文件夹名排序编成 S01…S92，结果里不留名字。
  jvs_music  jvs_music_ver1.zip。100 人，每人两首：大家都唱的儿歌（song_common）、自选的一首（song_unique），
             只用原始录音 raw.wav（modified 是改过音高的）；singer_info.txt 里有男女。

用法（本机）：
  python embed_local.py vocal92 "D:/BaiduNetdiskDownload/Vocal92 dataset" 输出目录 --models 模型目录
  python embed_local.py jvs_music 路径/jvs_music_ver1.zip 输出目录 --models 模型目录
输出：输出目录/feat_<数据集>_<模型>.npz，字段和 gender_data.py、model_compare.py 的一样
（X、y：1 女 0 男 -1 不知道、spk、extra、files="<人>/<歌>/sing"），可以直接给 voice_eval.py、model_compare.py 用。
"""
import argparse
import os
import struct
import subprocess
import sys
import time
import zlib
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import voice_embed  # noqa: E402

MODEL_FILES = {
    "resnet34": "cnceleb_resnet34_LM.onnx",
    "campplus": "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx",
    "eres2netv2": "3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx",
}
_sess = {}
_model_dir = None


def _init(model_dir):
    global _model_dir
    _model_dir = model_dir


def session(name):
    if name not in _sess:
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        s = ort.InferenceSession(os.path.join(_model_dir, MODEL_FILES[name]), so, providers=["CPUExecutionProvider"])
        _sess[name] = (s, s.get_inputs()[0].name)
    return _sess[name]


def decode(data):
    """wav 的字节 → 16 kHz 单声道 float32（和 voice_embed.load 一样用 ffmpeg，只是从管道读）"""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", str(voice_embed.SR), "-f", "f32le", "-"],
                         input=data, capture_output=True, check=True, timeout=600).stdout
    return np.frombuffer(raw, dtype=np.float32)


def work(item):
    key, data, models = item
    try:
        feats = voice_embed.fbank(voice_embed.voiced(decode(data)))
        S, H = voice_embed.SEG_FRAMES, voice_embed.HOP_FRAMES
        starts = list(range(0, max(1, len(feats) - S + 1), H)) or [0]
        out = {}
        for m in models:
            s, inp = session(m)
            segs = []
            for st in starts:
                e = s.run(None, {inp: feats[st:st + S][None, :, :]})[0][0]
                segs.append(e / (np.linalg.norm(e) + 1e-9))
            v = np.mean(segs, axis=0)
            out[m] = (v / (np.linalg.norm(v) + 1e-9)).astype(np.float32)
        return key, out, len(starts)
    except Exception as e:                                   # noqa: BLE001  坏文件跳过
        return key, str(e)[:120], 0


# ---------------------------------------------------------------- 分卷 zip（Python 的 zipfile 读不了分卷）
class SplitZip:
    """Vocal92.z01、z02、z03、Vocal92.zip 首尾相接看成一个大文件；目录在最后一卷的末尾"""

    def __init__(self, folder, stem="Vocal92"):
        vols = sorted(f for f in os.listdir(folder) if f.startswith(stem + ".z") and f[len(stem) + 2:].isdigit())
        self.paths = [os.path.join(folder, f) for f in vols] + [os.path.join(folder, stem + ".zip")]
        self.sizes = [os.path.getsize(p) for p in self.paths]
        self.start = np.cumsum([0] + self.sizes[:-1]).tolist()
        self.entries = self._central()

    def _central(self):
        d = open(self.paths[-1], "rb").read()
        out, pos = [], 0
        while True:
            i = d.find(b"PK\x01\x02", pos)
            if i < 0:
                break
            flags, method = struct.unpack("<HH", d[i + 8:i + 12])
            csize, usize = struct.unpack("<II", d[i + 20:i + 28])
            nl, el, cl, disk = struct.unpack("<HHHH", d[i + 28:i + 36])
            off, = struct.unpack("<I", d[i + 42:i + 46])
            raw = d[i + 46:i + 46 + nl]
            name = raw.decode("utf-8") if flags & 0x800 else raw.decode("gbk", "replace")
            out.append(dict(name=name, method=method, csize=csize, usize=usize, disk=disk, off=off))
            pos = i + 46 + nl + el + cl
        return out

    def _read(self, pos, n):
        buf = b""
        while n > 0:
            k = max(i for i, s in enumerate(self.start) if s <= pos)
            with open(self.paths[k], "rb") as fh:
                fh.seek(pos - self.start[k])
                b = fh.read(min(n, self.sizes[k] - (pos - self.start[k])))
            buf += b
            pos += len(b)
            n -= len(b)
        return buf

    def read(self, e):
        p = self.start[e["disk"]] + e["off"]
        h = self._read(p, 30)
        assert h[:4] == b"PK\x03\x04", "本地文件头不对：" + e["name"]
        nl, el = struct.unpack("<HH", h[26:30])
        data = self._read(p + 30 + nl + el, e["csize"])
        data = zlib.decompress(data, -15) if e["method"] == 8 else data
        assert len(data) == e["usize"], "解压后大小不对：" + e["name"]
        return data


def items_vocal92(folder):
    z = SplitZip(folder)
    sings = []
    for e in z.entries:
        p = e["name"].split("/")
        if not e["name"].lower().endswith(".wav") or len(p) < 4:
            continue
        base = p[-1]
        if "朗读" in base or "朗诵" in base or base == "歌词.wav":
            continue
        if "清唱" not in base and "演唱" not in base:
            continue
        sings.append((p[1].rstrip("_"), p[-2], e))
    singers = sorted({s for s, _, _ in sings})
    sid = {s: f"S{k + 1:02d}" for k, s in enumerate(singers)}
    print(f"vocal92：{len(singers)} 人，{len(sings)} 段清唱", flush=True)
    for s, song, e in sings:
        yield f"{sid[s]}/{song}/sing", -1, "vocal92:" + sid[s], "", (lambda e=e: z.read(e))


def items_jvs(zpath):
    import zipfile
    z = zipfile.ZipFile(zpath)
    info = {}
    for line in z.read("jvs_music_ver1/singer_info.txt").decode("utf-8").splitlines()[1:]:
        p = line.split()
        if len(p) >= 2 and p[1] in ("m", "f"):
            info[p[0]] = 1 if p[1] == "f" else 0
    names = [n for n in z.namelist() if n.endswith("/wav/raw.wav")]
    print(f"jvs_music：{len(info)} 人，{len(names)} 段（女 {sum(info.values())} 人）", flush=True)
    for n in sorted(names):
        spk, song = n.split("/")[1], n.split("/")[2]           # song_common / song_unique
        yield f"{spk}/{song}/sing", info.get(spk, -1), "jvs_music:" + spk, "", (lambda n=n: z.read(n))


def items_folder(folder, name):
    """转好的 FLAC 文件夹（<人>/<歌>/sing.flac，比如传到服务器上的 vocal92_flac）：结果和直接读压缩包一样（键、编号都相同）"""
    keys = []
    for spk in sorted(os.listdir(folder)):
        d = os.path.join(folder, spk)
        if not os.path.isdir(d):
            continue
        for song in sorted(os.listdir(d)):
            f = os.path.join(d, song, "sing.flac")
            if os.path.exists(f):
                keys.append((spk, song, f))
    print(f"{name}：{len({k[0] for k in keys})} 人，{len(keys)} 段（FLAC 文件夹）", flush=True)
    for spk, song, f in keys:
        yield f"{spk}/{song}/sing", -1, f"{name}:{spk}", "", (lambda f=f: open(f, "rb").read())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=("vocal92", "jvs_music", "vocal92_flac"))
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--models", required=True, help="三个 ONNX 模型所在的文件夹")
    ap.add_argument("--procs", type=int, default=9)
    a = ap.parse_args()
    models = [m for m, f in MODEL_FILES.items() if os.path.exists(os.path.join(a.models, f))]
    print("模型：", models, flush=True)
    meta = list(items_vocal92(a.src) if a.kind == "vocal92" else items_jvs(a.src) if a.kind == "jvs_music"
                else items_folder(a.src, "vocal92"))
    if a.kind == "vocal92_flac":
        a.kind = "vocal92"                                     # 输出文件名和直接读压缩包时一样：feat_vocal92_<模型>.npz
    res, t0, nseg, B = {}, time.time(), 0, 60
    with Pool(a.procs, initializer=_init, initargs=(a.models,)) as pool:
        for b in range(0, len(meta), B):                    # 一批一批读（Pool 会把整个输入一口气读进内存，14 GB 放不下）
            batch = [(key, get(), models) for key, y, spk, extra, get in meta[b:b + B]]
            for key, r, ns in pool.imap_unordered(work, batch, chunksize=1):
                res[key] = r
                nseg += ns
                if not isinstance(r, dict):
                    print("  跳过", key, r, flush=True)
            print(f"  {min(b + B, len(meta))}/{len(meta)}，{nseg} 个 6 秒段，{time.time() - t0:.0f} 秒", flush=True)
    keep = [m for m in meta if isinstance(res.get(m[0]), dict)]
    os.makedirs(a.out, exist_ok=True)
    for mo in models:
        np.savez_compressed(os.path.join(a.out, f"feat_{a.kind}_{mo}.npz"),
                            X=np.stack([res[m[0]][mo] for m in keep]), y=np.array([m[1] for m in keep]),
                            spk=np.array([m[2] for m in keep]), extra=np.array([m[3] for m in keep]),
                            files=np.array([m[0] for m in keep]))
    print(f"存好：{len(keep)} 段（坏的 {len(meta) - len(keep)}），{nseg} 个 6 秒段，用了 {time.time() - t0:.0f} 秒", flush=True)
