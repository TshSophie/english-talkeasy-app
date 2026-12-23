#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""批量下载 B 站分P音频 + 转录生成同名 LRC 歌词。

用法:
    python batch_process.py <start> <end>
    python batch_process.py 1 5          # 处理第 1..5 集

产物目录: output/music/<集号> - <标题>.m4a  与  .lrc（同名，播放器自动加载歌词）
依赖: 系统 curl、ffmpeg/ffprobe；venv 内的 faster-whisper。
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VIEW_JSON = ROOT / "output" / "bili_view.json"
MUSIC_DIR = ROOT / "output" / "music"
BVID = "BV1u1pq62EMv"
UA = "Mozilla/5.0"
REFERER = f"https://www.bilibili.com/video/{BVID}"
COOKIE = ROOT / "output" / "bili_cookie.txt"   # 可选：若有 cookie 文件则带上（下载更稳）

TRANSCRIBE = ROOT / "scripts" / "transcribe_to_lrc.py"
PYASR = ROOT / ".venv-asr" / "Scripts" / "python.exe"


def safe_name(s: str) -> str:
    s = re.sub(r"[\\/:*?\"<>|\r\n\t]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # 去掉标题开头的序号（如 "2." "3."），文件名已有集号，避免重复且防止点号被当扩展名
    s = re.sub(r"^\d+\.\s*", "", s)
    return s[:80]


def curl_json(url: str) -> dict:
    cmd = ["curl", "-s", "--max-time", "30", "-A", UA, "-H", f"Referer: {REFERER}"]
    if COOKIE.exists():
        cmd += ["-b", str(COOKIE)]
    cmd += [url]
    out = subprocess.run(cmd, capture_output=True).stdout
    return json.loads(out.decode("utf-8", "replace"))


def get_audio_url(cid: str) -> str:
    url = (f"https://api.bilibili.com/x/player/playurl?bvid={BVID}&cid={cid}"
           f"&qn=64&fnval=16&fnver=0&fourk=1")
    d = curl_json(url)
    data = d.get("data") or {}
    dash = data.get("dash") or {}
    audios = dash.get("audio") or []
    if not audios:
        raise RuntimeError(f"no audio stream: code={d.get('code')} {d.get('message')}")
    best = sorted(audios, key=lambda x: x.get("bandwidth", 0), reverse=True)[0]
    return best.get("baseUrl") or best.get("base_url")


def download(url: str, dest: Path):
    cmd = ["curl", "-sL", "--max-time", "600", "-A", UA, "-H", f"Referer: {REFERER}"]
    if COOKIE.exists():
        cmd += ["-b", str(COOKIE)]
    cmd += [url, "-o", str(dest)]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0 or not dest.exists() or dest.stat().st_size < 100000:
        raise RuntimeError(f"download failed: {r.stderr.decode('utf-8','replace')[:200]}")


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nokey=1:noprint_wrappers=1", str(path)],
        capture_output=True, text=True).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


def main():
    if len(sys.argv) < 3:
        print("usage: batch_process.py <start> <end>")
        sys.exit(1)
    start, end = int(sys.argv[1]), int(sys.argv[2])
    pages = json.loads(VIEW_JSON.read_text(encoding="utf-8"))["data"]["pages"]
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)

    import os
    os.environ["HF_HUB_OFFLINE"] = "1"          # 模型已缓存，强制离线避免网络/代理波动
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

    failed = []
    for p in pages:
        no = p["page"]
        if not (start <= no <= end):
            continue
        title = safe_name(p["part"])
        # 直接用字符串拼接扩展名，避免标题中的点号被 Path 误判为后缀
        base = MUSIC_DIR / f"{no:02d} - {title}"
        m4a = Path(str(base) + ".m4a")
        lrc = Path(str(base) + ".lrc")
        print(f"\n[{no}] {title}", flush=True)

        try:
            if m4a.exists() and m4a.stat().st_size > 100000:
                print(f"  skip download (exists)", flush=True)
            else:
                url = get_audio_url(str(p["cid"]))
                download(url, m4a)
                print(f"  downloaded {m4a.stat().st_size//1024} KB, {duration(m4a):.0f}s", flush=True)

            if lrc.exists():
                print(f"  skip transcribe (exists)", flush=True)
                continue
            r = subprocess.run(
                [str(PYASR), str(TRANSCRIBE), str(m4a), str(base),
                 "--model", "small", "--lang", "en", "--device", "auto"],
                capture_output=True, text=True)
            tail = (r.stdout + r.stderr).strip().splitlines()
            print("  " + (" | ".join(tail[-3:]) if tail else "no output"), flush=True)
            if not lrc.exists():
                print(f"  [ERROR] transcribe failed for {no}", flush=True)
                failed.append(no)
        except Exception as e:
            print(f"  [ERROR] episode {no}: {e}", flush=True)
            failed.append(no)

    print(f"\n[ALL DONE] failed={failed}", flush=True)


if __name__ == "__main__":
    main()
