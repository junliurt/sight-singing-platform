# -*- coding: utf-8 -*-
"""
"更多专业测量分析"的内容整理：把音准报告（report.md）和速度节奏报告（rhythm_report.md）拆成小节，重新编号：
  1. 音准的详细数据：1.1 有没有跑调（各段整体偏移）、1.2 每个小节的整体偏移、1.3 音程有问题的音、1.4 音高曲线（图由调用方放）
  2. 节奏与速度的详细数据：2.1 时值比例、2.2 长音唱满了吗
  3. 名词解释（summary.GLOSSARY，由调用方放）
网页和 PDF 共用。
"""
import os
import re

import markdown

NUMERAL = re.compile(r"^[一二三四五六七八九十]+、\s*")


def md_html(text):
    """一节报告 markdown → HTML。英文页面先按句式翻成英文（report_en.py；报告文件本身不改，别处还要从里面读数字）"""
    if not text.strip():
        return ""
    import i18n
    if i18n.is_en():
        import report_en
        text = report_en.translate(text)
    return markdown.markdown(text.replace("你唱的", "所唱的"), extensions=["tables"])


def sections(path):
    """报告 → (开头的说明, [(小标题, 正文 markdown), ...])。去掉报告自己的大标题和"图"那一节"""
    if not os.path.exists(path):
        return "", []
    text = open(path, encoding="utf-8").read()
    text = re.sub(r"^# .*\n", "", text, count=1)
    text = re.sub(r"(?m)^## 图\n.*", "", text, flags=re.S)
    parts = re.split(r"(?m)^## +", text)
    intro, out = parts[0].strip(), []
    for p in parts[1:]:
        title, _, body = p.partition("\n")
        out.append((NUMERAL.sub("", title.strip()), body.strip()))
    return intro, out


def split_title(title):
    """"时值比例（实际长度 ÷ 谱上长度…）" → ("时值比例", "实际长度 ÷ 谱上长度…")；没有括号就原样"""
    m = re.match(r"^(.*?)（(.*)）$", title)
    return (m.group(1), m.group(2)) if m else (title, "")


def pitch_parts(job_dir):
    """[(编号, 标题, markdown), ...]，不含 1.4 音高曲线"""
    intro, secs = sections(os.path.join(job_dir, "report.md"))
    out = [("1", "音准的详细数据", intro)]
    for i, (t, body) in enumerate(secs, 1):
        if t == "音程有问题的音":
            body = interval_now(job_dir, body)
        out.append((f"1.{i}", t, body))
    return out


def interval_now(job_dir, body):
    """第三节"音程有问题的音"按现在的门槛现写（summary.interval_md，和谱子上的颜色同一批音）。
    11-04 红色门槛改成 1.10 时加的：旧结果的 report.md 里写死了当时的"1.20 以上标红"和当时的名单。写不出来就用报告里原来的"""
    try:
        import summary
        return "\n".join(summary.interval_md(job_dir)).strip() or body
    except Exception:  # noqa: BLE001
        return body


def rhythm_parts(job_dir):
    intro, secs = sections(os.path.join(job_dir, "rhythm_report.md"))
    if not intro and not secs:
        return []
    out = [("2", "节奏与速度的详细数据", intro)]
    for i, (t, body) in enumerate(secs, 1):
        short, note = split_title(t)
        out.append((f"2.{i}", short, (f"*{note}*\n\n" if note else "") + body))
    return out
