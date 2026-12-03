#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""七步法分析前置自动化：把可脚本化的抽帧/接触印片/场景切点/转写/字幕带/切片一次跑完。

定位：**自动初筛**，不替代模型复核。切点合并、三层对齐、模块打标、spec 编写仍由模型完成。

用法:
    python3 prep_video.py <视频.mp4> --out <项目目录> [--fps 2] [--whisper-model medium]
        [--no-whisper] [--sub-y 940 --sub-h 150] [--shots shots.json]

产出（均在 --out 下）:
    probe.json            时长/分辨率/fps
    frames/f_*.jpg        按 fps 抽的帧
    contact_*.jpg         烧时间码的接触印片（一次 Read 看全片，替代逐帧 Read）
    cuts.txt              ffmpeg scene detect 候选切点（需人工合并误切/补漏切）
    audio.wav / whisper.txt   可选 faster-whisper 转写（ASR 仅补口播，字幕以烧录为准）
    subs/s_*.jpg + subsheet_*.jpg  可选字幕带裁剪与堆叠（--sub-y/--sub-h）
    镜头NN.jpg            仅当给 --shots shots.json 时按代表时间点切片（保持源比例）

shots.json 两种写法:
    [0.5, 1.5, 2.5]                       # 每个时间点一张，自动编号
    [{"t":0.5,"name":"镜头01"}, ...]      # 指定文件名（不含扩展名）

依赖: ffmpeg/ffprobe 在 PATH；faster-whisper CLI 可选（缺失则跳过转写并提示）。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

def _find_bin(name):
    """优先 PATH；再探测常见用户级/系统级安装位置，避免写死用户名。"""
    found = shutil.which(name)
    if found:
        return found
    for cand in (
        os.path.expanduser(f"~/.local/bin/{name}"),
        f"/opt/homebrew/bin/{name}",
        f"/usr/local/bin/{name}",
        f"/usr/bin/{name}",
    ):
        if os.path.exists(cand):
            return cand
    return name


FFMPEG = _find_bin("ffmpeg")
FFPROBE = _find_bin("ffprobe")
FW = _find_bin("faster-whisper")


def run(cmd, check=True):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if check and p.returncode != 0:
        print("CMD FAIL:", " ".join(cmd)); print(p.stderr[-1200:]); sys.exit(1)
    return p


def probe(video):
    p = run([FFPROBE, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,r_frame_rate,duration",
             "-of", "json", video])
    st = json.loads(p.stdout)["streams"][0]
    num, den = st["r_frame_rate"].split("/")
    fps = round(int(num) / int(den), 2)
    info = {"width": st["width"], "height": st["height"], "fps": fps,
            "duration": float(st.get("duration", 0))}
    return info


def extract_frames(video, out, fps):
    fdir = os.path.join(out, "frames")
    os.makedirs(fdir, exist_ok=True)
    run([FFMPEG, "-y", "-v", "error", "-i", video, "-vf", f"fps={fps}",
         os.path.join(fdir, "f_%04d.jpg")])
    return sorted(os.path.join(fdir, f) for f in os.listdir(fdir) if f.endswith(".jpg"))


