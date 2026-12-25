# -*- coding: utf-8 -*-
"""
用 DiffSinger 声音包把 .ds 唱出来：时长 → 音高 → (气息等，声音包有才做) → 声学 → 声码器，各段按 offset 拼起来。
  python render.py 输入.ds 声音包目录 输出.wav [--lang zh] [--steps 20] [--speaker 名字]
和 diffsinger-utau 自带的 dsutau 一样，只是声音包没有 dsvariance（比如波音リツ）时跳过那一步。
"""
import argparse
import os
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import soundfile as sf

# onnxruntime 默认开满所有核的线程；服务里限定了 CPU 配额，线程多了反而慢。按 OMP_NUM_THREADS 来
_THREADS = int(os.environ.get("OMP_NUM_THREADS", "0") or 0)
# 显卡（10-20 起）：装了 onnxruntime-gpu 就先用显卡（CUDA），不行自动退回 CPU；SVS_DS_GPU=0 强制用 CPU。
# CUDA / cuDNN 的库用这个环境里 torch 带的 nvidia-* 包（preload_dlls 先加载好），不用另装
_GPU = os.environ.get("SVS_DS_GPU", "1") != "0" and "CUDAExecutionProvider" in ort.get_available_providers()
if _GPU:
    try:
        ort.preload_dlls()
    except Exception:                                  # noqa: BLE001  老版本没有这个函数：靠系统里的 CUDA 库
        pass
# 卷积算法按经验挑（10-27）：默认（EXHAUSTIVE）每遇到一个新长度就把 cuDNN 的几种算法都真跑一遍再挑，我们每段长度不同、每份示范又重新启动，
# 试的时间比算的还多；HEURISTIC 合成 9.0 → 5.1 秒（绮萱唱 80 秒的《到主前》），音质一样（见 AI_professor/14-AI示范的显卡加速.md）
_CUDA = ("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC"})
_PROVIDERS = [_CUDA, "CPUExecutionProvider"] if _GPU else ["CPUExecutionProvider"]
_USED = []                                             # 每个模型实际用的是什么（CUDA 载入失败时会悄悄退回 CPU）
_OrigSession = ort.InferenceSession


class _Session(_OrigSession):
    def __init__(self, path_or_bytes, sess_options=None, *a, **kw):
        sess_options = sess_options or ort.SessionOptions()
        if _THREADS > 0:
            sess_options.intra_op_num_threads = _THREADS
            sess_options.inter_op_num_threads = 1
        if _GPU:                                       # diffsinger-utau 的 load_model 默认 device='cpu'、自己传了只用 CPU，要盖掉
            kw["providers"] = _PROVIDERS
        else:
            kw.setdefault("providers", _PROVIDERS)
        super().__init__(path_or_bytes, sess_options, *a, **kw)
        _USED.append(self.get_providers()[0])


ort.InferenceSession = _Session

from diffsinger_utau.voice_bank import pred_all  # noqa: E402
from diffsinger_utau.voice_bank.commons import voice_bank_reader as vbr
from diffsinger_utau.voice_bank.commons.ds_reader import DSReader

# 声音包没有 dsvariance 时不报错
_DSVariance = vbr.VoiceBankReader.DSVariance


def _safe_variance(path, *a, **kw):
    return _DSVariance(path, *a, **kw) if Path(path).exists() else None


vbr.VoiceBankReader.DSVariance = staticmethod(_safe_variance)


# character.yaml 里的 subbanks 只写了 color 和 suffix 时（LUNAI 的声音包）也能读
def _subbank_init(self, color=None, prefix="", suffix="", tone_ranges=None, **_):
    self.color, self.prefix, self.suffix, self.tone_ranges = color, prefix, suffix, tone_ranges


vbr.VoiceBankReader.CharacterReader.SubBank.__init__ = _subbank_init

SPEEDUP = 20   # 老格式的声学模型（如波音リツ，depth 是整数步数 400）：每 20 步跳一次，相当于 20 步


