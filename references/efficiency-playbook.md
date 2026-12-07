# 批量任务与提速手册（七步法 1.0）

`SKILL.md` 第 2、6、7 节的展开。目标：多条视频同批处理时不偷工、不返工，把墙钟压下来。所有脚本在 `scripts/`，依赖与路径见文末。

---

## 1. 默认产出流程（飞书直建优先）

```
源视频(本地 mp4)
  └─ ① 本地分析：prep_video.py 自动抽帧/接触印片/场景切点/whisper(一次出 SRT+TXT)/字幕带(--sub-y auto 自动定位)/切片；可先 --gen-spec 出 spec.skeleton.json 骨架
        → 模型复核切点、三层对齐、逐镜打标 → 写 spec.json（唯一事实源）
  └─ ② 飞书直建：publish_direct_feishu.py <项目目录>
        → +workbook-create --values 一步写固定十行 + --styles 合并/配色/行高列宽/冻结
        → +workbook-info 取 sheet_id → +cells-set-image 逐格 embed
        → 回读校验 float=0 / embed=镜数
  └─ ③ 本地归档：build_table.py 最后出一份「带图 xlsx」(TwoCellAnchor 格内贴图) 到项目文件夹
  └─ ④ 交付：飞书链接 + 本地文件夹(带图 xlsx + 镜头NN.jpg + 切片总览 + spec.json)
```

- **不是"先飞书再下载"**：本地 xlsx 由 `build_table.py` 最后直接生成，飞书表由 `workbook-create` 直建 + API 嵌图，二者同源 `spec.json`。
- 飞书图片只走 `+cells-set-image` 单元格嵌入；**禁止上传带图 xlsx**（openpyxl 锚点会变浮动图）。
- 改稿：改 `spec.json` 后，本地重建 xlsx；飞书用 `update_feishu_sheet.py` 原地更新（不换链接、不重嵌图）。
- 实测（2026-12-03，④单镜）：`workbook-create --values/--styles` 一步生效，3 个合并区、冻结 4 行 1 列、模块底色、动态公式行高、嵌图 float=0/embed=1 全部回读通过。

## 2. 备选流程（本地先生产 → 飞书导入，需先审 xlsx 时用）

当需要先在本地审带图 xlsx、或依赖 `workbook-import` 保真时，用 `publish_breakdown.py <项目目录>`：

```
build_table.py 出「带图 xlsx」+「--no-images 无图 xlsx」
  → 无图版 +workbook-import 新建在线表 → +styles-put 统一版式
  → +cells-set-image 逐格 embed → 回读校验 → 交付
```

- 带图 xlsx **禁止直接导入飞书**（会变浮动图，再嵌图就一浮一嵌重影）；导入只用无图版。
- 与直建路径同源 `spec.json`，两条路径产出的飞书表结构/样式一致；直建省掉两次 build 与一次 import 的文件中转。

**效率判断（据实）**：直建相对导入路径省掉 `build_table.py` 两次 + `workbook-import` 一次，单条约省 10–20 秒（相对单条 4–19 分钟的分析与嵌图，占比很小）；**飞书逐格嵌图的网络往返、whisper CPU 转写、人工复核才是大头**。直建的真正收益是减少文件中转与"本地/飞书两套渲染"的一致性维护，而非大幅缩短墙钟。本地切片文件夹与 spec 必须保留。

## 3. 单条流水线并行与重排（七步是叙述顺序，不是串行依赖链）

SKILL 第 2 节的七步按"讲清楚"排列；实际执行按依赖关系并行。核心：**口播与画面采集最前并行启动，切点定稿是关键路径，三层对齐与打标合并为一次逐镜分析。**

### 3.1 依赖与并行关系

