#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""七步法分析前置自动化：把可脚本化的抽帧/接触印片/场景切点/转写/字幕带/切片/spec骨架一次跑完。

定位：**自动初筛**，不替代模型复核。切点合并、三层对齐、模块打标、spec 编写仍由模型完成。

用法:
    python3 prep_video.py <视频.mp4> --out <项目目录> [--fps 2] [--whisper-model medium]
        [--no-whisper] [--sub-y 940|auto] [--sub-h 150] [--sub-auto]
        [--shots shots.json] [--gen-spec] [--skeleton-only] [--title 片名]

产出（均在 --out 下）:
    probe.json            时长/分辨率/fps
    frames/f_*.jpg        按 fps 抽的帧
    contact_*.jpg         烧时间码的接触印片（一次 Read 看全片，替代逐帧 Read）
    cuts.txt              ffmpeg scene detect 候选切点（需人工合并误切/补漏切）
    audio.wav / whisper.srt / whisper.txt
                          可选 faster-whisper 转写；**一次转写直接出 SRT（带时间戳）**，
                          再解析出纯文本 whisper.txt，避免先 txt 后补跑 SRT 重复占 CPU。
    subs/s_*.jpg + subsheet_*.jpg  可选字幕带裁剪与堆叠（--sub-y 手动 / auto 自动定位）
    镜头NN.jpg            仅当给 --shots shots.json 时按代表时间点切片（保持源比例）
    spec.skeleton.json    仅当 --gen-spec：按 shots 区间 + whisper.srt 归并生成的 spec 骨架，
                          module/action/subtitle 留空待模型补，确认后另存为 spec.json。

shots.json 两种写法:
    [0.5, 1.5, 2.5]                       # 每个时间点一张，自动编号
    [{"t":0.5,"name":"镜头01"}, ...]      # 指定文件名（不含扩展名）

字幕定位:
    --sub-y auto（或 --sub-auto）会在已抽帧上按亮黄强调字幕像素自动检测 y/h；
    带货片字幕关键词多为黄色、可命中。若全白字幕/检测不到，会明确提示改用手动 --sub-y。

