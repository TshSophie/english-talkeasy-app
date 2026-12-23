#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""规范化 output/music 文件名：按集号去重，统一 ASCII 安全文件名。

- 弯引号/乱码引号统一替换为普通字符
- 同一集号有多套文件时，保留歌词行数最多的一套，删除其余
"""
import glob
import os
import re
from collections import defaultdict

D = "output/music"


def ep_no(name):
    m = re.match(r"^(\d+) - ", name)
    return int(m.group(1)) if m else -1


def safe(name):
    # 替换各种引号/乱码为 nothing，压缩空格
    name = name.replace("“", "").replace("”", "").replace("‘", "").replace("’", "")
    name = name.replace("鈥淕", "").replace("鈥渉", "").replace("鈥淐", "")
    name = re.sub(r"鈥.", "", name)  # 去掉所有 鈥X 乱码对
    name = re.sub(r"[\"']", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def lrc_lines(path):
    if not os.path.exists(path):
        return 0
    txt = open(path, encoding="utf-8", errors="replace").read()
    return sum(1 for x in txt.splitlines() if re.match(r"^\[\d{2}:\d{2}\.", x))


files = glob.glob(D + "/*")
groups = defaultdict(list)
for f in files:
    groups[ep_no(os.path.basename(f))].append(f)

for no in sorted(groups):
    if no < 1:
        continue
    paths = groups[no]
    # 找出该集所有 lrc，选行数最多的作为基准标题
    lrcs = [p for p in paths if p.endswith(".lrc")]
    if not lrcs:
        # 没有歌词，仅按 m4a 命名
        base_src = next((p for p in paths if p.endswith(".m4a")), paths[0])
        title = safe(os.path.basename(base_src)[:-4])
    else:
        best = max(lrcs, key=lrc_lines)
        title = safe(os.path.basename(best)[:-4])

    new_base = os.path.join(D, f"{no:02d} - {title}")
    # 对该集每种扩展名，选内容最好的一个作为保留者
    for ext in [".m4a", ".lrc", ".srt", ".txt"]:
        same = [p for p in paths if p.endswith(ext)]
        if not same:
            continue
        if ext == ".m4a":
            keeper = max(same, key=os.path.getsize)
        elif ext == ".lrc":
            keeper = max(same, key=lrc_lines)
        else:
            keeper = max(same, key=os.path.getsize)
        target = new_base + ext
        # 删除同集其它副本
        for p in same:
            if os.path.abspath(p) != os.path.abspath(keeper):
                os.remove(p)
        # 重命名 keeper 到规范名（若不同）
        if os.path.abspath(keeper) != os.path.abspath(target):
            if os.path.exists(target):
                os.remove(target)
            os.rename(keeper, target)

print("normalize done")
