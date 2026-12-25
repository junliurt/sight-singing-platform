# -*- coding: utf-8 -*-
"""
AI 评语的英文版（10-22）：总评（summary.json）和"和以前比"（progress.json）是本机大模型写的中文。英文页面上用英文版：
  summary_en.json / progress_en.json，放在同一个结果文件夹里，字段和中文的一样，另加 "src"（中文内容的指纹）。
  - 10-22 以前的 43 份总评、15 份"和以前比"由 Claude 翻译；
  - 以后新写的由本机 Gemma（OCR_SECOND_BASE_URL / OCR_SECOND_MODEL，和识谱复核用的同一个）翻，
    提示词里带上 ai_en_examples.json 的范例（Claude 翻的），照同样的说法；分析做完就在后台翻（app.py 的 run_job 末尾）。
  - 中文改了（比如改了谱子重新分析，总评重写了），"src" 对不上，就当没有英文版，重新翻。
  - 英文页面打开时还没有英文版（Gemma 没开、翻失败）：先显示中文，后台再翻一次，下次打开就是英文。
歌词（中文字）在英文里保留中文，放在英文引号里，和谱子上一样。
"""
import hashlib
import json
import os
import re
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
SUMMARY_KEYS = ("verdict", "good", "improve", "next")
PROGRESS_KEYS = ("verdict", "trend", "advice", "better", "still", "again", "new")
CJK = re.compile(r"[一-鿿]")
_busy = set()
_busy_lock = threading.Lock()


def src_hash(data, keys):
    """中文评语的指纹：只看要翻的那几项"""
    text = json.dumps({k: data.get(k) for k in keys}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _get(job_dir, data, name, keys):
    """英文版存在、而且是按现在的中文翻的：返回合好的（中文里的其他字段 + 英文的文字）；否则后台去翻，返回 None"""
    en = _load(os.path.join(job_dir, name + "_en.json"))
    if en and en.get("src") == src_hash(data, keys):
        return dict(data, **{k: en[k] for k in keys if k in en})
    start(job_dir, name, data)
    return None


def summary_en(job_dir, data):
    return _get(job_dir, data, "summary", SUMMARY_KEYS)


def progress_en(job_dir, data):
    return _get(job_dir, data, "progress", PROGRESS_KEYS)


def start(job_dir, name, data):
    """后台翻一份（同一份同时只翻一次）"""
    key = (job_dir, name)
    with _busy_lock:
        if key in _busy:
            return
        _busy.add(key)

    def run():
        try:
            translate_file(job_dir, name, data)
        except Exception as e:                                # noqa: BLE001
            print("AI 评语翻英文没成功：", job_dir, name, e)
        finally:
            with _busy_lock:
                _busy.discard(key)
    threading.Thread(target=run, daemon=True).start()


def ensure_en(job_dir):
    """分析做完以后调：总评、"和以前比"有中文、没有对得上的英文版，就翻（在调用者的线程里做）"""
    for name, keys in (("summary", SUMMARY_KEYS), ("progress", PROGRESS_KEYS)):
        data = _load(os.path.join(job_dir, name + ".json"))
        if not data:
            continue
        en = _load(os.path.join(job_dir, name + "_en.json"))
        if en and en.get("src") == src_hash(data, keys):
            continue
        try:
            translate_file(job_dir, name, data)
        except Exception as e:                                # noqa: BLE001
            print("AI 评语翻英文没成功：", job_dir, name, e)


PROMPT = """You translate feedback written in Chinese for members of a church choir who practise sight-singing from jianpu (numbered notation).
Translate the JSON below into English. Rules:
- Return only a JSON object with exactly the same keys, list lengths and order. Translate every text value; keep numbers as they are.
- Warm, encouraging teacher speaking to the singer as "you"; plain, short sentences; never use he/she. Be faithful: don't add or drop points.
- Terms: 第 N 小节 = bar N; （第2遍） = (2nd time); 心里的"1" = the "1" in your head; 半音 = semitone; 高了一点 / 高了不少 = a little high / quite a bit high;
  长音唱满 = held the long note for its full length; 唱长了 / 唱短了 = held too long / too short; 每分钟 N 拍 = N BPM; 低6 = low 6, 高1 = high 1;
  交给老师 = hand it in to the teacher; 第 N 次 = try N; 唱准的音 = notes in tune; 唱谱 = solfège; 唱词 = lyrics.
- Chinese lyric words stay in Chinese inside straight double quotes, e.g. 第14小节（“根基”处） -> bar 14 ("根基"). Jianpu digits stay digits.

Example input:
{ex_zh}

Example output:
{ex_en}

Input:
{data}"""


def translate_file(job_dir, name, data, base_url=None, model=None, timeout=120):
    """请 Gemma 翻一份，检查通过就写 <name>_en.json"""
    keys = SUMMARY_KEYS if name == "summary" else PROGRESS_KEYS
    base_url = base_url or os.environ.get("OCR_SECOND_BASE_URL") or "http://127.0.0.1:8102/v1"
    model = model or os.environ.get("OCR_SECOND_MODEL") or "gemma-4-31b"
    ex = json.load(open(os.path.join(HERE, "ai_en_examples.json"), encoding="utf-8"))[name]
    src = {k: data.get(k) for k in keys}
    prompt = PROMPT.format(ex_zh=json.dumps(ex["zh"], ensure_ascii=False), ex_en=json.dumps(ex["en"], ensure_ascii=False),
                           data=json.dumps(src, ensure_ascii=False))
    from openai import OpenAI
    client = OpenAI(base_url=base_url, api_key="local", timeout=timeout, max_retries=1)
    last = None
    for _ in range(2):
        r = client.chat.completions.create(model=model, messages=[{"role": "user", "content": prompt}], temperature=0.2,
                                           max_tokens=3000, response_format={"type": "json_object"})
        text = re.sub(r"(?s)^.*</think>", "", r.choices[0].message.content or "").strip()
        m = re.search(r"\{.*\}", text, re.S)
        try:
            en = json.loads(m.group(0) if m else text)
        except ValueError:
            last = "not JSON"
            continue
        if not lyric_free(en, keys) or not same_shape(src, en, keys):
            last = "shape or leftover Chinese"
            continue
        out = {k: en[k] for k in keys if k in en}
        out["src"] = src_hash(data, keys)
        out["by"] = model
        tmp = os.path.join(job_dir, name + "_en.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(job_dir, name + "_en.json"))
        return out
    raise ValueError(f"{name}: {last}")


def same_shape(zh, en, keys):
    """键、列表长度、每条里的字段都和中文一样"""
    for k in keys:
        a, b = zh.get(k), en.get(k)
        if isinstance(a, list):
            if not isinstance(b, list) or len(a) != len(b):
                return False
            for x, y in zip(a, b):
                if isinstance(x, dict) and (not isinstance(y, dict) or set(x) - set(y)):
                    return False
                if isinstance(x, str) and not isinstance(y, str):
                    return False
        elif isinstance(a, str) and a and not (isinstance(b, str) and b):
            return False
    return True


def lyric_free(en, keys):
    """除了引号里的歌词，没有中文字"""
    def strings(v):
        if isinstance(v, str):
            yield v
        elif isinstance(v, list):
            for x in v:
                yield from strings(x)
        elif isinstance(v, dict):
            for x in v.values():
                yield from strings(x)
    for s in (x for k in keys for x in strings(en.get(k))):
        if CJK.search(re.sub(r'"[^"]*"|“[^”]*”|「[^」]*」', "", s)):
            return False
    return True
