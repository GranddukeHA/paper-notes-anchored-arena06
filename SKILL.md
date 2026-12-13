---
name: paper-notes-anchored
description: >-
  把真实科研论文转成按原文章节组织、字段化、可回查原文的结构化阅读笔记。
  当任务要求阅读或总结论文、回答论文里的问题、整理论文卡片、提取知识点，
  或要求结论能回到页码、段落、图表位置时使用。PDF 转文本、章节切分、骨架
  生成、Markdown 渲染、锚点核验、索引与 result 合并交给确定性脚本，模型
  专注阅读、判断与写作。
---

# 锚点先行的结构化论文笔记

## 适用与不适用

用：给定真实论文（PDF/TXT/MD），要求总结、问答、论文卡片、知识点清单、
可检索笔记，或要求关键结论能按页码/段落/图表回查。

不用：没有原文、只凭领域常识写综述；只要求全文逐句翻译而不要笔记。

## 两条硬规则

1. **任务要求优先于模板**。task.md 里每一项要求（问题、字段、格式、语言）
   都必须有产物；模板只补足它没说的部分。
2. **关键论断必须可回查**：章节 + 页码 + 行范围 + 原文短引。原文没有的
   不写，标 `not_reported`；原文矛盾的两处都列。

## 环境（60 秒内完成）

1. `SKILL_DIR` = 本 `SKILL.md` 所在目录；命令一律用
   `python "$SKILL_DIR/scripts/extract_text.py"` 形式，禁止写死安装路径。
2. Python 解释器：优先 `python3`，否则 `python`。都没有则手写笔记，并在
   `uncertainty` 写明未做机器核验。
3. 材料定位顺序：`case.json` 声明 → `task.md` 指定 → 列出 `/input/`。
   中间文件放 `/app/work`，交付物放 `/app/output`。
4. 双栏论文默认不加 `--layout`。

## 交付物

| 产物 | 默认文件名 | 说明 |
|---|---|---|
| 笔记 Markdown | `notes.md` | 由 render_notes.py 从 JSON 生成 |
| 机读笔记 | `paper_card.json` | 唯一事实来源，含答案/卡片/章节/知识点 |
| 锚点核验报告 | `anchors_report.json` | verify_notes.py 输出 |
| 可检索索引 | `notes_index.json` | build_index.py 输出 |
| 契约结果 | `result.json` | 保留 output_contract 全部字段与 case_id |

文件名以 `output_contract` 为准；契约没规定的才用上表默认名。

## 时间纪律（单案例 900 秒 / 64 请求 / 单响应 16K tokens）

- **0–90 秒**：读 contract 与 task.md，跑提取、切分、骨架。
- **90–600 秒**：阅读与写作。先写任务答案，再写卡片五项，再逐节写摘要。
- **600–750 秒**：核验一次，只修 error；渲染 Markdown。
- **750–860 秒**：生成索引与 result，自查。
- **860 秒之后**：停止增值工作，确保已有产物可交付并如实标注状态。

每完成一块就写盘一次（改 JSON 后保存），不要攒到最后一次性输出；
单次响应只写一个章节或一组字段，避免超长被截断。

## 六步流程

### 1. 读要求

读 `case.json` 与 `task.md`，记下 `case_id`、`output_contract` 全部字段、
语言要求、以及每道显式问题（含子问题）。问题编号 q1…qn 稍后写进
`task_answers`；没有额外问题就留空数组。

### 2. 提取与切分

```bash
python "$SKILL_DIR/scripts/extract_text.py" --input <论文...> \
  --outdir /app/work/anchored --report /app/work/extract_report.json
python "$SKILL_DIR/scripts/segment_sections.py" \
  --anchored /app/work/anchored/<主论文>.anchored.txt --out /app/work/sections.json
```

看两份输出：`status != ok` 的材料进缺口清单；`warnings` 里的扫描页、
低文本页要写进笔记的缺口说明；`fallback=true` 表示没识别到标题，此时章节
对齐不可机器核验，用行级锚点并在 `uncertainty` 说明。

### 3. 生成骨架

```bash
python "$SKILL_DIR/scripts/build_skeleton.py" --sections /app/work/sections.json \
  --case /input/case.json --out-md /app/work/note_skeleton.md \
  --out-json /app/output/paper_card.json
```

骨架按原文顺序排列，不要重排、不要删节。之后就一直编辑
`/app/output/paper_card.json` 这一个文件（它是核验与渲染的对象）。

### 4. 读原文、写作

读锚定全文的对应行窗口（大文件按章节分段读，不要一次读全文）。
写入顺序：

1. `task_answers`：每题的答案、状态、锚点；
2. `card`：五项必填 + 可选两项；
3. `section_summaries`：每个一级节至少两槽（预算紧就写 purpose 与
   conclusion_transition 各一句）；