| 步骤 | 真正依赖 | 并行/顺序处理 |
|---|---|---|
| 1 取口播 | 源视频音频 | **最早启动、不阻塞**：妙记上传/whisper 是长耗时异步任务，源片一进来就后台发起，不等抽帧完 |
| 2 读字幕 | 字幕烧录在画面上 | **拆两段**：切点前先裁字幕带/抽帧粗采（与步骤 3 并行）；切点定稿后再逐镜精读、按镜归位 |
| 3 定切点 | 抽帧/场景检测 | 与 1、2 采集并行；人工复核是关键路径，定稿后才进入切片 |
| 4 切片 | **切点定稿** | 切点后批量 ffmpeg；单镜很快，单条内并行收益小，切点微调只重切受影响镜 |
| 5 三层对齐 | 1 口播＋2 字幕＋3 区间＋4 切片图 | 不看画面的口播/字幕归位可先做；"本镜动作"必须看切片图，故在 4 之后 |
| 6 打模块标签 | 5 的三层语义 | **执行上与 5 合并**：同一镜看片时一次完成对齐＋打标，避免二次读片；思考顺序仍是先对齐后打标，落表随 spec 一起写、受白名单校验 |
| 7 建表交付 | 4 切片＋5/6 spec | spec 定稿即可建表写值；嵌图是网络耗时大头尽早开始；本地 xlsx 归档可与飞书发布并行 |

### 3.2 推荐四阶段时序（单条）

- **T0 并行采集**：①口播转写后台跑 ＋ ②`prep_video.py` 抽帧/烧码接触印片/scene 切点/字幕带。转写**一次直接出 `whisper.srt`（带时间戳）+ `whisper.txt`**，不要先 txt 后补 SRT；字幕带优先 `--sub-y auto` 亮黄像素自动定位（实测顶部字幕带 y≈232/h≈76 命中），检测不到再手动 `--sub-y`，**禁止不定位就盲裁底部**。
- **T1 切点定稿（关键路径）**：人工复核切点（合并误切、补漏切）→ 批量切片 ＋ 口播/字幕按时间戳归镜；**切点定稿即做质量门**（镜数＝切片数＝表列数、切片比例跟源片），别等建表返工。
- **T2 逐镜分析（5＋6 合并）**：先 Read `切片总览.jpg` 建立全片印象，再**每批 4–5 张** Read 切片（一次并行 8 张 360×640 会超时重试）；动作/口播/字幕对齐＋模块判定一次完成。可先 `--gen-spec` 出 `spec.skeleton.json`（镜区间＋voice 已按 SRT 归并），模型只补 module/action/subtitle，校对后另存 `spec.json`。
- **T3 交付（7）**：`publish_direct_feishu.py` 直建飞书 → 嵌图 → 回读校验 → `build_table.py` 本地归档。

### 3.3 顺序调整要点

1. 口播（1）最早异步启动但不阻塞画面分析。
2. 字幕（2）拆"粗采（切点前，并行）"与"逐镜归位（切点后）"，不要在切点未定前逐镜截图。
3. 切片（4）切点定稿后立即做，且必须在动作行（5）之前——动作要靠切片图。
4. 打标（6）不单独串行，合并进 T2 逐镜分析；模块名仍受控、脚本校验。
5. 质量门前移到 T1 切点定稿时，避免"包装误标、浮动图"类后置返工。

> 多条视频同批时，跨片流水线重叠收益更大（一条在 T2 时另一条在 T0/T1），见第 4 节。

## 4. 多条视频并行 SOP（收益最大）

- **分析阶段并行**：多条视频先各自后台跑 `prep_video.py`（抽帧/转写 CPU 密集，并行度按核数，建议 2–3 条同时转写，避免过载）；模型在一条消息里批量 Read 多条 `contact_*.jpg` 接触印片与字幕堆叠图，逐条复核打标，**不得因数量多跳过任何一镜**。
- **发布阶段并行**：每条视频是独立飞书表（不同 token），可并行跑 `publish_breakdown.py`（互不冲突）。
- **同表嵌图默认串行**：`+cells-set-image` 写同一 spreadsheet，并发可能触发 revision 冲突/限流；确需并发用 `xargs -P 4` 小步验证，出现失败立即回退串行并补嵌失败列。
- 并行只加速"无依赖的重复劳动"；切点复核、模块判定、三层对齐仍逐条完成并在每条完成后向用户说明。

## 5. 减少视觉 Read 轮次

