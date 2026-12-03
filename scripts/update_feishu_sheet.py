#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""增量更新已发布飞书表：改 spec 后原地更新，不换链接、不重嵌图片。

用法:
    python3 update_feishu_sheet.py <项目目录> <spreadsheet_token> <sheet_id>

更新内容:
    1) A5 卖点公式条（合并格左上角）
    2) B6:last6 各镜模块值
    3) 第 6 行模块底色（按 build_table.MODULE_COLORS）
回读校验:
    float-image-list=0、第10行 embed-image 数=镜数、第6行与A5无「包装」残留。

注意:
    - 图片已在第10行以 embed-image 存在，本脚本不重嵌；若切片文件本身更换，
      需对对应列另行 `lark-cli sheets +cells-set-image` 覆盖。
    - 仅改文本/模块/配色时用本脚本；整表结构或镜数变化时建议重跑 publish_breakdown.py 新建表。
"""
import json
import os
import subprocess
import sys

from openpyxl.utils import get_column_letter

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SKILL, "scripts"))
from build_table import MODULE_COLORS as MOD  # noqa: E402


def run(cmd, cwd=None, check=True):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        print("CMD FAIL:", " ".join(cmd))
        print(p.stdout[-1500:])
        print(p.stderr[-1500:])
        sys.exit(1)
    return p.stdout


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    folder = os.path.abspath(sys.argv[1])
    tok, sid = sys.argv[2], sys.argv[3]
    spec = json.load(open(os.path.join(folder, "spec.json"), encoding="utf-8"))
    shots = spec["shots"]
    n = len(shots)
    last = get_column_letter(n + 1)

    # 1) A5 公式条
    run(["lark-cli", "sheets", "+cells-set", "--spreadsheet-token", tok, "--sheet-id", sid,
         "--range", "A5", "--cells", json.dumps([[{"value": spec["formula"]}]], ensure_ascii=False)],
        cwd=folder)
    print("A5 公式条已更新")

    # 2) B6:last6 模块值
    row = [[{"value": s["module"]} for s in shots]]
    run(["lark-cli", "sheets", "+cells-set", "--spreadsheet-token", tok, "--sheet-id", sid,
         "--range", f"B6:{last}6", "--cells", json.dumps(row, ensure_ascii=False)], cwd=folder)
    print(f"B6:{last}6 模块值已更新")

    # 3) 第6行底色
    cs = []
    for i, s in enumerate(shots, start=2):
        col = get_column_letter(i)
        cs.append({"range": f"{col}6:{col}6", "background_color": MOD[s["module"]],
                   "font_size": 12, "font_color": "#1F3A5F",
                   "horizontal_alignment": "center", "vertical_alignment": "middle",
                   "word_wrap": "auto-wrap"})
    styles = {"styles": [{"name": "横版分镜表", "cell_styles": cs}]}
    with open(os.path.join(folder, "styles_update.json"), "w", encoding="utf-8") as f:
        json.dump(styles, f, ensure_ascii=False)
    sp = json.loads(run(["lark-cli", "sheets", "+styles-put", "--spreadsheet-token", tok,
                         "--styles", "@./styles_update.json"], cwd=folder))
    print("第6行底色:", sp["data"].get("succeeded"), "/", sp["data"].get("total"))

    # 4) 回读校验
    fl = json.loads(run(["lark-cli", "sheets", "+float-image-list",
                         "--spreadsheet-token", tok, "--sheet-id", sid], cwd=folder))
    float_n = fl["data"].get("total", 0)
    cg = run(["lark-cli", "sheets", "+cells-get", "--spreadsheet-token", tok, "--sheet-id", sid,
              "--range", f"B10:{last}10"], cwd=folder)
    embed_n = cg.count("embed-image")
    csv6 = run(["lark-cli", "sheets", "+csv-get", "--spreadsheet-token", tok, "--sheet-id", sid,
                "--range", f"B6:{last}6"], cwd=folder)
    csv5 = run(["lark-cli", "sheets", "+csv-get", "--spreadsheet-token", tok, "--sheet-id", sid,
                "--range", "A5"], cwd=folder)
    ok = float_n == 0 and embed_n == n and "包装" not in csv6 and "包装" not in csv5
    print(f"校验: 浮动图={float_n} 嵌图={embed_n}/{n} 第6行残留包装={'包装' in csv6} "
          f"公式条残留包装={'包装' in csv5} -> {'PASS' if ok else 'FAIL'}")
    if not ok:
        sys.exit(2)


if __name__ == "__main__":
    main()
