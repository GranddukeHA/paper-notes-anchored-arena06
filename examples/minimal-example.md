# 最小调用示例（合成夹具，非平台正式案例）

夹具是一篇合成3页英文论文，LaTeX 经 pdflatex 真实编译；另测图片型PDF和
纯文本摘要。以下数值是真实脚本输出，不代表正式案例或基础 Agent 对照。
主工作流仍为六个脚本，不需要 manifest、分片哈希或外部服务。

## 1. 提取、章节与骨架

```bash
python scripts/extract_text.py --input paper/main.pdf paper/scanned.pdf paper/abstract.txt \
  --outdir work/anchored --report work/extract_report.json
# {"total": 3, "ok": 2, "failed": 1, "needs_gap_listing": ["...scanned.pdf"]}
```

主 PDF：pdftotext 得3页4580字符；图片PDF判 `empty_text_layer`；纯文本
`direct-read(utf-8)` 并报告 page 粒度降级。单页低文本覆盖率另列在
`page_coverage`；同名异内容输入会按内容 hash 区分输出文件名。

```bash
python scripts/segment_sections.py --anchored work/anchored/main.anchored.txt \
  --out work/sections.json
# {"ok":true, "sections":12, "fallback":false, "pages":3,
#  "warnings":0, "rejected_candidates":5}

python scripts/build_skeleton.py --sections work/sections.json --case case.json \
  --out-md work/note_skeleton.md --out-json output/paper_card.json
# {"ok":true, "card_fields":7, "section_slots":11, ...}
```

切出 Abstract、s2「1 Introduction」、s3「2 Data and Experimental
Setup」、s4/s5 子节、s6「3 Methods」、s7/s8 子节、s9「4 Results」、
s10 Discussion、s11 Conclusion、s12 References 共12节。
`5 RMSE (pp)` 这种表格行不会冒充标题。保守编号态、中文标题、字母附录和
A.1 子节的独立回归见第5节。

## 2. 先回答显式问题，再填卡片/摘要

示例 `task.md` 的两问为「模型名称及测试主结果」「适用范围与限制」。在
`paper_card.json` 的 `task_answers` 各填一个对象：

```json
{"id":"q1","question":"模型名称及测试主结果？",
 "answer":"SC-GNN：测试RMSE 5.6个百分点；R2 0.91。",
 "status":"answered",
 "anchors":[{"section":"s9","page":2,"lines":[77,81],
   "quote":"SC-GNN attains a test RMSE of 5.6 percentage points and an R2 of 0.91"}]}
```

在最终 Markdown 开头以「问题回答」同序展示。然后填7项卡片字段、一级
章节四槽、4条知识点。无需新增 manifest；没有额外问题时数组为空即可。
本轮样本等价于：2问答、7卡片字段、11章节槽、4知识点。单次写入一个
问题或章节，以免超长输出破坏后续 JSON 结构。

## 3. 精确证据核验

```bash
python scripts/verify_notes.py --anchored work/anchored/main.anchored.txt \
  --sections work/sections.json --notes output/paper_card.json \
  --out output/anchors_report.json
# {"verdict":"pass","errors":0,"warnings":0,
#  "checked":{"anchors":35,"quotes":35,"numbers":74,
#  "fields":7,"task_answers":2,"sections":11,"kps":4}}
```

数值检查保留 `1e-3`、`-0.5`、`68%` 和句末 `42.`。
将第一条 answer 的 page 从2改为3、同时删除 entire limitations 字段，
核验严格为 `fail`，报告：
- `anchor_invalid`：question 的页码不在实际二维窗口；
- `unsourced_number`：该答案的数值不再有有效证据；
- `field_missing`：删除整体字段仍能发现。

将一条短引改成 **确实位于锚定窗口内** 的单词 `SC-GNN`，得到
`pass_with_warnings`，`errors=0`，`quote_short=1`。这不是允许伪引文：
错误 quote 仍会得到 `quote_mismatch` error。完整笔记不应仅因这种短引
格式告警被自动放弃；实质错误则必须修正或保留 partial。

## 4. 渲染、索引与合约结果

```bash
python scripts/render_notes.py --notes output/paper_card.json \
  --sections work/sections.json --verify output/anchors_report.json \
  --out output/notes.md
# {"ok":true,"lines":...,"answers":2,"has_verify":true}

python scripts/build_index.py --notes output/paper_card.json \
  --sections work/sections.json --out output/notes_index.json
# {"ok":true,"fields":7,"terms":4,"task_answers":2,"sections":12,...}

python scripts/make_result.py --case case.json --out output/result.json \
  --extract work/extract_report.json --sections work/sections.json \
  --set notes_markdown=output/notes.md --set paper_card=output/paper_card.json \
  --set anchors_report=output/anchors_report.json --set notes_index=output/notes_index.json --set result="已完成逐题回答与结构化笔记" \
  --verify output/anchors_report.json --index output/notes_index.json --status complete
```

先不带 `--status` 创建 result，返回 `status=partial`；填完全部契约字段、
核验后再次带 `--status complete` 运行，状态提升为 complete，已有契约值和
`pending_fields=[]` 原样保留。缺必要材料或实质 error 未解决时，不强行提升。
最终字段填真实笔记、机读卡片、核验报告、索引与文本结论，不只填路径。

## 5. 扩展回归与适用边界

v4 专注回归 **28/28** 通过：合成标题12；Attention Is All You Need 25；
Deep Residual Learning 21（含真实附录A/B/C）；中文 IMRaD 6；附录
A → A.1 二级编号；主PDF与同名输入输出；骨架、索引、状态；好与坏证据
和短引告警；父节span、真实契约赋值、错误字段拒绝和强制后备路由。
渲染单独验证：答案在卡片之前、31 处证据行、无答案的部分稿也能输出。
另有独立上下文不从现成笔记起步的实际试跑：45锚点、45短引、33数值、
3知识点，核验0 error/0 warning，并包含本示例的两道直接回答。真实公开
论文只用于切分，不冒充平台答案成绩。
机器量化的是「能定位、能回贴」，不自动判断科学合理性、图表像素或
每个转述的语义忠实度。
