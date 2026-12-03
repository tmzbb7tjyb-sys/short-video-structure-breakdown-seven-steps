#!/usr/bin/env python3
"""按固定版式生成横版结构表（xlsx）。

用法:
    python3 build_table.py spec.json
    python3 build_table.py spec.json --out 另存路径.xlsx
    python3 build_table.py spec.json --no-images --out 导入用_无图.xlsx

spec.json 结构:
{
  "title": "七小七 0蔗糖巧克力 · 25s 竖屏种草片",
  "subtitle": "横向读＝时间轴（18镜 / 25.2s / 1080×1920 / 30fps）",
  "formula": "本片卖点公式：成分配方原料（可可脂、0蔗糖）＋使用感受与服务（…）",
  "shots": [
    {"label": "01\n0.00–4.93s", "module": "适用人群", "action": "孩子已经在吃",
     "voice": "哪有小朋友不爱吃巧克力的呀？", "subtitle": "哪有小朋友不爱吃巧克力🍫的呀",
     "image": "/abs/path/镜头01.jpg"}
  ]
}

shots 里 image 可省略（无图则该列留空）。模块名必须属于 MODULE_COLORS 白名单：通用底座十项 + 通用扩展七项 + 汽车专属项，见 references/selling-point-taxonomy.md。
"""
import json
import os
import sys

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import TwoCellAnchor, AnchorMarker
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.units import pixels_to_EMU

# 原通用底座十项：色值冻结，禁止改动既有映射（色环 36° 一档，HSL(h,40%,83%)）。
MODULE_COLORS = {
    "适用人群": "#E4C2C2",
    "使用场景": "#E4D7C2",
    "品牌调性和故事": "#DEE4C2",
    "身份认同": "#C9E4C2",
    "市场地位和权威背书": "#C2E4D0",
    "产品代名词": "#C2E4E4",
    "原产地": "#C2D0E4",
    "成分配方原料": "#C9C2E4",
    "使用感受与服务": "#DEC2E4",
    "包装": "#E4C2D7",
    # 通用扩展七项（第二色环，莫兰迪略深一档，跨行业可用）
    "用户痛点": "#E7C3B0",
    "功效功能": "#BFD8C6",
    "工艺科技": "#B9C6D8",
    "风味感官": "#EAD09A",
    "季节与场合": "#CDD9A0",
    "趋势与联名": "#D2B4DE",
    "综合使用成本": "#D8C3A8",
    # 汽车专属八项（仅汽车片直接填第 6 行）
    "驾驶体验": "#BFD4E0",
    "车辆外观": "#D9B8B8",
    "车辆安全": "#BFD9C9",
    "车内空间": "#C9D6E0",
    "车辆内饰": "#D8C9E0",
    "舒适性": "#E0D2B8",
    "智能化": "#B9D6D9",
}
INK = "1F3A5F"
FONT = "宋体"
BORDER_COLOR = "D8D2C6"
COL_W = 21.5
ROW_DEF = [("标题", 46, 20, True), ("副标题", 32, 10.5, False), ("空", 9, 11, False),
           ("表头", 48, 11.5, True), ("公式", None, 15, True), ("模块", 40, 11.5, False),
           ("动作", 46, 11.5, False), ("口播", None, 11, False), ("字幕", None, 11, False),
           ("贴图", 210, 11, False)]
LABELS = ["标题", "副标题", "", "维度 ＼ 镜头", "卖点公式", "卖点公式模块",
          "本镜动作", "口播文案", "片内字幕", "分镜贴图"]


