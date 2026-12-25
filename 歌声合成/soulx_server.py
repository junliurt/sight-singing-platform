# -*- coding: utf-8 -*-
"""
克隆声音（SoulX-Singer）常驻（10-27）：模型载入一次、一直留在显卡上，来一份做一份。
以前每做一份克隆示范都重新启动程序、载入 7 亿参数的模型：载入程序库 1.4 秒 + 载入模型 8.3 秒，占一份 16–19 秒的一大半。

由 svs_worker.py 在第一次要做克隆时启动（用 SoulX 自己的 Python 环境 venv-soulx310），之后一直开着；
它退出了，下次要用时 svs_worker 再启动。通讯：本机的 unix socket（SOCK），一次连接一份请求，
发一行 JSON（和 cli.inference 的参数一样：prompt_wav_path、prompt_metadata_path、target_metadata_path、save_dir、pitch_shift、control），
回一行 JSON：{"ok": true, "seconds": 合成用时} 或 {"ok": false, "error": "..."}。一次只做一份（显卡上只有一个模型），别的排队。
显存：模型 1.4 GB 常驻；每份做完 empty_cache，合成时多用的几 GB 还回去。
  python soulx_server.py SOCK
"""
import json
import os
import socket
import sys
import threading
import time
import traceback
from types import SimpleNamespace

SOULX_DIR = os.environ.get("SOULX_DIR", "/data/svs/soulx")
MODEL = os.environ.get("SOULX_MODEL", "/data/svs/models/SoulX-Singer/model.pt")
sys.path.insert(0, SOULX_DIR)
os.chdir(SOULX_DIR)

import torch  # noqa: E402
from soulxsinger.utils.file_utils import load_config  # noqa: E402
from cli import inference as I  # noqa: E402

LOCK = threading.Lock()


def main(sock_path):
    t0 = time.time()
    config = load_config("soulxsinger/config/soulxsinger.yaml")
    model = I.build_model(MODEL, config, "cuda", use_fp16=True)
    print(f"SoulX 常驻：模型载入 {time.time() - t0:.1f} 秒，显存 {torch.cuda.memory_allocated() / 1e9:.1f} GB", flush=True)
    if os.path.exists(sock_path):
        os.remove(sock_path)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    os.chmod(sock_path, 0o600)
    srv.listen(8)

    def serve(conn):
        with conn:
            try:
                req = json.loads(conn.makefile("r", encoding="utf-8").readline())
                args = SimpleNamespace(device="cuda", auto_shift=False, use_fp16=True,
                                       phoneset_path="soulxsinger/utils/phoneme/phone_set.json",
                                       pitch_shift=int(req.get("pitch_shift", 0)), control=req.get("control", "score"),
                                       prompt_wav_path=req["prompt_wav_path"], prompt_metadata_path=req["prompt_metadata_path"],
                                       target_metadata_path=req["target_metadata_path"], save_dir=req["save_dir"])
                with LOCK:
                    t = time.time()
                    try:
                        I.process(args, config, model)
                    finally:
                        torch.cuda.empty_cache()
                out = {"ok": True, "seconds": round(time.time() - t, 1)}
            except Exception as e:                             # noqa: BLE001
                out = {"ok": False, "error": f"{type(e).__name__}: {e}"[-800:]}
                traceback.print_exc()
            try:
                conn.sendall((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError:
                pass

    while True:
        conn, _ = srv.accept()
        threading.Thread(target=serve, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main(sys.argv[1])
