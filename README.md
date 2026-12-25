# 视唱练习网站 Sight-Singing Practice

[English](#english) · [中文](#视唱练习网站-sight-singing-practice)

上传一段清唱录音，网站告诉你**哪个音唱高了、哪个音唱低了、哪里抢拍拖拍**，在简谱上逐个音标出来。谱子可以从谱库里选，也可以拍一张简谱照片，让 AI 识别出来。

最初是给一个业余合唱班练视唱做的，已经分析过两百多段练习录音。全部在自己的服务器上运行，不需要注册账号，手机、电脑都能用，有中英文界面。

| 谱上逐个音标出唱准没有 | 音高曲线：你唱的（黑线）和该唱的（圆头条） |
|---|---|
| ![结果页：简谱上标出唱偏的音](docs/images/result.png) | ![音高曲线](docs/images/pitch.png) |

（截图是本机试用的样子：用电脑合成的一段《小星星》，故意唱错了两处。）

## 能做什么

**核心功能**（不需要显卡，装好就能用）

- **音准分析**：逐个音测出唱高或唱低了多少（单位是半音），在简谱上用颜色标出来，并给出“唱准”“唱稳”两个分数。整首唱得偏高或偏低，不算每个音的错。
- **节奏和速度**：测出整体速度、每个音是早了还是晚了、长了还是短了。
- **音高曲线**：你唱的音高画成曲线，叠在谱上该唱的音上；点谱上的音，曲线跳到那里，录音也从那里放。
- **回放**：一边放录音，一边在谱上走进度。
- **谱子编辑器**：在网页上直接改简谱（音高、时值、高低音点、反复记号、歌词），保存后重新分析。
- **谱库**：大家一起用的曲目库，识谱或改过的谱子可以加进去，下次直接选。
- **我的历史和进步曲线**：不用注册，同一个浏览器练过的都记着；同一首歌练了好几次，会画出进步曲线，并和上一次比。
- **管理员页**：查看所有记录、处理有问题的结果、管理谱库。
- **中英文界面**，手机友好，结果可以导出 PDF 报告。

**AI 功能**（接一个 AI 模型就能用：自己部署，或用云端服务）

- **看图识谱**：截图、照片或 PDF 里的简谱，自动认成可编辑的谱子，再到编辑器里核对。专门对付 AI 模型看不准的细节：用图像测量数横线、高低音点、附点，大模型只负责认数字。多页 PDF、合唱谱选声部都支持。
- **AI 总评**：根据分析结果，用大白话写一段点评和练习建议。

**更多可选功能**（需要显卡和额外的模型，按需打开）

- **伴奏分离**：跟着伴奏唱也能分析，先把人声分出来。
- **AI 示范唱**：用 AI 歌手把谱子唱一遍给你听，可以换不同的声音、换调。
- **认出同一个人**：不填名字，靠声纹和设备特征认出是同一个人，历史记录自动归到一起。
- **听出唱的是谱还是词**：语音识别判断你唱的是“do re mi”还是歌词。
- **音频工具**：分离伴奏和人声、歌曲移调（变调不变速）、分离钢琴。

## 快速试用（本机，不需要显卡）

需要 Python 3.11 以上和 [ffmpeg](https://ffmpeg.org/)。

```bash
git clone <本仓库地址>
cd <仓库文件夹>
pip install -r 网站/requirements.txt
cd 网站
# Windows PowerShell：
.\本地运行.ps1
# macOS / Linux：
bash 本地运行.sh
```

浏览器打开 http://localhost:8090/ ，从谱库选一首（自带《练习曲一》《小星星》《欢乐颂》《奇异恩典》等），上传你的清唱录音，二三十秒后就能看到结果。

想打开看图识谱和 AI 总评，见 [部署说明](网站/部署说明.md) 第三节：设置一个兼容 OpenAI 接口的视觉模型地址就行。

## 部署到服务器

见 [网站/部署说明.md](网站/部署说明.md)：Linux 服务器、systemd、nginx、管理员密码、各可选功能怎么打开、隐私注意事项。

## 文件夹

| 位置 | 内容 |
|---|---|
| `网站/` | 网站程序（FastAPI 后端 `app.py`；`static/` 里是 Vue 3 写的简谱组件、谱子编辑器、音高曲线） |
| `analyze_singing.py` | 音准分析：测音高、和谱子对齐、算每个音的偏差 |
| `速度节奏分析/` | 速度和节奏分析 |
| `看图识谱/` | 识谱：`score_ocr.py`（调用大模型）、`marks.py`（图像测量横线和点）、`examples/`（给模型看的示范） |
| `伴奏分离/`、`歌声合成/`、`声纹/`、`语音识别/` | 可选功能，各有说明 |
| `测试/` | 自动化测试（pytest + Playwright），见 `AI_professor/09-测试手册.md` |
| `AI_professor/` | **网站开发教程**：以这个网站为例，从后端、前端、部署讲到音准算法、识谱、声纹、AI 模型，三十多讲，适合想学做网站、做音频分析的人 |
| `练习曲一.score.txt` | 谱子文件格式说明和示例 |

## 谱子文件格式

一行一个小节，每个音写成 `唱名:拍数`：

```
title: 小星星
key: C
beats_per_bar: 4
tempo: 90

1:1 1:1 5:1 5:1
# 词1: Twin kle twin kle
6:1 6:1 5:2
```

低音写 `5_`，高音写 `1'`，升降写 `#4`、`b7`，反复记号 `|:` `:|`，圆滑线、延音线、不唱的前奏小节都有写法。完整说明见 [练习曲一.score.txt](练习曲一.score.txt) 开头。一般不用手写：识谱或在编辑器里改，网站会生成。

## 原理简介

- 测音高用 pYIN（librosa）；有显卡时可以换成 RMVPE，颤音和带伴奏的录音测得更准。
- 先找出你唱的“1”在哪个音高（整首偏高、偏低不算错），再按节拍把录音和谱子对齐，然后逐个音比较。
- “唱准”看每个音偏了多少，“唱稳”看同一个音每次唱得一不一样、调有没有越唱越跑。详细推导见 `AI_professor/16-音准评分-唱准和唱稳.md`、`26-唱稳按文献-散开和跑调.md`。

## 许可证

[MIT](LICENSE)。第三方：Vue 3（MIT）、ECharts（Apache-2.0）在 `网站/static/`；`rmvpe_f0.py` 里的模型代码来自 RMVPE 和 SoulX-Singer（Apache-2.0，文件开头写明了出处）。各可选功能用到的模型（识谱用的大模型、伴奏分离、AI 歌手、声纹、语音识别）不在本仓库里，请按各自的许可证下载使用。

自带的示例谱子：《练习曲一》《练习曲二》是为本项目写的；《小星星》《欢乐颂》《奇异恩典》是公版歌曲。

---

## English

Upload an a cappella recording and the site shows **which notes were sharp or flat and where you rushed or dragged**, note by note on a jianpu (numbered musical notation) score. Pick a song from the shared library, or snap a photo of a jianpu score and let AI read it.

Built for an amateur choir's sight-singing practice and used on more than two hundred practice recordings. Self-hosted, no sign-up, works on phones, Chinese and English UI.

**Core (no GPU needed):** per-note pitch deviation in semitones with two scores (accuracy and stability), tempo and rhythm analysis, a pitch curve linked to the score, playback with a moving cursor, an in-browser jianpu editor, a shared song library, practice history and progress charts without accounts, an admin page, PDF reports.

**With an AI model (self-hosted or cloud, any OpenAI-compatible vision API):** jianpu OCR from screenshots, photos or PDFs (image measurement counts underlines and octave dots; the model only reads the digits), and a plain-language AI summary of each attempt.

**Optional, GPU + extra models:** accompaniment separation, AI singing demos in several voices, recognising the same singer by voiceprint, detecting solfège vs lyrics, and audio tools (vocal/accompaniment split, pitch shift, piano separation).

**Try it locally:** Python 3.11+ and ffmpeg, then `pip install -r 网站/requirements.txt`, `cd 网站`, and run `本地运行.ps1` (Windows) or `bash 本地运行.sh` (macOS/Linux). Open http://localhost:8090/. Deployment notes are in `网站/部署说明.md` (Chinese).

Most code comments and the 30+ chapter developer tutorial in `AI_professor/` are in Chinese; chapter 24 on jianpu OCR also has an English version.

License: MIT.
