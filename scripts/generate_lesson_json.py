#!/usr/bin/env python3
"""把单集 SRT 字幕加工成英语学习应用所需的结构化 JSON。

产出内容：
1. sentences: 与音频时间轴严格对齐的逐句英文 + 中文翻译
2. expressions: 大模型筛选的重点口语表达（中文提示 -> 英文原句 + 用法说明）

依赖环境变量：LLM_API_KEY（必填）、LLM_API_BASE、LLM_MODEL
"""
import argparse
import concurrent.futures
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

API_BASE = os.environ.get("LLM_API_BASE", "http://10.31.3.21:3000/v1").rstrip("/")
API_KEY = os.environ.get("LLM_API_KEY", "")
MODEL = os.environ.get("LLM_MODEL", "Qwen3.6-35B-A3B")
TIMEOUT = 180


def chat(messages: list, max_tokens: int = 6000, temperature: float = 0.2) -> str:
    if not API_KEY:
        raise RuntimeError("请设置环境变量 LLM_API_KEY")
    resp = requests.post(
        f"{API_BASE}/chat/completions",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json={
            "model": MODEL,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        },
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"]


def parse_srt(path: Path) -> list:
    raw = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    blocks = re.split(r"\n\s*\n", raw.strip())
    out = []
    for b in blocks:
        lines = [x.strip() for x in b.split("\n") if x.strip()]
        if len(lines) < 3:
            continue
        m = re.match(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)", lines[1])
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        text = " ".join(lines[2:]).strip()
        if text:
            out.append({"start": round(start, 2), "end": round(end, 2), "en": text})
    return out


def strip_code_fence(s: str) -> str:
    s = s.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    return s.strip()


def extract_json(s: str):
    s = strip_code_fence(s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    # 模型偶尔在字符串值内输出裸换行/制表符；JSON 允许 token 间空白，统一替换为空格即可修复
    s = re.sub(r"[\r\n\t]+", " ", s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    # 容错：逐个提取数组中的 JSON 对象，避免单条格式瑕疵或尾部截断导致整块失败
    out = []
    depth = 0
    start = None
    for i, ch in enumerate(s):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    out.append(json.loads(s[start : i + 1]))
                except json.JSONDecodeError:
                    pass
                start = None
    if out:
        return out
    a, b = s.find("["), s.rfind("]")
    if a >= 0 and b > a:
        return json.loads(s[a : b + 1])
    raise json.JSONDecodeError("无法解析模型输出", s, 0)


def translate_chunk(chunk: list, offset: int) -> dict:
    numbered = "\n".join(f"{offset + i}|{item['en']}" for i, item in enumerate(chunk))
    prompt = (
        "你是英语口语教材的中文译者。下面是同一集慢速英语对话的逐句英文台词。\n"
        "请逐句翻译成自然、简洁的简体中文，用于学生对照理解。要求：\n"
        "- 严格保持编号与句数一一对应，不要合并或拆分句子\n"
        "- 口语化、忠实原意，不要添加原文没有的解释\n"
        "- 只输出 JSON 数组，格式为 [{\"i\": 编号, \"zh\": \"中文\"}, ...]，不要输出其他文字\n\n"
        + numbered
    )
    content = chat(
        [{"role": "user", "content": prompt}],
        max_tokens=min(6000, len(chunk) * 200 + 800),
    )
    arr = extract_json(content)
    result = {}
    for row in arr:
        try:
            result[int(row["i"])] = str(row["zh"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
    return result


def translate_all(sentences: list, chunk_size: int = 25, workers: int = 4) -> None:
    chunks = [
        (i, sentences[i : i + chunk_size])
        for i in range(0, len(sentences), chunk_size)
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(translate_chunk, ch, off) for off, ch in chunks]
        for fut in concurrent.futures.as_completed(futs):
            got = fut.result()
            for i, zh in got.items():
                if 0 <= i < len(sentences):
                    sentences[i]["zh"] = zh
    missing = [i for i, s in enumerate(sentences) if not s.get("zh")]
    if missing:
        print(f"[WARN] 缺失翻译句号: {missing[:20]}", flush=True)


def extract_expressions(sentences: list, count: int = 20) -> list:
    parts = 2 if len(sentences) > 160 else 1
    per = count // parts + 4
    step = (len(sentences) + parts - 1) // parts
    chunks = [(i, sentences[i : i + step]) for i in range(0, len(sentences), step)]
    out = []
    seen = set()
    for off, seg in chunks:
        numbered = "\n".join(f"{off + i}|{s['en']}" for i, s in enumerate(seg))
        prompt = (
            "你是面向中国学生的英语口语教材编辑。下面是慢速英语对话的逐句台词（含编号）。\n"
            f"请挑选 {per} 条最值得学生背诵并主动复述的地道口语句型。\n\n"
            "【中文提示怎么写】必须是学生看到后能直接开口说英文的中文句子，口语化、完整，像中文对话里的一句话。\n"
            '正确示例：{"i": 10, "zh": "你周末过得怎么样？", "en": "How was your weekend?", "usage": "询问周末感受"}\n'
            '错误示例：{"zh": "询问周末感受"}（这是用法标签，不是中文提示，绝对不要这样写）\n\n'
            "【英文原句要求】必须逐字摘自原文、是完整独立的一句话，以句号/问号/感叹号结尾，"
            "不以 and/but/so/or 开头，不挑 Yes/No/Thank you 等无信息量应答，"
            "不挑订阅点赞和告别套话，也不挑老师讲解词句的元语言（如「简单的问题是……」「我们来想想……」）。"
            "优先挑：问句、描述经历与感受的句型、固定搭配、地道口语。\n\n"
            '只输出 JSON 数组：[{"i": 句号, "zh": "中文提示", "en": "英文原句", "usage": "用法"}]，按原文顺序，不要输出其他文字。\n\n'
            + numbered
        )
        content = chat([{"role": "user", "content": prompt}], max_tokens=5000)
        for row in extract_json(content):
            try:
                i = int(row["i"])
                en = str(row["en"]).strip()
                zh = str(row["zh"]).strip()
                if i < 0 or i >= len(sentences) or en != sentences[i]["en"] or not zh:
                    continue
                if not en.endswith((".", "?", "!")) or len(en) < 15:
                    continue
                if en.lower().startswith(("and ", "but ", "so ", "or ")):
                    continue
                if en in seen:
                    continue
                seen.add(en)
                out.append({"sentence": i, "en": en, "zh": zh, "usage": str(row.get("usage", "")).strip()})
            except (KeyError, TypeError, ValueError):
                continue
    out.sort(key=lambda x: x["sentence"])
    out = out[:count]
    for idx, item in enumerate(out, 1):
        item["id"] = idx
    return out


def main():
    ap = argparse.ArgumentParser(description="从单集 SRT 生成英语学习结构化 JSON")
    ap.add_argument("srt", help="SRT 字幕文件路径")
    ap.add_argument("output", help="输出 JSON 文件路径")
    ap.add_argument("--episode", type=int, default=None, help="集号")
    ap.add_argument("--title", default="", help="英文主题名")
    ap.add_argument("--audio", default="", help="音频文件名")
    ap.add_argument("--count", type=int, default=20, help="表达清单条数")
    ap.add_argument("--skip-translate", action="store_true", help="跳过逐句中文翻译")
    ap.add_argument("--skip-expressions", action="store_true", help="跳过表达清单生成")
    ap.add_argument("--from-json", help="复用已有 JSON 的逐句翻译，仅重生成表达清单")
    args = ap.parse_args()

    if args.from_json:
        prev = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        sentences = prev["sentences"]
        title = args.title or prev.get("title", "")
        audio = args.audio or prev.get("audio", "")
        args.episode = args.episode or prev.get("episode", 1)
        print(f"[INFO] 复用已有翻译: {len(sentences)} 句", flush=True)
    else:
        srt = Path(args.srt)
        title = args.title or srt.stem.split(" - ", 1)[-1]
        audio = args.audio or f"{srt.stem}.m4a"
        sentences = parse_srt(srt)
        print(f"[INFO] 解析 SRT: {len(sentences)} 句", flush=True)

    t0 = time.time()
    if not args.skip_translate and not args.from_json:
        translate_all(sentences)
        print(f"[INFO] 逐句翻译完成，用时 {time.time() - t0:.1f}s", flush=True)

    expressions = []
    if not args.skip_expressions:
        t1 = time.time()
        expressions = extract_expressions(sentences, args.count)
        print(f"[INFO] 生成表达 {len(expressions)} 条，用时 {time.time() - t1:.1f}s", flush=True)

    data = {
        "episode": args.episode or 1,
        "title": title,
        "audio": audio,
        "sentences": sentences,
        "expressions": expressions,
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[DONE] {out} ({out.stat().st_size // 1024} KB)", flush=True)


if __name__ == "__main__":
    main()
