# 踩坑清单

## 表格

- `openpyxl` 存回会清空图片锚点（anchors → 0）。改本地表时若表内已有图，必须「读旧值 → 重建 → 重新插图 → 回读张数」，不能直接 `load → save`。
- 直接改 `xlsx` 里的 `sheet/styles` XML 可以保住图，但重打包时 `[Content_Types].xml` 必须放包内首位，且所有条目时间戳 ≥ 1980，否则 Excel / 飞书打不开。
- 飞书 `font_size` 只收整数，传 11.5 会报错。
- `+dim-delete` 属高风险，需带 `--yes`；删除行前先 `+csv-get` 回读确认行号，插删会让行号位移。
- `+workbook-import --file` 只认当前工作目录的相对路径，绝对路径会失败，先 `cd` 再传。
- 从导出 xlsx 抠图要按 drawing 的列锚点归属，并剔除 298×147 的飞书品牌小图（落在列 0），否则每份会多一张垃圾图。

- **带图 xlsx 直接导入飞书会变成浮动图**，之后再逐格 `+cells-set-image` 就叠成两层（一浮一嵌），肉眼看是重影。导入必须用 `--no-images` 生成的无图版，图片只走单元格嵌入。
- 清浮图要先 `+float-image-list` 拿 `float_image_id`，再 `+float-image-delete --yes`；不带 `--yes` 会静默失败（stdout 为空），列表数量不变。

## 视频与文本

- 妙记逐字稿只有一个整段时间戳，不能拿来切分镜，只能取文本；`minute not ready` 要轮询等。
- 字幕必须放大逐条读，整图 OCR 会漏行、会把 emoji 吃掉。
- 差分切点在快速转场处会多切，需人工合并；动作起势处切点比峰值处更自然。
- 切片比例跟源片，源片 540×960 就出 540×960。统一转 9:16 会变形，用户明确否决过。
- **字幕带先定位 y 再裁，别盲裁底部**：带货片烧录字幕常在画面顶部（本片 y≈249–285），直接裁底部 y=1000/h=280 只会得到产品画面、零字幕。优先 `prep_video.py --sub-y auto`（亮黄强调像素检测，实测 y=232/h=76 命中）；全白字幕/检测不到时先抽几帧人工读 y，再 `--sub-y <y> --sub-h <h>`。
- **whisper 首次就出 SRT**：先 `-f txt` 只有纯文本、无时间戳，归镜时还得补跑 SRT，模型 CPU 转写重复一遍；`prep_video.py` 已默认一次出 `whisper.srt`+`whisper.txt`。
- **逐镜切片 Read 每批 ≤5 张**：一次并行 Read 8 张 360×640 切片会超时（本片镜头 10/13/15 超时后补读），4–5 张/批稳妥；先 Read `切片总览.jpg` 再分批精读。

## 环境

- macOS 用 `sed -i ''`，BSD 参数与 GNU 不同。
- 本机可能没有 LibreOffice，`soffice` 不存在时无法把 xlsx 转图预览，改为回读单元格值与样式核对。
- 表格在编辑器里处于打开状态时，只能改底层产物并提示用户保存；文件已关闭时先备份再改真实文件。

## 批量、并发与缓存（详见 efficiency-playbook.md）

- 多条视频并行只加速无依赖环节：不同飞书表（不同 token）可并行 `publish_breakdown.py`；**同一表内 `+cells-set-image` 默认串行**，并发写同一 spreadsheet 易触发 revision 冲突/限流，确需并发用 `-P 4` 小步验证，失败立即回退串行并补嵌失败列。
- ffmpeg/whisper 是 CPU 密集，多条同时转写并行度按核数（建议 2–3），过载反而更慢；抽帧与转写可在单条内并行。
- 缓存按「视频 sha256 + prep 脚本版本」存 `.cache/`，命中即跳过；改模块/公式只跑 `update_feishu_sheet.py` 原地更新（不换链接、不重嵌图），改切点才重切片并重嵌受影响列。
- **交付后必须清缓存**：`frames/ subs/ contact_*.jpg subsheet_*.jpg audio.wav scene.log prep.log` 是可由 prep 重跑重建的过程缓存，交付（飞书回读 float=0/embed=镜数 + 本地 xlsx 归档 + 镜头图齐全）后用 `scripts/cleanup_cache.py --apply` 清理；`--deep` 再清 `cuts/probe/whisper/values/styles`。**`镜头NN.jpg`、`横版分镜表_*.xlsx`、`spec.json` 是交付/返工依据，绝不删**；脚本有 spec 镜数=镜头图数 + xlsx 存在的安全闸，未交付完整会整体跳过。禁止 `rm -rf *.jpg` 或 `rm -rf 目录/*`（会误删镜头图）；`_tmp_*.xlsx` 默认不删，需 `--include-tmp`。
- 飞书直建（`publish_direct_feishu.py`，默认）跳过本地 xlsx 与 workbook-import，只省 build×2+import 的秒级中转，**逐格嵌图的网络往返与 whisper/人工复核才是大头**；本地切片文件夹与 spec 必须保留，最后仍补一份本地 xlsx 归档。
- **启动即并行采集、文档按阶段读**：源片一进来先后台跑 `prep_video.py`（含 whisper），再做环境侦察与手册阅读；不要启动前串行通读全部手册与脚本源码（本片启动侦察＋读 8 个文件约占 6–8 min 等待/返工）。T0 前读 prep/playbook 第 3、5 节，T2 前读 table-spec/taxonomy，发布前读 publish 脚本参数。
- **交付汇总阶段墙钟**：每条拆片回复给出并行采集、飞书发布、批次端到端耗时，并区分"执行墙钟（T0 启动→xlsx 归档）"与"用户感知端到端（含启动侦察＋清理）"；用户对耗时敏感，复盘要落到具体返工点（盲裁字幕、重复转写、图片超时、串行读文件）。
- `+workbook-create --values @file --styles @file` 可同传两个 @file，一步写值+样式；`--values` 搭配 `--styles` 时 styles 项的 `name` 被忽略。**回执 token 在 `data.spreadsheet.spreadsheet_token`、url 在 `data.spreadsheet.url`**（不是 data.token），脚本已兼容两种位置。
- 直建后必须 `+workbook-info` 取 `sheet_id`（默认子表常叫 `Sheet1`，不要猜），再嵌图；回读用 `+workbook-info` 的 `merged_cells_count`（应为合并数）、`+sheet-info` 的 `frozen_rows/frozen_columns/merged_cells/row_heights`、`+cells-get --include style` 的 `background_color` 确认样式真生效，不能只看 create 回执 ok。
- 本地 xlsx 贴图必须 `TwoCellAnchor(editAs="twoCell")` 格内锚定；旧 `ws.add_image` 默认 OneCellAnchor 是浮动对象，用户明确否决。交付前解包 `xl/drawings/drawing*.xml` 校验 twoCell=镜数、oneCell=0。

## 交互

- 用户对「结构口径」类尾注敏感，正文、副标题尾、公式条尾都不要挂来源后缀，来源只写进副标题的读法说明里。
- 用户否决过的：Numbers、WPS、画面字层、固定 9:16、段号占比。不要再提议。
- 「包装」是画面载体不是卖点模块：默认按语境归并到综合使用成本（套装/到手件数/赠品）、风味感官（包装内食物）、成分、产品代名词等，只有包装本身构成可感知卖点（如便携/保鲜/材质）且有片内证据时才保留，并在公式条写明证据。