def text_lines(text, per_line=21):
    lines = 0
    for seg in str(text or "").split("\n"):
        width = sum(0.55 if ord(ch) < 128 else 1 for ch in seg)
        lines += max(1, -(-width // per_line))
    return lines


def auto_height(text, base=40, per_line=21):
    return max(base, text_lines(text, per_line) * 22 + 10)


def build(spec, out, with_images=True):
    shots = spec["shots"]
    if not shots:
        raise SystemExit("spec.shots 为空")
    for i, s in enumerate(shots, start=1):
        if s.get("module") not in MODULE_COLORS:
            raise SystemExit(f"未知卖点模块: {s.get('module')!r}")
        if s.get("module") == "包装":
            print(f"⚠️ 第{i}镜模块为「包装」：包装/盒身/陈列只是画面载体，不是卖点；"
                  f"请按该镜口播/字幕语境改判（价格数量→综合使用成本，口味→风味感官，"
                  f"成分料包→成分配方原料，品牌识别→产品代名词），动作行可保留包装画面描述。",
                  file=sys.stderr)

    wb = Workbook()
    ws = wb.active
    ws.title = "横版分镜表"
    ncol = len(shots) + 1
    last = get_column_letter(ncol)
    thin = Side(style="thin", color=BORDER_COLOR)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)

    ws.column_dimensions["A"].width = 20
    for c in range(2, ncol + 1):
        ws.column_dimensions[get_column_letter(c)].width = COL_W

    # 内容
    formula = spec.get("formula", "")
    ws["A5"] = formula
    voice_h = max(auto_height(s.get("voice", ""), 44) for s in shots)
    sub_h = max(auto_height(s.get("subtitle", ""), 44) for s in shots)
    span = max(21, int(ncol * COL_W * 0.92))
    heights = [46, 32, 9, 48, auto_height(formula, 33, span), 40, 46, voice_h, sub_h, 210]

    ws["A1"] = spec.get("title", "")
    ws["A2"] = spec.get("subtitle", "")
    ws.merge_cells(f"A1:{last}1")
    ws.merge_cells(f"A2:{last}2")
    ws.merge_cells(f"A5:{last}5")
    ws["A4"] = LABELS[3]
    for i, lab in enumerate(LABELS[5:], start=6):
        ws.cell(row=i, column=1, value=lab)

    for idx, s in enumerate(shots, start=2):
        col = get_column_letter(idx)
        ws[f"{col}4"] = s.get("label") or f"{idx - 1:02d}"
        ws[f"{col}6"] = s.get("module", "")
        ws[f"{col}7"] = s.get("action", "")
        ws[f"{col}8"] = s.get("voice", "")
        ws[f"{col}9"] = s.get("subtitle", "")

    # 字色/底色/字体/对齐/边框
    for r in range(1, 11):
        ws.row_dimensions[r].height = heights[r - 1]
        for c in range(1, ncol + 1):
            cell = ws.cell(row=r, column=c)
            size = ROW_DEF[r - 1][2]
            bold = ROW_DEF[r - 1][3]
            color = "FFFFFF" if r == 1 else (INK if r != 2 else "C9D6E4")
            fill = "FFFFFF"
            if r == 1 or r == 2:
                fill = INK
            elif r == 4:
                fill = "E9EEF5"
            elif r == 5:
                fill = "FBF6E9"
            elif r == 6:
                fill = MODULE_COLORS.get(str(ws.cell(row=6, column=c).value or ""), "FFFFFF")
                if c == 1:
                    fill = "F2F6F5"
            elif c == 1:
                fill = "F2F6F5"
            cell.font = Font(name=FONT, size=size, bold=bold, color=color)
            cell.fill = PatternFill("solid", fgColor="FF" + fill.lstrip("#").upper())
            cell.alignment = left if r <= 2 else center
            cell.border = box

    ws.freeze_panes = "B5"

    # 嵌图：TwoCellAnchor(editAs=twoCell) 格内贴合居中，随单元格移动/缩放/排序，
    # 不再用 oneCellAnchor 浮动锚点；按原图比例 fit 进第10行目标格，居中留边不变形。
    col_px = COL_W * 7 + 5          # 21.5 字符列宽 ≈ 156px
    row_px = 210 * 96 / 72          # 210pt 行高 ≈ 280px（与飞书 row_sizes 280px 对齐）
    for idx, s in enumerate(shots, start=2):
        if not with_images:
            break
        path = s.get("image")
        if not path:
            continue
        if not os.path.exists(path):
            print(f"警告: 图片不存在 {path}", file=sys.stderr)
            continue
        img = XLImage(path)
        w0, h0 = img.width, img.height
        scale = min(col_px / w0, row_px / h0)
        dw, dh = w0 * scale, h0 * scale
        ox, oy = (col_px - dw) / 2, (row_px - dh) / 2
        c0, r0 = idx - 1, 9         # 0-based：B列=1，第10行=9
        frm = AnchorMarker(col=c0, colOff=pixels_to_EMU(ox), row=r0, rowOff=pixels_to_EMU(oy))
        to = AnchorMarker(col=c0, colOff=pixels_to_EMU(ox + dw), row=r0, rowOff=pixels_to_EMU(oy + dh))
        img.anchor = TwoCellAnchor(editAs="twoCell", _from=frm, to=to)
        ws.add_image(img)

    wb.save(out)
    print(f"已生成 {out}｜{len(shots)} 镜｜图 {sum(1 for s in shots if s.get('image'))} 张")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    out = spec.get("output") or os.path.splitext(sys.argv[1])[0] + ".xlsx"
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]
    build(spec, out, with_images="--no-images" not in sys.argv)