def coerce(model):
    """老一点的声音包，ONNX 模型要的数字类型和程序给的不一样（整数 / 小数）：按模型声明的类型转一下"""
    orig = model.predict

    def predict(inputs):
        if model.session is None:
            model.load_model()
        types = {i.name: i.type for i in model.session.get_inputs()}
        if "speedup" in types and "speedup" not in inputs:
            inputs["speedup"] = np.array(SPEEDUP, dtype=np.int64)
        for k, v in list(inputs.items()):
            t = types.get(k)
            if t == "tensor(int64)" and getattr(v, "dtype", None) != np.int64:
                inputs[k] = np.asarray(v).astype(np.int64)
            elif t == "tensor(float)" and getattr(v, "dtype", None) != np.float32:
                inputs[k] = np.asarray(v).astype(np.float32)
        return orig(inputs)

    model.predict = predict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ds"); ap.add_argument("voice"); ap.add_argument("out")
    ap.add_argument("--lang", default="zh"); ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--speaker", default=None); ap.add_argument("--gender", type=float, default=0.0)
    a = ap.parse_args()
    t0 = time.time()
    r = vbr.VoiceBankReader(Path(a.voice))
    for part in (r.get_dsdur(), r.get_dspitch(), r.get_dsvariance(), r.get_dsacoustic(), r.get_dsvocoder()):
        for m in vars(part).values() if part else ():
            if hasattr(m, "session") and hasattr(m, "input_names") and callable(getattr(m, "predict", None)):
                coerce(m)
    # diffsinger-utau 的小毛病：方差模型只有一个输出（比如只预测 tension，LUNAI 的声音包）时，
    # 它拿到的是单个数组而不是列表，结果只取到第一帧。这里让它永远拿到列表
    vm = getattr(r.get_dsvariance(), "variance_model", None)
    if vm is not None:
        _orig_vm = vm.predict
        vm.predict = lambda inputs: (lambda o: o if isinstance(o, (list, tuple)) else [o])(_orig_vm(inputs))
    dur, pit, var, aco, voc = (pred_all.PredDuration(r.get_dsdur()), pred_all.PredPitch(r.get_dspitch()),
                               pred_all.PredVariance(r.get_dsvariance()) if r.get_dsvariance() else None,
                               pred_all.PredAcoustic(r.get_dsacoustic()), pred_all.PredVocoder(r.get_dsvocoder()))
    t_load = time.time() - t0
    sr = r.get_dsvocoder().sample_rate
    pieces = []
    for sec in DSReader(Path(a.ds)).read_ds():
        d = DSReader.DSSection(dict(sec))
        d["ph_dur"] = " ".join(str(round(x, 6)) for x in dur.predict(DSReader.DSSection(dict(sec)), lang=a.lang, speaker=a.speaker).tolist())
        f0 = pit.predict(d, lang=a.lang, speaker=a.speaker, key_shift=0, steps=10)
        d["f0_seq"] = " ".join(str(round(f, 4)) for f in f0.tolist())
        d["f0_timestep"] = str(pit.timestep)
        if var is not None:
            for k, v in var.predict(d, lang=a.lang, speaker=a.speaker, key_shift=0, steps=10, retake_all=True).items():
                v = np.atleast_1d(np.asarray(v, dtype=np.float32))
                if v.size <= 1:                   # 这个声音包不预测的参数（只给了一个数）跳过
                    continue
                d[k] = " ".join(str(round(float(x), 4)) for x in v)
                d[f"{k}_timestep"] = str(var.timestep)
        mel = aco.predict(d, lang=a.lang, speaker=a.speaker, steps=a.steps, gender=a.gender)
        f0v = pred_all.resample_align_curve(f0, original_timestep=pit.timestep, target_timestep=voc.timestep,
                                            align_length=mel.shape[1])
        wav = np.asarray(voc.predict(mel, f0v), dtype=np.float32).reshape(-1)
        pieces.append((int(round(float(sec["offset"]) * sr)), wav))
    mix = np.zeros(max(s + len(w) for s, w in pieces), dtype=np.float32)
    for s, w in pieces:
        mix[s:s + len(w)] += w
    mix *= 0.9 / max(1e-6, float(np.abs(mix).max()))        # 音量统一到最响 0.9（各声音包的输出音量不一样）
    sf.write(a.out, mix, sr)
    print(f"完成：{a.out}，{len(mix) / sr:.1f} 秒的歌声，载入模型 {t_load:.1f} 秒，合成 {time.time() - t0 - t_load:.1f} 秒"
          f"（{'显卡' if _USED and all(p == 'CUDAExecutionProvider' for p in _USED) else 'CPU' if not any(p == 'CUDAExecutionProvider' for p in _USED) else '部分显卡'}）")


if __name__ == "__main__":
    main()
