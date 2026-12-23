#!/usr/bin/env python3
"""校验静态英语学习站点的完整性与一致性。"""
import argparse
import json
import os
import re
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description="校验静态学习站点数据")
    ap.add_argument("--app-dir", default="output/app")
    ap.add_argument("--total", type=int, default=120)
    args = ap.parse_args()
    root = Path(args.app_dir)

    must = ["index.html", "manifest.json", "icon.svg", "sw.js", "data/catalog.js"]
    missing = [p for p in must if not (root / p).exists()]
    cat = (root / "data/catalog.js").read_text(encoding="utf-8") if not missing else ""
    m = re.search(r"window\.LESSON_CATALOG\s*=\s*(\[.*\])\s*;", cat, re.S)
    catalog = json.loads(m.group(1)) if m else []
    print(f"[CATALOG] {len(catalog)}/{args.total} 集 | 外壳缺失: {missing or '无'}")

    bad = []
    tot_sent = tot_expr = 0
    tot_dur = blank = 0
    for no in range(1, args.total + 1):
        jp = root / f"data/ep{no:02d}.json"
        jsp = root / f"data/ep{no:02d}_data.js"
        ap = root / f"audio/ep{no:02d}.m4a"
        if not (jp.exists() and jsp.exists() and ap.exists()):
            bad.append((no, "文件缺失"))
            continue
        if ap.stat().st_size < 3_000_000:
            bad.append((no, f"音频异常 {ap.stat().st_size}B"))
        try:
            d = json.loads(jp.read_text(encoding="utf-8"))
            js = jsp.read_text(encoding="utf-8")
            if not js.startswith("window.LESSON_DATA = "):
                bad.append((no, "数据JS格式不符"))
            s = d.get("sentences") or []
            e = d.get("expressions") or []
            b = sum(1 for x in s if not x.get("zh"))
            blank += b
            if b:
                bad.append((no, f"漏译 {b} 句"))
            if len(s) < 10 or len(e) < 5:
                bad.append((no, f"句数/表达不足 {len(s)}/{len(e)}"))
            prev = -1
            for x in s:
                if x["start"] < prev or x["end"] <= x["start"]:
                    bad.append((no, "时间戳异常"))
                    break
                prev = x["start"]
            tot_sent += len(s)
            tot_expr += len(e)
            tot_dur += s[-1]["end"] if s else 0
        except Exception as ex:
            bad.append((no, f"解析失败 {type(ex).__name__}: {str(ex)[:60]}"))
    print(f"[DATA] 总句数 {tot_sent} | 总表达 {tot_expr} | 总时长 {tot_dur/3600:.1f} 小时 | 漏译 {blank}")
    print(f"[RESULT] {'全部通过' if not bad and len(catalog) == args.total else '存在问题'}")
    if bad:
        for x in bad[:30]:
            print("  ep%03d: %s" % x)


if __name__ == "__main__":
    main()