- `prep_video.py` 一次生成**烧时间码的接触印片**（PIL 拼图，每格标秒），一次 Read 看全片；切点模糊处再对该区间抽 4fps 密集复核图。
- 字幕带**先定位 y 再裁剪**：优先 `--sub-y auto`（亮黄强调字幕像素自动检测，带货片关键词多为黄色）；全白字幕/检测不到时先抽几帧人工读出字幕所在 y（本片字幕在顶部 y≈249–285，盲裁底部 y=1000 只会得到产品画面），再 `--sub-y <y> --sub-h <h>`。`subsheet_*.jpg` 纵向堆叠后一次 Read 实读；字幕必须按原样抄，ASR 同音错误依据包装实物与烧录字幕校正。
- **逐镜切片 Read 分批**：单批并行 Read 控制在 4–5 张（360×640），一次 8 张易超时导致个别镜补读；先看 `切片总览.jpg`（5×5 带镜号）再分批精读，减少往返。
- 口播与字幕是两套文本：字幕有而口播未读的镜头，口播格注「（片内字幕，口播未读）」；无口播/无字幕分别按 Skill 口径标注，**不得按字幕编造口播**。

## 6. 缓存与增量返工

- **复用缓存（服务返工，可选约定）**：`<项目目录>/.cache/<视频sha256>/` 可集中存放 `frames/ contact_*.jpg cuts.txt audio.wav whisper.txt subs/`，按"视频文件 hash + prep 脚本版本"失效，重跑命中即跳过。当前 `prep_video.py` 默认把 `frames/ subs/ contact_*.jpg subsheet_*.jpg audio.wav scene.log` 直接写到 `--out`（任务目录根），并未自动建 `.cache/<sha256>/`；要跨重跑复用，可在 prep 后把这些产物移入 `.cache/<sha256>/`，或重跑时用独立 `--out` 目录承接。
- **交付后清理（服务交付，必做）**：缓存复用与交付收尾是两件事。该条飞书回读通过、本地 xlsx 归档、镜头图齐全并交付后，跑 `scripts/cleanup_cache.py --root <项目根> --apply`（默认档删 `frames/ subs/ contact_*.jpg subsheet_*.jpg audio.wav scene.log prep.log`；`--deep` 再加 `cuts/probe/whisper/values/styles`）。脚本有"spec 镜数=镜头图数 + 本地 xlsx 存在"安全闸，未交付完整会整体跳过；`镜头NN.jpg`、`横版分镜表_*.xlsx`、`spec.json` 永不删。详见 SKILL 第 10 节。
- **只改模块/公式/文案**：改 `spec.json` → 重建本地带图 xlsx → `update_feishu_sheet.py <目录> <token> <sheet_id>` 原地更新 A5/B6/第6行底色，**不重抽帧、不重嵌图、不换链接**。
- **改切点/切片**：重跑 `prep_video.py --shots` 出切片 → 重建 xlsx → 飞书重嵌受影响列（或镜数变化时整表重发）。
- 同系列片（如同一品牌多条）复用 spec 骨架、模块公式、样式与切片规格；模块库见 `selling-point-taxonomy.md`。

## 7. 质量门前置（防返工，本次返工的教训）

- **建表期**：未知模块名直接报错；填「包装」时 `build_table.py` 向 stderr 打印误用警告（包装是画面载体，默认改判综合使用成本/风味感官/成分/产品代名词，见 SKILL 第4节）。
- **本地 xlsx**：解包 `xl/drawings/drawing*.xml` 校验 `twoCellAnchor` 数=镜数、`oneCellAnchor=0`（格内锚定，禁止浮动）。
- **飞书发布**：`+float-image-list` total=0、第10行 `embed-image` 数=镜数、`+styles-put` 返回 failed=0、`font_size` 整数（11.5→12、10.5→11）。
- **交付前**：镜数=切片数=表列数；每镜动作/口播/字幕三行非空；字幕实读；图片只一层；第2行不挂结构口径尾注。

## 8. ASR 与运行环境

- faster-whisper：快速初转可用 `small`/`int8`，关键片用 `medium` 复核；有 GPU 用 `device=cuda`。`prep_video.py` 已默认 `-f srt` 一次转写并解析出 `whisper.srt`（带时间戳，归镜用）与 `whisper.txt`（纯文本）；手动跑 CLI 用 `-o 文件.srt -f srt --model <m>`（不是 `--output_dir/--output_format`），**不要先 `-f txt` 再补跑 SRT**（模型 CPU 转写重复一遍）。
- 本机无 LibreOffice 时不做 xlsx 转图预览，靠回读单元格/样式/锚点核对；可选安装 LibreOffice 做本地渲染抽检。
- ffmpeg/ffprobe/faster-whisper 路径：通常在 `~/.local/bin/`（新 Shell 默认 PATH 不含时先 `export PATH="$HOME/.local/bin:$PATH"`；脚本也会自动探测 `~/.local/bin`、`/opt/homebrew/bin`、`/usr/local/bin`）。

