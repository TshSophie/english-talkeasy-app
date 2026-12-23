#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""校验 output/music 下 120 集音频+歌词的完整性。"""
import glob
import os
import re
import subprocess

D = "output/music"
m4as = glob.glob(D + "/*.m4a")


def ep_no(path):
    m = re.match(r"^(\d+) - ", os.path.basename(path))
    return int(m.group(1)) if m else -1


m4as.sort(key=ep_no)
print("m4a 数:", len(m4as))
bad = []
total_lines = 0
total_dur = 0.0
nos = set()
for m in m4as:
    base = m[:-4]
    lrc = base + ".lrc"
    no = ep_no(m)
    nos.add(no)
    sz = os.path.getsize(m)
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nokey=1:noprint_wrappers=1", m],
        capture_output=True, text=True).stdout.strip()
    try:
        d = float(out)
    except ValueError:
        d = 0.0
    total_dur += d
    n = 0
    if os.path.exists(lrc):
        lines = open(lrc, encoding="utf-8", errors="replace").read().splitlines()
        n = sum(1 for x in lines if re.match(r"^\[\d{2}:\d{2}\.", x))
        total_lines += n
    ok = sz > 3_000_000 and n > 0 and d > 100
    if not ok:
        bad.append((no, sz, n, round(d)))

print("总歌词行数:", total_lines)
print("总时长(小时):", round(total_dur / 3600, 1))
print("异常集:", bad if bad else "无")
missing = [i for i in range(1, 121) if i not in nos]
print("缺失集号:", missing if missing else "无")
lrcs = glob.glob(D + "/*.lrc")
print("lrc 数:", len(lrcs))
