"""BS-RoFormer SW 6 轨分离（11-09 试小提琴 / 钢琴：Demucs 6 轨分出的钢琴"全是糊的"；见 AI_professor 第 28 讲）。
6 轨：bass 贝斯、drums 鼓、other 其他（小提琴落在这里）、vocals 人声、guitar 吉他、piano 钢琴。
模型：Hugging Face enerjazzer/BS-ROFO-SW-Fixed（MVSep 测的钢琴 SDR 7.83，Demucs 6 轨 2.23），放在 /data/sep/models/extra；
audio-separator 的清单里没有它，结构用 audio-separator 自带的 BSRoformer 代码，权重只按纯数据载入（weights_only=True）。
分段做法照 Music-Source-Separation-Training 的 demix：每段 chunk_size 个采样，重叠 num_overlap，接缝淡入淡出。

两种用法：
- 分离服务（sep_worker.py 的 mode=piano）里：SW().separate(音频) → (原声, {轨名: 数组})，数组是 [2, 采样数]、44100 Hz；
- 命令行：sw_separate.py 音频 输出文件夹 [要哪几轨，逗号分开，默认 piano,other]"""
import os
import subprocess
import sys
import time

import numpy as np

MODEL_DIR = os.environ.get("SW_MODEL_DIR", "/data/sep/models/extra")
NAME = "BS-Rofo-SW-Fixed"
SR = 44100


def load_audio(path):
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True, timeout=900).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).T.copy()


def save_mp3(x, path, kbps=192):
    pcm = np.ascontiguousarray(np.clip(x.T, -1, 1).astype(np.float32)).tobytes()
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
                    "-c:a", "libmp3lame", "-b:a", f"{kbps}k", path], input=pcm, check=True, timeout=900)


class SW:
    """载入一次，分很多首。载入大约几秒，显存几 GB"""

    def __init__(self, model_dir=MODEL_DIR):
        import torch
        import yaml
        from audio_separator.separator.uvr_lib_v5.roformer.bs_roformer import BSRoformer

        class Loader(yaml.SafeLoader):
            pass
        Loader.add_constructor("tag:yaml.org,2002:python/tuple", lambda l, n: tuple(l.construct_sequence(n)))
        cfg = yaml.load(open(os.path.join(model_dir, NAME + ".yaml"), encoding="utf-8"), Loader=Loader)
        model = BSRoformer(**cfg["model"])
        sd = torch.load(os.path.join(model_dir, NAME + ".ckpt"), map_location="cpu", weights_only=True)   # 只读数字，不执行文件里的东西
        model.load_state_dict(sd, strict=True)
        self.torch = torch
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = model.to(self.dev).eval()
        self.names = list(cfg["training"]["instruments"])
        self.C = int(cfg["audio"]["chunk_size"])
        self.step = self.C // int(cfg["inference"].get("num_overlap", 2))
        self.fade = self.C // 10
        w = np.ones(self.C, dtype=np.float32)
        w[:self.fade] = np.linspace(0, 1, self.fade)
        w[-self.fade:] = np.linspace(1, 0, self.fade)
        self.win = torch.from_numpy(w)

    def separate(self, path):
        torch, C, step, fade = self.torch, self.C, self.step, self.fade
        mix_np = load_audio(path)
        mix = torch.from_numpy(mix_np)
        n = mix.shape[1]
        border = C - step
        pad = border if n > 2 * border else 0
        if pad:
            mix = torch.nn.functional.pad(mix[None], (pad, pad), mode="reflect")[0]
        L = mix.shape[1]
        res = torch.zeros((len(self.names), 2, L))
        cnt = torch.zeros(L)
        with torch.no_grad(), torch.autocast(device_type="cuda", enabled=self.dev == "cuda"):
            i = 0
            while i < L:
                part = mix[:, i:i + C]
                ln = part.shape[1]
                if ln < C:
                    part = torch.nn.functional.pad(part[None], (0, C - ln), mode="reflect" if ln > C // 2 + 1 else "constant")[0]
                y = self.model(part[None].to(self.dev))[0].float().cpu()      # [轨, 声道, 采样]
                w = self.win[:ln].clone()
                if i == 0:
                    w[:fade] = 1
                res[..., i:i + ln] += y[..., :ln] * w
                cnt[i:i + ln] += w
                i += step
        res = res / cnt.clamp(min=1e-8)
        if pad:
            res = res[..., pad:-pad]
        return mix_np, {nm: res[k].numpy() for k, nm in enumerate(self.names)}

    def close(self):
        """闲着的时候把显存还回去"""
        del self.model
        if self.dev == "cuda":
            self.torch.cuda.empty_cache()


def main():
    src, out = sys.argv[1], sys.argv[2]
    want = (sys.argv[3] if len(sys.argv) > 3 else "piano,other").split(",")
    t0 = time.time()
    sw = SW()
    _, stems = sw.separate(src)
    os.makedirs(out, exist_ok=True)
    base = os.path.splitext(os.path.basename(src))[0]
    for nm in want:
        save_mp3(stems[nm], os.path.join(out, f"{base}_{nm}.mp3"))
    print(f"分好了：用了 {time.time() - t0:.1f} 秒（{sw.dev}），输出 {', '.join(want)}")


if __name__ == "__main__":
    main()
