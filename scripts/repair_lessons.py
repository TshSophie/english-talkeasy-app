#!/usr/bin/env python3
"""补齐课程 JSON 中模型偶发漏译的逐句中文，并同步 _data.js 与 catalog.js。"""
import argparse
import concurrent.futures
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_lesson_json as g
from batch_generate_lessons import write_catalog


def write_pair(path: Path, d: dict):
    path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    js = path.with_name(path.stem + "_data.js")
    js.write_text("window.LESSON_DATA = " + json.dumps(d, ensure_ascii=False, separators=(",", ":")) + ";", encoding="utf-8")


def repair_one(path: Path, force: bool = False) -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    old_title = d.get("title") or ""
    d["title"] = re.sub(r"^\d{1,3}\s*-\s*", "", old_title).strip()
    title_changed = d["title"] != old_title
    sentences = d.get("sentences") or []
    missing = [i for i, s in enumerate(sentences) if not s.get("zh")]
    if not missing:
        if title_changed:
            write_pair(path, d)
        return {"file": path.name, "fixed": 0, "title": title_changed}
    if not force and not g.API_KEY:
        return {"file": path.name, "fixed": 0, "error": "LLM_API_KEY 未设置"}

    todo = [(i, sentences[i]) for i in missing]
    chunk_size = 25
    chunks = [(k, todo[k:k + chunk_size]) for k in range(0, len(todo), chunk_size)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(chunks))) as ex:
        futs = [ex.submit(g.translate_chunk, [x[1] for x in ch], 0) for _, ch in chunks]
        for (_, ch), fut in zip(chunks, futs):
            got = fut.result()
            for k, zh in got.items():
                if 0 <= k < len(ch):
                    sentences[ch[k][0]]["zh"] = zh
    still = [i for i, s in enumerate(sentences) if not s.get("zh")]
    d["sentences"] = sentences
    write_pair(path, d)
    return {"file": path.name, "fixed": len(missing) - len(still), "still": len(still), "title": title_changed}


def main():
    ap = argparse.ArgumentParser(description="补齐逐句中文漏译")
    ap.add_argument("--data-dir", default="output/app/data")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=120)
    args = ap.parse_args()
    data_dir = Path(args.data_dir)
    total_fixed = 0
    issues = []
    for no in range(args.start, args.end + 1):
        p = data_dir / f"ep{no:02d}.json"
        if not p.exists():
            issues.append((no, "missing file"))
            continue
        r = repair_one(p)
        if r.get("fixed"):
            print(f"[FIX] ep{no:03d} +{r['fixed']} 句", flush=True)
            total_fixed += r["fixed"]
        if r.get("still") or r.get("error"):
            issues.append((no, r.get("error") or f"still {r['still']} blank"))
    items = write_catalog(data_dir)
    print(f"[SUMMARY] 补齐 {total_fixed} 句 | 目录 {len(items)}/120 | 遗留问题 {issues}", flush=True)


if __name__ == "__main__":
    main()