def contact_sheets(frames, out, fps, cols=4, rows=5, thumb_w=180):
    """PIL 拼图并在每格左上角烧时间码（秒）。"""
    from PIL import Image, ImageDraw
    sheets = []
    per = cols * rows
    for si in range(0, len(frames), per):
        batch = frames[si:si + per]
        im0 = Image.open(batch[0]); ratio = im0.height / im0.width
        tw, th = thumb_w, int(thumb_w * ratio)
        pad = 22
        canvas = Image.new("RGB", (cols * tw, rows * (th + pad)), "white")
        d = ImageDraw.Draw(canvas)
        for j, fp in enumerate(batch):
            im = Image.open(fp).resize((tw, th))
            x = (j % cols) * tw; y = (j // cols) * (th + pad)
            canvas.paste(im, (x, y + pad))
            idx = int(re.search(r"f_(\d+)\.jpg", os.path.basename(fp)).group(1))
            t = (idx - 1) / fps
            d.text((x + 4, y + 4), f"{t:5.2f}s", fill=(255, 0, 0))
        path = os.path.join(out, f"contact_{si // per + 1:02d}.jpg")
        canvas.save(path, quality=88)
        sheets.append(path)
    return sheets


def scene_cuts(video, out, threshold=0.2):
    log = os.path.join(out, "scene.log")
    p = subprocess.run([FFMPEG, "-i", video, "-vf",
                        f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True)
    open(log, "w", encoding="utf-8").write(p.stderr)
    cuts = [float(m.group(1)) for m in re.finditer(r"pts_time:([\d.]+)", p.stderr)]
    with open(os.path.join(out, "cuts.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(f"{c:.3f}" for c in cuts))
    return cuts


def transcribe(video, out, model):
    if not os.path.exists(FW):
        print("未找到 faster-whisper CLI，跳过转写（可手动跑或用妙记）。")
        return None
    wav = os.path.join(out, "audio.wav")
    run([FFMPEG, "-y", "-v", "error", "-i", video, "-vn", "-ac", "1", "-ar", "16000", wav])
    txt = os.path.join(out, "whisper.txt")
    run([FW, wav, "-o", txt, "-f", "txt", "--model", model])
    return txt


def subtitle_bands(video, out, y, h, fps=2):
    sdir = os.path.join(out, "subs")
    os.makedirs(sdir, exist_ok=True)
    run([FFMPEG, "-y", "-v", "error", "-i", video, "-vf",
         f"fps={fps},crop=iw:{h}:0:{y}", os.path.join(sdir, "s_%04d.jpg")])
    files = sorted(os.path.join(sdir, f) for f in os.listdir(sdir) if f.endswith(".jpg"))
    from PIL import Image, ImageDraw
    sheets = []
    per = 12
    for si in range(0, len(files), per):
        batch = files[si:si + per]
        im0 = Image.open(batch[0]); w, hh = im0.size
        scale = 720 / w
        tw, th = 720, int(hh * scale)
        pad = 18
        canvas = Image.new("RGB", (tw, len(batch) * (th + pad)), "white")
        d = ImageDraw.Draw(canvas)
        for j, fp in enumerate(batch):
            im = Image.open(fp).resize((tw, th))
            y0 = j * (th + pad)
            canvas.paste(im, (0, y0 + pad))
            idx = int(re.search(r"s_(\d+)\.jpg", os.path.basename(fp)).group(1))
            d.text((4, y0 + 3), f"{(idx - 1) / fps:5.2f}s", fill=(255, 0, 0))
        path = os.path.join(out, f"subsheet_{si // per + 1:02d}.jpg")
        canvas.save(path, quality=90)
        sheets.append(path)
    return sheets


def slice_shots(video, out, shots):
    os.makedirs(out, exist_ok=True)
    made = []
    for i, sh in enumerate(shots, start=1):
        if isinstance(sh, (int, float)):
            t, name = float(sh), f"镜头{i:02d}"
        else:
            t, name = float(sh["t"]), sh.get("name", f"镜头{i:02d}")
        dst = os.path.join(out, f"{name}.jpg")
        run([FFMPEG, "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", video,
             "-frames:v", "1", "-vf", "scale=360:-2", dst])
        made.append(dst)
    return made


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fps", type=float, default=2)
    ap.add_argument("--whisper-model", default="medium")
    ap.add_argument("--no-whisper", action="store_true")
    ap.add_argument("--sub-y", type=int, default=None)
    ap.add_argument("--sub-h", type=int, default=150)
    ap.add_argument("--shots", default=None, help="shots.json：时间点列表或 [{t,name}]")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    info = probe(args.video)
    json.dump(info, open(os.path.join(args.out, "probe.json"), "w"), ensure_ascii=False, indent=2)
    print("probe:", info)

    frames = extract_frames(args.video, args.out, args.fps)
    sheets = contact_sheets(frames, args.out, args.fps)
    print(f"接触印片 {len(sheets)} 张：{[os.path.basename(s) for s in sheets]}")

    cuts = scene_cuts(args.video, args.out)
    print(f"scene 候选切点 {len(cuts)} 个 -> cuts.txt（需人工复核合并）")

    if not args.no_whisper:
        txt = transcribe(args.video, args.out, args.whisper_model)
        if txt:
            print("转写:", txt)

    if args.sub_y is not None:
        ss = subtitle_bands(args.video, args.out, args.sub_y, args.sub_h)
        print(f"字幕堆叠 {len(ss)} 张")

    if args.shots:
        shots = json.load(open(args.shots, encoding="utf-8"))
        made = slice_shots(args.video, args.out, shots)
        print(f"切片 {len(made)} 张")

    print("完成。下一步：模型读 contact_*.jpg / subsheet_*.jpg / whisper.txt 复核切点、三层对齐、打标，写 spec.json。")


if __name__ == "__main__":
    main()