## 9. 脚本清单（均在 `scripts/`）

| 脚本 | 作用 | 何时用 |
|---|---|---|
| `prep_video.py <视频> --out <目录> [--fps 2] [--whisper-model medium] [--no-whisper] [--sub-y 940\|auto] [--sub-h 150] [--sub-auto] [--shots shots.json] [--gen-spec] [--skeleton-only] [--title 片名]` | 抽帧/接触印片/scene 切点/whisper(一次 SRT+TXT)/字幕带(auto 定位)/按点切片/spec 骨架 | 每条视频分析起点 |
| `publish_direct_feishu.py <项目目录> [--no-local-xlsx] [--title-suffix 后缀]` | **默认**：workbook-create 直建十行+样式 → 嵌图 → 校验 → 本地归档 xlsx | 新片一键直建发布 |
| `build_table.py spec.json --out x.xlsx`（`--no-images` 出导入版） | 固定十行版式、模块配色、TwoCellAnchor 嵌图 | 本地归档 / 备选导入版 |
| `publish_breakdown.py <项目目录>` | 备选：build 两版 → 导入飞书 → 样式 → 逐格嵌图 → 回读校验，打印 URL | 需先审 xlsx / 导入保真 |
| `update_feishu_sheet.py <目录> <token> <sheet_id>` | 改 spec 后原地更新 A5/B6/第6行底色并回读 | 已发布表改模块/公式 |
| `cleanup_cache.py <目录...> 或 --root <根> [--apply] [--deep] [--include-tmp]` | 交付后安全清理过程缓存；默认 dry-run，`--apply` 才删，带交付完整性安全闸 | 每条交付完成后收尾 |

## 10. 单条墙钟基线与提速 SOP（2026-12-07 实测，34s / 25 镜）

> 仅作量级参考（片长、镜数、模型速度、机器核数差异大），不是硬性 SLA；目的是把返工与串行轮次压下去。

**阶段墙钟（执行墙钟＝T0 启动 → 本地 xlsx 归档）**：

| 阶段 | 实测 | 主要耗时 |
|---|---|---|
| T0 并行采集 | ≈5 min | whisper 转写为最长支线；本片曾因先 txt 后补 SRT 多跑一轮 |
| T1 切点＋切片 | ≈4 min | 接触印片复核、合并 scene 抖动、25 张切片 |
| T2 逐镜分析＋spec | ≈17 min | 占比最大；含 3 张切片并行 Read 超时补读 |
| T3 飞书发布 | ≈83 s | 直建＋逐格嵌图＋回读＋本地归档 |
| **执行墙钟合计** | **≈33 min** | 10:18 启动 → 10:50:56 xlsx 归档 |
| 用户感知端到端 | ≈38–40 min | 另含启动环境侦察与交付后清理 |

**本次返工点（已固化为脚本/手册约束）**：

1. 字幕盲裁底部（y=1000/h=280）全是产品画面、无字幕 → 像素扫描重定位到顶部 y≈249–285；改为 `--sub-y auto` 自动检测。
2. whisper 先出无时间戳 txt，归镜时补跑 SRT，重复占 CPU → prep 一次出 SRT+TXT。
3. 一次并行 Read 8 张切片，镜头 10/13/15 超时补读 → T2 每批 4–5 张、先看总览。
4. 启动前串行通读 8 个手册/脚本源码 → 启动即并行发起采集，手册与脚本按阶段读（T0 前读 prep/本手册第 3、5 节；T2 前再读 table-spec/taxonomy；发布前读 publish 脚本参数）。

**通用提速纪律**：

- 源片一进来先后台起 `prep_video.py`（含 whisper），再做环境/手册准备，不要等采集完才读文档。
- 能并行的工具调用（抽帧/转写/场景检测、多批 Read、飞书回读与本地归档）一次发出；有依赖的才串行。
- 每条交付回复汇总阶段墙钟（并行采集 / 飞书发布 / 批次端到端），并标注执行墙钟与用户感知口径，便于复盘（用户偏好）。
- 批量多条走第 4 节跨片流水线重叠；T2 是模型密集关键路径，优先保证不返工，而非压缩单镜判断时间。

> 脚本只负责版式与自动化；切点、模块、口播/字幕对齐、公式条证据由模型判断，质量门见 SKILL 第 6 节。