4. `knowledge_points`：术语/缩写/指标，去重后可留 2–6 条；
5. `not_reported` / `conflicts`：缺口与冲突登记。

字段定义见 `references/field-dictionary.md`，锚点规则见
`references/anchor-format.md`，写法见 `references/summary-style.md`，
事实分层见 `references/source-discipline.md`。

写作底线：数值照抄（不换算、不约数、保留正负号与 %）；引文照抄；
`anchors` 里 `lines` 必须来自锚定全文的真实行号。

### 5. 核验一次，渲染

```bash
python "$SKILL_DIR/scripts/verify_notes.py" \
  --anchored /app/work/anchored/<主论文>.anchored.txt \
  --sections /app/work/sections.json --notes /app/output/paper_card.json \
  --out /app/output/anchors_report.json
python "$SKILL_DIR/scripts/render_notes.py" --notes /app/output/paper_card.json \
  --sections /app/work/sections.json --verify /app/output/anchors_report.json \
  --out /app/output/notes.md
```

**只修一轮**，按错误类型处理：

| 报错 | 处理 |
|---|---|
| `anchor_invalid` | 用真实行号/页码改正，或删掉该锚点重定位 |
| `quote_mismatch` | 换成原文里的句子，不要改写 |
| `unsourced_number` | 该数值在证据窗口找不到：改成原文值，或删掉这句话 |
| `field_missing` / `field_empty` | 补写，或改状态为 `not_reported` 并登记 |
| `section_missing` / `section_uncovered` | 补该节摘要，或标 `skipped` 并写理由 |

`quote_short`、`quote_near_match`、`quote_too_long` 是格式提示（warning），
记录即可，不必重写整篇。核验不通过的部分不要假装通过：改不了就在
`uncertainty` 写明。

### 6. 索引与契约结果

```bash
python "$SKILL_DIR/scripts/build_index.py" --notes /app/output/paper_card.json \
  --sections /app/work/sections.json --out /app/output/notes_index.json
python "$SKILL_DIR/scripts/make_result.py" --case /input/case.json \
  --out /app/output/result.json --extract /app/work/extract_report.json \
  --sections /app/work/sections.json --verify /app/output/anchors_report.json \
  --index /app/output/notes_index.json \
  --set notes_markdown=/app/output/notes.md \
  --set paper_card=/app/output/paper_card.json \
  --set anchors_report=/app/output/anchors_report.json \
  --set notes_index=/app/output/notes_index.json \
  --status complete
```

`--set` 的字段名与取值以本案例 `output_contract` 为准（上例是笔记类契约的
五项）。`--status complete` 只在同时满足时使用：所有显式问题已作答或已
如实标注、五项卡片字段非空或明确缺失、契约字段均有真实产物、影响论断的
error 已消除。否则用 `partial` 或 `blocked`，并在 `uncertainty` 写清缺口。

## 异常处置

| 情况 | 处置 |
|---|---|
| PDF 加密/权限受限 | 进缺口清单，相关字段 `not_reported`，`status=partial` |
| 扫描件/无文本层 | 有 OCR 就用 OCR 结果并注明；否则列缺口，不猜内容 |
| 低文本页、图表页 | 写明受影响页；只对有文字层的部分下结论 |
| 双栏错序、编号乱跳 | 保留行号与提取顺序，不按编号重排；在 `uncertainty` 说明 |
| 识别不到标题（fallback） | 用行级锚点继续，标注章节对齐不可机器核验 |
| 表格行被当成标题 | 在 sections.json 删掉该条，记入 `changes` |
| 原文无局限段 | 从方法/讨论找有锚点的约束；找不到就 `not_reported` |
| 数值冲突 | 两处取值与各自锚点都写进 `conflicts`，不取平均、不擅自取舍 |
| 预算将尽 | 保卡片、答案、已写章节与 result；其余标 `skipped` 并写理由 |

## 交付前自查

- task.md 的每个问题都有答案或明确的 `not_reported`/`unclear`；
- 五项卡片字段非空，或状态为 `not_reported` 且登记在清单里；
- 每个一级节有摘要；跳过的小节写了理由；
- `anchors_report.json` 的 error 已处理，warning 已记录；
- `notes.md` 由 JSON 渲染（不手改），`result.json` 无空契约字段。

## 限制

- 章节识别是启发式：标准 IMRaD 与编号标题可靠，极端版式会退化并显式标记。
- 机器核验只判"能否回原文"（坐标、引文、数值、覆盖），不判科学合理性、
  也不读图表像素；转述是否忠实仍靠阅读纪律。
- 短引匹配做大小写/空白/连字符归一，能容忍换行；不接受翻译式改写。
