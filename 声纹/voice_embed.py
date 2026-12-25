# -*- coding: utf-8 -*-
"""
声纹：把一段唱歌的录音变成 192 个数字（说话人特征向量）。同一个人的两段录音，向量的夹角小（余弦相似度高）。

模型（10-23 起）：3D-Speaker（阿里达摩院）的 ERes2NetV2，在 20 万中文说话人上训练，ONNX 格式，71 MB，CPU 上跑。
  四个唱歌数据集（Vocal92、JVS-MuSiC、M4Singer、OpenSinger）上认人都比原来的 WeSpeaker ResNet34-LM（CN-Celeb，256 个数）准，
  见 声纹/说明.md 和 开发过程记录 7.113。文件在 node3 的 /data/voice/models/；换回原来的：环境变量 VOICE_MODEL 指向
  cnceleb_resnet34_LM.onnx（网站只拿同一个模型算的声纹比，voice.json 里记着是哪个模型）。
环境：node3 的 /data/voice/venv（onnxruntime、kaldi-native-fbank、numpy），和网站、别的服务分开。

做法：
  1. ffmpeg 解码成 16 kHz 单声道；
  2. 去掉安静的部分（换气、停顿、开头结尾的空白），只留唱的地方；
  3. 80 维 Kaldi fbank（25 毫秒一帧、10 毫秒一步），减去均值；
  4. 切成 6 秒一段（重叠一半），每段算一个向量，平均后归一化。分段平均比整段一次算更稳：
     一首歌里高音、低音、长音、快嘴各不相同，平均以后更接近"这个人的声音"本身。

用法（node3 上）：
  /data/voice/venv/bin/python voice_embed.py 录音1 录音2 …        → 打印两两相似度
  /data/voice/venv/bin/python voice_embed.py --json 录音            → 一行 JSON（网站分析完调用，存成 voice.json）
  python -c "import voice_embed; v = voice_embed.embed('a.mp3')"  → 192 维向量（numpy）
"""
import os
import subprocess
import sys

import numpy as np

MODEL = os.environ.get("VOICE_MODEL", "/data/voice/models/3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx")
SR = 16000
SEG_FRAMES = 600          # 6 秒（10 毫秒一帧）
HOP_FRAMES = 300
_session = None


def load(path):
    """任何格式 → 16 kHz 单声道 float32（-1…1）"""
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True, timeout=300).stdout
    return np.frombuffer(raw, dtype=np.float32)


def voiced(wav, frame=400, hop=160, below_peak_db=35.0):
    """去掉安静的部分：按 25 毫秒一帧算音量，比最响的那一段低 35 dB 以上的帧丢掉，留下的帧拼起来"""
    n = 1 + max(0, (len(wav) - frame) // hop)
    if n < 10:
        return wav
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    db = 10 * np.log10(np.mean(wav[idx] ** 2, axis=1) + 1e-10)
    keep = db > np.percentile(db, 98) - below_peak_db
    out = np.concatenate([wav[i * hop:i * hop + hop] for i in np.nonzero(keep)[0]]) if keep.any() else wav
    return out if len(out) > SR else wav            # 剩下不到 1 秒就不删了


def fbank(wav):
    import kaldi_native_fbank as knf
    opts = knf.FbankOptions()
    opts.frame_opts.samp_freq = SR
    opts.frame_opts.dither = 0.0
    opts.frame_opts.frame_length_ms = 25
    opts.frame_opts.frame_shift_ms = 10
    opts.mel_opts.num_bins = 80
    f = knf.OnlineFbank(opts)
    f.accept_waveform(SR, (wav * 32768.0).tolist())   # 两个模型训练时用的都是 16 位整数的幅度（减了均值，其实缩放不影响）
    f.input_finished()
    feats = np.array([f.get_frame(i) for i in range(f.num_frames_ready)], dtype=np.float32)
    return feats - feats.mean(axis=0, keepdims=True)


def session():
    global _session
    if _session is None:
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 2                    # 和分析程序一样，每次最多用 2 个核
        s = ort.InferenceSession(MODEL, so, providers=["CPUExecutionProvider"])
        _session = (s, s.get_inputs()[0].name)       # 输入的名字各模型不一样（WeSpeaker 叫 feats）
    return _session


def embed(path, return_segments=False):
    """一段录音 → 归一化的向量（以及每 6 秒一段的向量）"""
    feats = fbank(voiced(load(path)))
    starts = list(range(0, max(1, len(feats) - SEG_FRAMES + 1), HOP_FRAMES)) or [0]
    segs = []
    for s in starts:
        x = feats[s:s + SEG_FRAMES][None, :, :]
        s, inp = session()
        e = s.run(None, {inp: x})[0][0]
        segs.append(e / (np.linalg.norm(e) + 1e-9))
    segs = np.array(segs)
    v = segs.mean(axis=0)
    v = v / (np.linalg.norm(v) + 1e-9)
    return (v, segs) if return_segments else v


def cosine(a, b):
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--json"]:                   # 网站用：一段录音 → 一行 JSON（向量、段数、段间一致度）
        import json
        v, segs = embed(sys.argv[2], return_segments=True)
        print(json.dumps({"v": [round(float(x), 5) for x in v], "segments": int(len(segs)),
                          "consistency": round(float(np.mean(segs @ v)), 3), "model": os.path.basename(MODEL)}))
        sys.exit(0)
    paths = sys.argv[1:]
    vecs = [embed(p) for p in paths]
    names = [os.path.basename(p)[:24] for p in paths]
    for i, a in enumerate(vecs):
        print(names[i].ljust(26), " ".join(f"{cosine(a, b):5.2f}" for b in vecs))
