#!/usr/bin/env bash
# 在自己电脑上试运行视唱网站（macOS / Linux）
#   cd 到这个文件夹，然后：  bash 本地运行.sh
#   浏览器打开 http://localhost:8090/ ，按 Ctrl+C 停止。
# 数据（上传的录音、分析结果、谱库）放在本文件夹的 data/ 里。
# 默认不接模型：网站自动关掉"上传谱子截图"和 AI 总评，只能选谱库里的曲子。
# 要接模型，先设好环境变量再运行，例如：
#   OCR_BASE_URL=http://127.0.0.1:8101/v1 OCR_MODEL=你的模型名 bash 本地运行.sh
cd "$(dirname "$0")"
export OCR_BASE_URL="${OCR_BASE_URL:-http://none/v1}"   # 指到不存在的地址 = 不接模型
export PYTHONIOENCODING=utf-8
exec python3 -m uvicorn app:app --host 127.0.0.1 --port 8090 --reload   # --reload：改了程序自动重启
