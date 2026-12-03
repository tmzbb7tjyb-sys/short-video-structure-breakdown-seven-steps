#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""七步法拆解产物一键发布：本地带图xlsx + 无图xlsx -> 飞书导入 -> styles -> 嵌图 -> 校验。
用法: python3 publish_breakdown.py <项目目录>
"""
import json, os, subprocess, sys, re
from openpyxl.utils import get_column_letter

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(SKILL, "scripts", "build_table.py")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
from build_table import MODULE_COLORS as MOD  # 与建表脚本同一白名单/配色

def run(cmd, cwd, check=True):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        print("CMD FAIL:", " ".join(cmd)); print(p.stdout[-2000:]); print(p.stderr[-2000:]); sys.exit(1)
    return p.stdout

def tlines(t, per=21):
    l=0
    for seg in str(t or "").split("\n"):
        w=sum(0.55 if ord(c)<128 else 1 for c in seg)
        l+=max(1,-(-int(w)//per))
    return l
def ah(t, base=44): return max(base, tlines(t)*22+10)

def main(folder):
    folder=os.path.abspath(folder)
    spec=json.load(open(os.path.join(folder,"spec.json"),encoding="utf-8"))
    shots=spec["shots"]; n=len(shots); last=get_column_letter(n+1)
    title=spec["title"]
    # 1. build xlsx
    local_xlsx=f"横版分镜表_{re.sub(r'[ ·/]+','_',title.split('·')[0].strip())}_{re.search(r'(\d+)s',title).group(1)}s.xlsx"
    run(["python3",BUILD,"spec.json","--out",local_xlsx],folder)
    run(["python3",BUILD,"spec.json","--no-images","--out","导入用_无图.xlsx"],folder)
    print("[1/6] 本地表已生成:",local_xlsx)
    # 2. import
    imp=json.loads(run(["lark-cli","sheets","+workbook-import","--file","./导入用_无图.xlsx","--name",title],folder))
    d=imp["data"]; tok=d["token"]; url=d["url"]
    print("[2/6] 导入飞书:",url)
    # 3. workbook info
    info=json.loads(run(["lark-cli","sheets","+workbook-info","--spreadsheet-token",tok],folder))
    sh=info["data"]["sheets"][0]; sid=sh["sheet_id"]; sname=sh["sheet_name"]
    print("[3/6] 子表:",sname,sid)
    # 4. styles
    vh=max(ah(s["voice"]) for s in shots); shh=max(ah(s["subtitle"]) for s in shots)
    px=lambda pt: round(pt*1.33)
    row_sizes=[{"range":f"{r}:{r}","size":sz} for r,sz in [
        (1,61),(2,44),(3,12),(4,64),(5,52),(6,52),(7,58),(8,px(vh)),(9,px(shh)),(10,280)]]
    col_sizes=[{"range":"A:A","size":140},{"range":f"B:{last}","size":150}]
    cs=[{"range":f"A1:{last}10","font_family":"宋体","font_size":11,"font_color":"#1F3A5F",
         "horizontal_alignment":"center","vertical_alignment":"middle","word_wrap":"auto-wrap",
         "border":{"style":"solid","weight":"thin","color":"#D8D2C6"}}]
    cs += [
      {"range":f"A1:{last}1","background_color":"#1F3A5F","font_size":20,"font_weight":"bold","font_color":"#FFFFFF","horizontal_alignment":"left"},
      {"range":f"A2:{last}2","background_color":"#1F3A5F","font_size":11,"font_color":"#C9D6E4","horizontal_alignment":"left"},
      {"range":f"A3:{last}3","background_color":"#FFFFFF"},
      {"range":f"A4:{last}4","background_color":"#E9EEF5","font_size":12,"font_weight":"bold","font_color":"#1F3A5F"},
      {"range":f"A5:{last}5","background_color":"#FBF6E9","font_size":15,"font_weight":"bold","font_color":"#1F3A5F"},
      {"range":"A6:A10","background_color":"#F2F6F5"}]
    for i,s in enumerate(shots,start=2):
        col=get_column_letter(i)
        cs.append({"range":f"{col}6:{col}6","background_color":MOD[s["module"]],"font_size":12,"font_color":"#1F3A5F"})
    cs += [{"range":f"B7:{last}7","font_size":12,"background_color":"#FFFFFF"},
           {"range":f"B8:{last}9","font_size":11,"background_color":"#FFFFFF"},
           {"range":f"B10:{last}10","background_color":"#FFFFFF"}]
    styles={"styles":[{"name":sname,"cell_styles":cs,"row_sizes":row_sizes,"col_sizes":col_sizes,"freeze":{"rows":4,"cols":1}}]}
    with open(os.path.join(folder,"styles.json"),"w",encoding="utf-8") as f:
        json.dump(styles,f,ensure_ascii=False)
    sp=json.loads(run(["lark-cli","sheets","+styles-put","--spreadsheet-token",tok,"--styles","@./styles.json"],folder))
    print("[4/6] 样式应用:",sp["data"].get("succeeded"),"/",sp["data"].get("total"))
    # 5. embed images
    for i,s in enumerate(shots,start=2):
        col=get_column_letter(i)
        img=os.path.basename(s["image"])
        r=json.loads(run(["lark-cli","sheets","+cells-set-image","--spreadsheet-token",tok,"--sheet-id",sid,
                          "--range",f"{col}10","--image",f"./{img}"],folder))
        if not r.get("ok"): print("  嵌图失败",col,img,r); sys.exit(1)
    print("[5/6] 嵌图完成:",n)
    # 6. verify
    fl=json.loads(run(["lark-cli","sheets","+float-image-list","--spreadsheet-token",tok,"--sheet-id",sid],folder))
    float_n=fl["data"].get("total",0)
    cg=run(["lark-cli","sheets","+cells-get","--spreadsheet-token",tok,"--sheet-id",sid,"--range",f"B10:{last}10"],folder)
    embed_n=cg.count("embed-image")
    print(f"[6/6] 校验: 浮动图={float_n} 嵌图={embed_n} (应={n})")
    print("URL:",url)
    print("LOCAL:",os.path.join(folder,local_xlsx))
    if float_n!=0 or embed_n!=n: sys.exit(2)

if __name__=="__main__":
    main(sys.argv[1])
