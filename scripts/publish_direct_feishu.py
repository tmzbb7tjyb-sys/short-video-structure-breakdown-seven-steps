#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""飞书直建优先发布（不生成本地无图 xlsx、不 workbook-import）。

流程:
    spec.json
      -> +workbook-create --values 一步写入固定十行 + --styles 合并/配色/行高列宽/冻结
      -> +workbook-info 取 sheet_id
      -> 逐格 +cells-set-image 嵌入第10行切片
      -> 回读校验 float=0 / embed=镜数
      -> 可选最后跑 build_table.py 出带图 xlsx 归档到本地文件夹

用法:
    python3 publish_direct_feishu.py <项目目录> [--no-local-xlsx] [--title-suffix 后缀]

与 publish_breakdown.py 的区别:
    - 旧路径：build 带图+无图两版 xlsx -> workbook-import 导入无图版 -> styles-put -> 嵌图。
    - 本路径：直接在飞书建表写值，省掉两次 build 与一次 import；本地带图 xlsx 仅在最后归档。
    - 图片仍必须本地 ffmpeg 抽取并逐格 embed，飞书无法从视频直接抽帧。
"""
import json
import os
import re
import subprocess
import sys

from openpyxl.utils import get_column_letter

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SKILL, "scripts"))
from build_table import MODULE_COLORS as MOD  # noqa: E402

INK = "1F3A5F"


def run(cmd, cwd, check=True):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        print("CMD FAIL:", " ".join(cmd))
        print(p.stdout[-2000:])
        print(p.stderr[-2000:])
        sys.exit(1)
    return p.stdout


def tlines(t, per=21):
    l = 0
    for seg in str(t or "").split("\n"):
        w = sum(0.55 if ord(c) < 128 else 1 for c in seg)
        l += max(1, -(-int(w) // per))
    return l


def ah(t, base=44):
    return max(base, tlines(t) * 22 + 10)


def px(pt):
    return round(pt * 1.33)


def formula_px(formula, total_px, font_px=15):
    """合并公式条按飞书像素宽度估算行高，避免固定 52px 截断长公式。"""
    w = sum(font_px if ord(c) > 127 else round(font_px * 0.55) for c in str(formula))
    lines = max(1, -(-w // max(1, total_px)))
    return max(52, lines * 22 + 12)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    folder = os.path.abspath(sys.argv[1])
    no_local = "--no-local-xlsx" in sys.argv
    suffix = ""
    if "--title-suffix" in sys.argv:
        suffix = sys.argv[sys.argv.index("--title-suffix") + 1]

    spec = json.load(open(os.path.join(folder, "spec.json"), encoding="utf-8"))
    shots = spec["shots"]
    n = len(shots)
    last = get_column_letter(n + 1)
    title = spec["title"] + suffix

    # 1) 固定十行 values（A 列行标签 + B..last 各镜）
    rows = [
        [spec["title"]] + [""] * n,
        [spec.get("subtitle", "")] + [""] * n,
        [""] * (n + 1),
        ["维度 ＼ 镜头"] + [s.get("label") or f"{i:02d}" for i, s in enumerate(shots, 1)],
        [spec.get("formula", "")] + [""] * n,
        ["卖点公式模块"] + [s["module"] for s in shots],
        ["本镜动作"] + [s.get("action", "") for s in shots],
        ["口播文案"] + [s.get("voice", "") for s in shots],
        ["片内字幕"] + [s.get("subtitle", "") for s in shots],
        ["分镜贴图"] + [""] * n,
    ]
    values_path = os.path.join(folder, "values_direct.json")
    with open(values_path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)

    # 2) 样式规格（与 publish_breakdown 同源，公式条行高改为动态）
    vh = max(ah(s.get("voice")) for s in shots)
    shh = max(ah(s.get("subtitle")) for s in shots)
    total_formula_px = 140 + n * 150
    row_sizes = [
        {"range": f"{r}:{r}", "size": sz}
        for r, sz in [
            (1, 61), (2, 44), (3, 12), (4, 64),
            (5, formula_px(spec.get("formula", ""), total_formula_px)),
            (6, 52), (7, 58), (8, px(vh)), (9, px(shh)), (10, 280),
        ]
    ]
    col_sizes = [{"range": "A:A", "size": 140}, {"range": f"B:{last}", "size": 150}]
    cell_merges = [{"range": f"A1:{last}1"}, {"range": f"A2:{last}2"},
                   {"range": f"A5:{last}5"}]
    cs = [
        {"range": f"A1:{last}10", "font_family": "宋体", "font_size": 11, "font_color": INK,
         "horizontal_alignment": "center", "vertical_alignment": "middle", "word_wrap": "auto-wrap",
         "border": {"style": "solid", "weight": "thin", "color": "#D8D2C6"}},
        {"range": f"A1:{last}1", "background_color": INK, "font_size": 20, "font_weight": "bold",
         "font_color": "#FFFFFF", "horizontal_alignment": "left"},
        {"range": f"A2:{last}2", "background_color": INK, "font_size": 11, "font_color": "#C9D6E4",
         "horizontal_alignment": "left"},
        {"range": f"A3:{last}3", "background_color": "#FFFFFF"},
        {"range": f"A4:{last}4", "background_color": "#E9EEF5", "font_size": 12,
         "font_weight": "bold", "font_color": INK},
        {"range": f"A5:{last}5", "background_color": "#FBF6E9", "font_size": 15,
         "font_weight": "bold", "font_color": INK},
        {"range": "A6:A10", "background_color": "#F2F6F5"},
    ]
    for i, s in enumerate(shots, start=2):
        col = get_column_letter(i)
        cs.append({"range": f"{col}6:{col}6", "background_color": MOD[s["module"]],
                   "font_size": 12, "font_color": INK})
    cs += [
        {"range": f"B7:{last}7", "font_size": 12, "background_color": "#FFFFFF"},
        {"range": f"B8:{last}9", "font_size": 11, "background_color": "#FFFFFF"},
        {"range": f"B10:{last}10", "background_color": "#FFFFFF"},
    ]
    styles = {"styles": [{
        "name": "横版分镜表",
        "cell_merges": cell_merges,
        "cell_styles": cs,
        "row_sizes": row_sizes,
        "col_sizes": col_sizes,
        "freeze": {"rows": 4, "cols": 1},
    }]}
    styles_path = os.path.join(folder, "styles_direct.json")
    with open(styles_path, "w", encoding="utf-8") as f:
        json.dump(styles, f, ensure_ascii=False)

    # 3) 一步建表 + 写值 + 样式
    cr = json.loads(run([
        "lark-cli", "sheets", "+workbook-create", "--title", title,
        "--values", "@./values_direct.json", "--styles", "@./styles_direct.json",
    ], folder))
    data = cr.get("data", {})
    sp = data.get("spreadsheet") or {}
    tok = (data.get("token") or data.get("spreadsheet_token")
           or sp.get("spreadsheet_token"))
    url = data.get("url") or data.get("spreadsheet_url") or sp.get("url")
    if not tok:
        print("建表回执缺 token，完整回执：")
        print(json.dumps(cr, ensure_ascii=False, indent=2)[:3000])
        sys.exit(1)
    print("[1/4] 飞书直建完成:", url)

    # 4) 取 sheet_id
    info = json.loads(run(["lark-cli", "sheets", "+workbook-info",
                           "--spreadsheet-token", tok], folder))
    sh = info["data"]["sheets"][0]
    sid = sh["sheet_id"]
    print("[2/4] 子表:", sh.get("title") or sh.get("sheet_name"), sid)

    # 5) 逐格嵌图
    for i, s in enumerate(shots, start=2):
        col = get_column_letter(i)
        img = os.path.basename(s["image"])
        r = json.loads(run([
            "lark-cli", "sheets", "+cells-set-image",
            "--spreadsheet-token", tok, "--sheet-id", sid,
            "--range", f"{col}10", "--image", f"./{img}",
        ], folder))
        if not r.get("ok"):
            print("  嵌图失败", col, img, r)
            sys.exit(1)
    print("[3/4] 嵌图完成:", n)

    # 6) 回读校验
    fl = json.loads(run(["lark-cli", "sheets", "+float-image-list",
                         "--spreadsheet-token", tok, "--sheet-id", sid], folder))
    float_n = fl["data"].get("total", 0)
    cg = run(["lark-cli", "sheets", "+cells-get", "--spreadsheet-token", tok,
              "--sheet-id", sid, "--range", f"B10:{last}10"], folder)
    embed_n = cg.count("embed-image")
    print(f"[4/4] 校验: 浮动图={float_n} 嵌图={embed_n} (应={n})")
    if float_n != 0 or embed_n != n:
        sys.exit(2)

    # 7) 本地带图 xlsx 归档（最后一步，满足本地文件夹含表格）
    local_xlsx = None
    if not no_local:
        safe = re.sub(r"[ ·/]+", "_", spec["title"].split("·")[0].strip())
        m = re.search(r"(\d+)s", spec["title"])
        local_xlsx = f"横版分镜表_{safe}_{m.group(1) if m else ''}s.xlsx"
        run(["python3", os.path.join(SKILL, "scripts", "build_table.py"),
             "spec.json", "--out", local_xlsx], folder)
        print("本地归档:", local_xlsx)

    print("URL:", url)
    print("TOKEN:", tok)
    if local_xlsx:
        print("LOCAL:", os.path.join(folder, local_xlsx))


if __name__ == "__main__":
    main()
