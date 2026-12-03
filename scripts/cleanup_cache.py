#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""七步法交付后本地缓存清理（白/黑名单 + 交付完整性安全闸）。

定位：任务交付（飞书回读 float=0/embed=镜数、本地带图 xlsx 归档、镜头图齐全）
之后，清理 prep_video.py / publish_direct_feishu.py 产生的过程缓存，让交付目录
只留可交付物。**默认 dry-run 只报告不删除；加 --apply 才真正删除。**

用法:
    # 预览（不删）：显式指定一个或多个拆解目录
    python3 cleanup_cache.py "<项目目录>/2026-12-03_xxx拆解" ["<另一个目录>"]
    # 预览：递归扫描根目录下所有含 spec.json 的拆解目录
    python3 cleanup_cache.py --root "/path/to/豆包-内容策略"
    # 确认无误后执行（默认档：删大体积可重建缓存，保留 whisper/cuts/probe/values/styles）
    python3 cleanup_cache.py --root "<根目录>" --apply
    # 深度清理：额外删 cuts/probe/whisper/values/styles 等已并入 spec/飞书的小中间件
    python3 cleanup_cache.py --root "<根目录>" --apply --deep
    # 连 _tmp_*.xlsx 临时表也删（默认不删，xlsx 一律保守）
    python3 cleanup_cache.py --root "<根目录>" --apply --include-tmp

安全闸（任一不满足则该目录整体跳过、不删任何文件）:
    1. 目录下有 spec.json 且可解析、shots 非空；
    2. 根目录 镜头NN.jpg 数量 == spec.shots 数量；
    3. 至少存在 1 个 横版分镜表_*.xlsx 本地归档。

绝不删除（只删明确黑名单，其它文件一律保留）:
    镜头NN.jpg、横版分镜表_*.xlsx、切片总览.jpg、spec.json、源视频、
    导入用_无图.xlsx、README/Markdown 及其它未识别文件。
