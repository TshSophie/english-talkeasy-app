#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把音频转录成 SRT + LRC 歌词（音乐播放器通用同名 .lrc 格式）。

用法:
    python transcribe_to_lrc.py <audio.m4a> <out_prefix> [--model small] [--lang en]

依赖: faster-whisper（独立 venv .venv-asr）
"""
import argparse
import sys
from pathlib import Path


def fmt_lrc_time(sec: float) -> str:
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{s:05.2f}"


def fmt_srt_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec - h * 3600 - m * 60
    ms = int(round((s - int(s)) * 1000))
    return f"{h:02d}:{m:02d}:{int(s):02d},{ms:03d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("out_prefix")
    ap.add_argument("--model", default="small")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--device", default="auto", help="auto/cuda/cpu，默认自动检测")
    args = ap.parse_args()

    # 兼容垫片：av 19.x 的 av.open() 移除了 metadata_errors 参数，
    # 但 faster-whisper 内部仍会传它。这里去掉该参数，避免 TypeError。
    import av
    _orig_av_open = av.open

    def _patched_av_open(*a, **kw):
        kw.pop("metadata_errors", None)
        return _orig_av_open(*a, **kw)

    av.open = _patched_av_open

    from faster_whisper import WhisperModel

    device = args.device
    if device == "auto":
        try:
            import ctranslate2
            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
    compute_type = "float16" if device == "cuda" else "int8"
    print(f"[INFO] loading model={args.model} device={device} compute_type={compute_type}", flush=True)
    model = WhisperModel(args.model, device=device, compute_type=compute_type)

    print(f"[INFO] transcribing {args.audio}", flush=True)
    segments, info = model.transcribe(
        args.audio,
        language=args.lang,
        beam_size=5,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=500),
        condition_on_previous_text=False,
    )
    print(f"[INFO] lang={info.language} prob={info.language_probability:.2f} "
          f"duration={info.duration:.1f}s", flush=True)

    segs = []
    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        segs.append((seg.start, seg.end, text))

    # LRC（句级，播放器读取同名 .lrc）
    lrc_lines = ["[ar:Talk Nora]", "[ti:Slow English Conversation]",
                 "[by:transcribed]", ""]
    for start, _end, text in segs:
        lrc_lines.append(f"[{fmt_lrc_time(start)}]{text}")
    lrc_path = Path(args.out_prefix + ".lrc")
    lrc_path.write_text("\n".join(lrc_lines) + "\n", encoding="utf-8")

    # SRT（便于校对/后续做双语）
    srt_lines = []
    for i, (start, end, text) in enumerate(segs, 1):
        srt_lines += [str(i), f"{fmt_srt_time(start)} --> {fmt_srt_time(end)}", text, ""]
    srt_path = Path(args.out_prefix + ".srt")
    srt_path.write_text("\n".join(srt_lines) + "\n", encoding="utf-8")

    # 纯文本
    txt_path = Path(args.out_prefix + ".txt")
    txt_path.write_text("\n".join(t for _, _, t in segs) + "\n", encoding="utf-8")

    print(f"[DONE] {len(segs)} lines -> {lrc_path}, {srt_path}, {txt_path}", flush=True)


if __name__ == "__main__":
    main()
