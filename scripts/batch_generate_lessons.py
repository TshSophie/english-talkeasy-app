#!/usr/bin/env python3
"""批量把 120 集 SRT 加工成静态学习站点所需的结构化课程数据。

产出（默认 output/app/data/）：
  - ep01.json ... ep120.json   逐句英文+中文、重点表达清单
  - ep01_data.js ... ep120_data.js  前端可直接 <script> 加载的同源数据
  - catalog.js                 全 120 集目录索引

依赖环境变量：LLM_API_KEY（必填）、LLM_API_BASE、LLM_MODEL
支持断点续跑、失败跳过、指定集数范围。
"""
import argparse
import concurrent.futures
import glob
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_lesson_json as g


def find_srt(music_dir: Path, no: int) -> Path | None:
    for p in sorted(music_dir.glob(f"{no:02d} - *.srt")):
        return p
    return None


def title_of(srt: Path) -> str:
    return srt.stem.split(" - ", 1)[-1] if " - " in srt.stem else srt.stem


def valid_lesson(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        s = d.get("sentences") or []
        return len(s) > 10 and all(x.get("zh") for x in s) and bool(d.get("expressions"))
    except Exception:
        return False


def process_one(no: int, music_dir: Path, out_dir: Path, count: int, force: bool) -> dict:
    json_path = out_dir / f"ep{no:02d}.json"
    js_path = out_dir / f"ep{no:02d}_data.js"
    if not force and valid_lesson(json_path) and js_path.exists():
        d = json.loads(json_path.read_text(encoding="utf-8"))
        return {"episode": no, "status": "skip", "sentences": len(d["sentences"]),
                "expressions": len(d["expressions"]), "title": d.get("title", "")}

    srt = find_srt(music_dir, no)
    if not srt:
        return {"episode": no, "status": "error", "msg": "SRT not found"}

    t0 = time.time()
    sentences = g.parse_srt(srt)
    g.translate_all(sentences)
    expressions = g.extract_expressions(sentences, count)
    data = {
        "episode": no,
        "title": title_of(srt),
        "audio": f"audio/ep{no:02d}.m4a",
        "sentences": sentences,
        "expressions": expressions,
    }
    json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    js_path.write_text("window.LESSON_DATA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";", encoding="utf-8")
    dur = sentences[-1]["end"] if sentences else 0
    return {"episode": no, "status": "done", "sentences": len(sentences),
            "expressions": len(expressions), "title": data["title"],
            "duration": round(dur), "sec": round(time.time() - t0, 1)}


def write_catalog(out_dir: Path, total: int = 120):
    items = []
    for no in range(1, total + 1):
        p = out_dir / f"ep{no:02d}.json"
        if not p.exists():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        s = d.get("sentences") or []
        items.append({
            "episode": no,
            "title": d.get("title", ""),
            "audio": d.get("audio", f"audio/ep{no:02d}.m4a"),
            "sentences": len(s),
            "expressions": len(d.get("expressions") or []),
            "duration": round(s[-1]["end"]) if s else 0,
        })
    (out_dir / "catalog.js").write_text(
        "window.LESSON_CATALOG = " + json.dumps(items, ensure_ascii=False, separators=(",", ":")) + ";",
        encoding="utf-8",
    )
    return items


def main():
    ap = argparse.ArgumentParser(description="批量生成英语学习站点结构化数据")
    ap.add_argument("--music-dir", default="output/music", help="SRT 所在目录")
    ap.add_argument("--out-dir", default="output/app/data", help="课程数据输出目录")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=120)
    ap.add_argument("--count", type=int, default=20, help="每集表达条数")
    ap.add_argument("--workers", type=int, default=1, help="集的并发数（每集内部已有并发翻译）")
    ap.add_argument("--force", action="store_true", help="强制重做已存在的集")
    args = ap.parse_args()

    music_dir, out_dir = Path(args.music_dir), Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not g.API_KEY:
        raise SystemExit("请先设置环境变量 LLM_API_KEY")

    nos = list(range(args.start, args.end + 1))
    results = []
    t0 = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(process_one, n, music_dir, out_dir, args.count, args.force): n for n in nos}
        for fut in concurrent.futures.as_completed(futs):
            n = futs[fut]
            try:
                r = fut.result()
            except Exception as e:
                r = {"episode": n, "status": "error", "msg": f"{type(e).__name__}: {str(e)[:120]}"}
            results.append(r)
            tag = "SKIP" if r["status"] == "skip" else ("DONE" if r["status"] == "done" else "ERR ")
            extra = (f"{r['sentences']}句/{r['expressions']}表达 {r.get('sec','')}s"
                     if r["status"] != "error" else r.get("msg", ""))
            print(f"[{tag}] ep{n:03d} {extra}", flush=True)

    results.sort(key=lambda x: x["episode"])
    errs = [r for r in results if r["status"] == "error"]
    items = write_catalog(out_dir)
    print(f"[SUMMARY] 用时 {time.time()-t0:.1f}s | 处理 {len(results)} | 失败 {len(errs)} | 目录 {len(items)}/120", flush=True)
    if errs:
        print("[FAILED] " + " ".join(str(r["episode"]) for r in errs), flush=True)


if __name__ == "__main__":
    main()