依赖: ffmpeg/ffprobe 在 PATH；faster-whisper CLI 可选（缺失则跳过转写并提示）。
"""
import argparse
import glob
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


def parse_srt(path):
    """解析 SRT 为 [(start_sec, end_sec, text), ...]；文件不存在返回 []。"""
    if not path or not os.path.exists(path):
        return []
    cues = []
    txt = open(path, encoding="utf-8").read()
    for block in re.split(r"\n\s*\n", txt.strip()):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if len(lines) < 2:
            continue
        ti = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if ti is None:
            continue
        m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)", lines[ti])
        if not m:
            continue
        g = list(map(int, m.groups()))
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        text = "".join(lines[ti + 1:]).strip()
        if text:
            cues.append((start, end, text))
    return cues


def srt_to_txt(srt_path, txt_path):
    """把 SRT 纯文本化（去序号/时间轴），供下游读 whisper.txt。"""
    cues = parse_srt(srt_path)
    with open(txt_path, "w", encoding="utf-8") as f:
        for _, _, t in cues:
            f.write(t + "\n")
    return txt_path


def transcribe(video, out, model):
    """一次 faster-whisper 转写直接出 SRT（带时间戳），再解析出 whisper.txt。

    避免先跑 txt、事后又补跑 SRT 导致模型 CPU 转写重复一遍。
    返回 whisper.txt 路径；失败/缺 CLI 返回 None。
    """
    if not os.path.exists(FW):
        print("未找到 faster-whisper CLI，跳过转写（可手动跑或用妙记）。")
        return None
    wav = os.path.join(out, "audio.wav")
    run([FFMPEG, "-y", "-v", "error", "-i", video, "-vn", "-ac", "1", "-ar", "16000", wav])
    srt = os.path.join(out, "whisper.srt")
    p = subprocess.run([FW, wav, "-o", srt, "-f", "srt", "--model", model],
                       capture_output=True, text=True)
    if p.returncode != 0 or not os.path.exists(srt):
        # 兜底：部分 CLI 版本 -o 行为不同，或 srt 格式不可用 → 回退 txt
        cand = glob.glob(os.path.join(out, "whisper*.srt"))
        if cand:
            srt = cand[0]
        else:
            print("SRT 转写失败，回退 txt：", (p.stderr or "")[-600:])
            txt = os.path.join(out, "whisper.txt")
            run([FW, wav, "-o", txt, "-f", "txt", "--model", model])
            return txt
    txt = os.path.join(out, "whisper.txt")
    srt_to_txt(srt, txt)
    return txt


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return 0.0
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def detect_subtitle_y(frames, width, height, sample=12):
    """从已抽帧均匀抽样，按亮黄强调字幕像素自动定位字幕带 (y,h)；检测不到返回 None。

    带货片字幕关键词常为亮黄（R高G高B低），在缩到宽 180 的小图上扫描行直方图，
    取最长连续黄像素段，跨帧取中位数并留上下边距。全白字幕/复杂背景可能漏检。
    """
    if not frames:
        return None
    from PIL import Image
    step = max(1, len(frames) // sample)
    picks = frames[::step][:sample]
    tops, hs = [], []
    for fp in picks:
        try:
            im = Image.open(fp).convert("RGB")
        except Exception:
            continue
        w, h = im.size
        sw = 180
        sh = max(1, int(sw * h / w))
        small = im.resize((sw, sh))
        px = small.load()
        rowcnt = [0] * sh
        for y in range(sh):
            c = 0
            for x in range(sw):
                r, g, b = px[x, y]
                if r > 190 and g > 150 and b < 110 and (r - b) > 110:
                    c += 1
            rowcnt[y] = c
        thr = max(6, int(sw * 0.06))
        ys = [y for y, c in enumerate(rowcnt) if c >= thr]
        if not ys:
            continue
        # 最长连续段（允许 ≤2px 断缝）
        best, cur = [], [ys[0]]
        for y in ys[1:]:
            if y - cur[-1] <= 2:
                cur.append(y)
            else:
                if len(cur) > len(best):
                    best = cur
                cur = [y]
        if len(cur) > len(best):
            best = cur
        if not best:
            continue
        tops.append(best[0] / sh * height)
        hs.append((best[-1] - best[0] + 1) / sh * height)
    if not tops:
        return None
    y = int(_median(tops)) - 20
    h = int(_median(hs)) + 44
    y = max(0, y)
    h = max(60, min(h, height - y))
    return {"y": y, "h": h, "method": "yellow-pixel"}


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


def _load_shots(shots_path):
    data = json.load(open(shots_path, encoding="utf-8"))
    out = []
    for i, sh in enumerate(data, start=1):
        if isinstance(sh, (int, float)):
            out.append({"t": float(sh), "name": f"镜头{i:02d}"})
        else:
            out.append({"t": float(sh["t"]), "name": sh.get("name", f"镜头{i:02d}")})
    return out


def gen_spec_skeleton(out, shots_path, srt_path=None, info=None, title=None):
    """按 shots 代表时间点中点切镜区间，把 SRT 口播按时间归并到各镜，生成 spec 骨架。

    module/action/subtitle 留空由模型逐镜补；voice 已自动归并（仅骨架，仍需模型校对）。
    输出 spec.skeleton.json，不覆盖模型最终的 spec.json。
    """
    shots = _load_shots(shots_path)
    n = len(shots)
    dur = float((info or {}).get("duration", 0) or 0)
    bounds = []
    for i, s in enumerate(shots):
        if i == 0:
            start = 0.0
        else:
            start = (shots[i - 1]["t"] + s["t"]) / 2
        if i < n - 1:
            end = (s["t"] + shots[i + 1]["t"]) / 2
        elif dur > s["t"]:
            end = dur
        else:
            end = s["t"] + 1.0
        bounds.append((start, end))

    cues = parse_srt(srt_path) if srt_path else []
    voice = [[] for _ in range(n)]
    for st, _en, text in cues:
        idx = n - 1
        for i, (a, b) in enumerate(bounds):
            if a <= st < b or (i == n - 1 and st >= a):
                idx = i
                break
        voice[idx].append(text)

    w = (info or {}).get("width", 720)
    h = (info or {}).get("height", 1280)
    fps = (info or {}).get("fps", 30)
    title = title or f"<片名> · {round(dur)}s 竖屏带货种草片"
    spec = {
        "title": title,
        "subtitle": f"横向读＝时间轴（{n}镜 / {round(dur)}s / {w}×{h} / {fps}fps）｜一镜一列：模块·本镜动作·口播文案·片内字幕·分镜贴图",
        "formula": "本片卖点公式：（模型按模块首次出现顺序补：模块（片内证据）＋…）",
        "shots": [],
    }
    for i, s in enumerate(shots):
        a, b = bounds[i]
        spec["shots"].append({
            "label": f"{i + 1:02d} {a:.2f}–{b:.2f}s",
            "module": "",
            "action": "",
            "voice": "".join(voice[i]),
            "subtitle": "",
            "image": os.path.join(out, f"{s['name']}.jpg"),
        })
    sk = os.path.join(out, "spec.skeleton.json")
    json.dump(spec, open(sk, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"spec 骨架 {n} 镜 -> {sk}（module/action/subtitle 待模型补，voice 已按 SRT 归并）")
    return sk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fps", type=float, default=2)
    ap.add_argument("--whisper-model", default="medium")
    ap.add_argument("--no-whisper", action="store_true")
    ap.add_argument("--sub-y", type=str, default=None,
                    help="字幕带 y 坐标（像素）；填 auto 自动检测亮黄字幕带")
    ap.add_argument("--sub-h", type=int, default=150)
    ap.add_argument("--sub-auto", action="store_true", help="等价 --sub-y auto")
    ap.add_argument("--shots", default=None, help="shots.json：时间点列表或 [{t,name}]")
    ap.add_argument("--gen-spec", action="store_true", help="切片后生成 spec.skeleton.json")
    ap.add_argument("--skeleton-only", action="store_true",
                    help="跳过采集，仅用 --shots 与 out/whisper.srt 生成 spec 骨架")
    ap.add_argument("--title", default=None, help="spec 骨架标题（可选）")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)

    if args.skeleton_only:
        if not args.shots:
            sys.exit("--skeleton-only 需要 --shots shots.json")
        info = None
        pj = os.path.join(args.out, "probe.json")
        if os.path.exists(pj):
            info = json.load(open(pj, encoding="utf-8"))
        srt = os.path.join(args.out, "whisper.srt")
        gen_spec_skeleton(args.out, args.shots, srt if os.path.exists(srt) else None,
                          info, args.title)
        return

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

    # 字幕带：手动 --sub-y 优先；auto/--sub-auto 走亮黄像素自动定位
    sub_y = None
    sub_h = args.sub_h
    if args.sub_y is not None:
        if str(args.sub_y).strip().lower() == "auto":
            det = detect_subtitle_y(frames, info["width"], info["height"])
            if det:
                sub_y, sub_h = det["y"], det["h"]
                print("字幕自动定位:", det)
            else:
                print("⚠️ 未检测到亮黄字幕带（全白字幕/复杂背景可能漏检），请改用手动 --sub-y。")
        else:
            sub_y = int(args.sub_y)
    elif args.sub_auto:
        det = detect_subtitle_y(frames, info["width"], info["height"])
        if det:
            sub_y, sub_h = det["y"], det["h"]
            print("字幕自动定位:", det)
        else:
            print("⚠️ 未检测到亮黄字幕带，请改用手动 --sub-y。")
    if sub_y is not None:
        ss = subtitle_bands(args.video, args.out, sub_y, sub_h)
        print(f"字幕堆叠 {len(ss)} 张（y={sub_y}, h={sub_h}）")

    if args.shots:
        shots = json.load(open(args.shots, encoding="utf-8"))
        made = slice_shots(args.video, args.out, shots)
        print(f"切片 {len(made)} 张")

    if args.gen_spec and args.shots:
        srt = os.path.join(args.out, "whisper.srt")
        gen_spec_skeleton(args.out, args.shots, srt if os.path.exists(srt) else None,
                          info, args.title)

    print("完成。下一步：模型读 contact_*.jpg / subsheet_*.jpg / whisper.txt(+whisper.srt) 复核切点、"
          "三层对齐、打标；可参考 spec.skeleton.json 补全后另存 spec.json。")


if __name__ == "__main__":
    main()