"""
import argparse
import fnmatch
import json
import os
import re
import shutil
import sys

SHOT_RE = re.compile(r"^镜头\d+\.jpg$", re.IGNORECASE)
XLSX_RE = re.compile(r"^横版分镜表_.*\.xlsx$", re.IGNORECASE)

# 默认档（--apply 即删）：大体积、可由 prep_video.py 重跑重建的纯缓存
HEAVY_DIRS = ("frames", "subs", ".cache", "__pycache__")
HEAVY_FILE_GLOBS = ("contact_*.jpg", "subsheet_*.jpg", "audio.wav",
                    "scene.log", "prep.log")

# 深度档（再加 --deep）：已并入 spec.json / 飞书表的小中间件
LIGHT_FILES = ("cuts.txt", "probe.json", "whisper.txt",
               "values_direct.json", "styles_direct.json")

# 可选（显式 --include-tmp）：临时 xlsx，默认保守不删
TMP_GLOBS = ("_tmp_*.xlsx",)


def human(n):
    f = float(n)
    for u in ("B", "KB", "MB", "GB"):
        if f < 1024 or u == "GB":
            return f"{int(f)}B" if u == "B" else f"{f:.1f}{u}"
        f /= 1024
    return f"{f:.1f}TB"


def dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


def match_glob(name, patterns):
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def discover(root):
    """递归找含 spec.json 的任务目录；找到后不再下钻其子目录。"""
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        if "spec.json" in filenames:
            found.append(dirpath)
            dirnames[:] = []
    return sorted(found)


def plan_dir(folder, deep, include_tmp):
    """返回 (status, info, deletes)。status='ok' 时 deletes=[(path,is_dir,size)]。"""
    spec_path = os.path.join(folder, "spec.json")
    if not os.path.isfile(spec_path):
        return "skip", "无 spec.json（非七步法直建目录，跳过）", []
    try:
        with open(spec_path, encoding="utf-8") as f:
            spec = json.load(f)
        n_shots = len(spec.get("shots", []))
    except Exception as e:  # noqa: BLE001
        return "skip", f"spec.json 解析失败：{e}", []

    entries = os.listdir(folder)
    shot_imgs = [e for e in entries if SHOT_RE.match(e)]
    xlsx = [e for e in entries if XLSX_RE.match(e)]
    info = {"n_shots": n_shots, "n_shots_img": len(shot_imgs), "n_xlsx": len(xlsx)}

    if n_shots == 0:
        return "skip", "spec.shots 为空，跳过", []
    if len(shot_imgs) != n_shots:
        return "skip", (f"镜头图 {len(shot_imgs)} 张 ≠ spec 镜数 {n_shots}，"
                        "交付可能未完成，跳过（避免误删唯一抽帧）"), []
    if len(xlsx) < 1:
        return "skip", "缺少 横版分镜表_*.xlsx 本地归档，跳过", []

    deletes = []

    def add(path, is_dir, size):
        deletes.append((path, is_dir, size))

    for d in HEAVY_DIRS:
        p = os.path.join(folder, d)
        if os.path.isdir(p):
            add(p, True, dir_size(p))

    for e in entries:
        p = os.path.join(folder, e)
        if os.path.isfile(p) and match_glob(e, HEAVY_FILE_GLOBS):
            add(p, False, os.path.getsize(p))

    if deep:
        for e in entries:
            p = os.path.join(folder, e)
            if os.path.isfile(p) and e in LIGHT_FILES:
                add(p, False, os.path.getsize(p))

    if include_tmp:
        for e in entries:
            p = os.path.join(folder, e)
            if os.path.isfile(p) and match_glob(e, TMP_GLOBS):
                add(p, False, os.path.getsize(p))

    seen, uniq = set(), []
    for item in deletes:
        if item[0] not in seen:
            seen.add(item[0])
            uniq.append(item)
    return "ok", info, uniq


def main():
    ap = argparse.ArgumentParser(
        description="七步法交付后本地缓存清理（默认 dry-run，--apply 才删除）")
    ap.add_argument("dirs", nargs="*", help="一个或多个拆解项目目录")
    ap.add_argument("--root", help="递归扫描该根目录下所有含 spec.json 的拆解目录")
    ap.add_argument("--apply", action="store_true", help="真正删除（默认仅预览）")
    ap.add_argument("--deep", action="store_true",
                    help="额外清理 cuts/probe/whisper/values/styles 小中间件")
    ap.add_argument("--include-tmp", action="store_true",
                    help="连 _tmp_*.xlsx 临时表一起删（默认不删）")
    args = ap.parse_args()

    folders = [os.path.abspath(d) for d in args.dirs]
    if args.root:
        if not os.path.isdir(args.root):
            print(f"--root 不存在：{args.root}")
            sys.exit(2)
        folders += discover(os.path.abspath(args.root))

    seen, dedup = set(), []
    for f in folders:
        if f not in seen:
            seen.add(f)
            dedup.append(f)
    folders = dedup

    if not folders:
        ap.print_help()
        sys.exit(2)

    total_items = 0
    total_bytes = 0
    applied = 0
    skipped = 0

    for folder in folders:
        if not os.path.isdir(folder):
            print(f"[跳过] 目录不存在：{folder}")
            skipped += 1
            continue

        status, info, deletes = plan_dir(folder, args.deep, args.include_tmp)
        print("=" * 72)
        print(f"📁 {folder}")
        if status != "ok":
            print(f"   ⏭️  {info}")
            skipped += 1
            continue

        print(f"   交付校验：spec {info['n_shots']} 镜 / 镜头图 "
              f"{info['n_shots_img']} 张 / 本地 xlsx {info['n_xlsx']} 个 ✅")

        if not deletes:
            print("   无过程缓存可清理（目录已干净）。")
            continue

        bytes_sum = sum(sz for _, _, sz in deletes)
        for p, is_dir, sz in deletes:
            kind = "目录" if is_dir else "文件"
            print(f"   {'删' if args.apply else '将删'} [{kind}] "
                  f"{os.path.basename(p) or p}  ({human(sz)})")
        print(f"   合计 {len(deletes)} 项，约 {human(bytes_sum)}")

        if args.apply:
            for p, is_dir, _sz in deletes:
                try:
                    if is_dir:
                        shutil.rmtree(p)
                    else:
                        os.remove(p)
                except OSError as e:  # noqa: BLE001
                    print(f"   ❌ 删除失败：{p} -> {e}")

            remain_shots = len([e for e in os.listdir(folder) if SHOT_RE.match(e)])
            remain_xlsx = len([e for e in os.listdir(folder) if XLSX_RE.match(e)])
            spec_ok = os.path.isfile(os.path.join(folder, "spec.json"))
            if remain_shots == info["n_shots"] and remain_xlsx >= 1 and spec_ok:
                print(f"   ✅ 清理完成；保留镜头图 {remain_shots} 张、"
                      f"xlsx {remain_xlsx} 个、spec.json 完好。")
                applied += 1
            else:
                print(f"   ⚠️ 删后校验异常：镜头图 {remain_shots}/{info['n_shots']}，"
                      f"xlsx {remain_xlsx}，spec={spec_ok}，请人工检查！")
        else:
            print("   （dry-run 预览，未删除；确认后加 --apply 执行）")

        total_items += len(deletes)
        total_bytes += bytes_sum

    print("=" * 72)
    mode = "已执行删除" if args.apply else "预览（未删除）"
    print(f"汇总：{mode}；可清理 {total_items} 项 / 约 {human(total_bytes)}；"
          f"成功目录 {applied}，跳过 {skipped}。")
    if not args.apply and total_items:
        print("确认无误后追加 --apply；深度清理小中间件再加 --deep。")


if __name__ == "__main__":
    main()
