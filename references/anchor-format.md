# 锚点格式与引文规则

锚点让每条关键笔记可以回到原文核验。坐标系由脚本统一生成：
`page` = 锚定文本中 `[[page N]]` 的页号；`lines` = 锚定文件的
1-based 全局行号；`section` = sections.json 中的章节 id（s1、s2…）。
不要用 PDF 阅读器页码或自己的行号——核验只认上述坐标。

## 锚点对象

```json
{"section": "s9", "page": 2, "lines": [77, 78],
 "quote": "SC-GNN attains a test RMSE of 5.6 percentage points and an R2 of 0.91"}
```

- `section`：优先填写；quote 与数值先在该节（含下级小节）窗口内匹配。
- `page`：填写后与 section/lines 取交集；错页不能靠全节搜索补救。
- `lines`：精确到支撑句所在行范围；单独使用（不给 section）时以此为
  窗口；给定 section + lines 后必须在该节范围内核验。行号从锚定文本
  数出，不要凭估算填写。错误或越界坐标是实质 error，不能换大窗口掩盖。
  一个字段多个论断的各锚点窗口要共同支撑全部数值，不能给无关数值背书。
- `quote`：**照抄原文**的短片段，目标优选 ≤25 个拉丁词；超过 40 词或约
  220 个非空白字符会标格式 warning，不能由此声称强制 25 词机器上限。
  选择能唯一定位该论断的最短片段，优先包含关键数值的句子。允许跨行（换行会被
  归一化），不允许翻译、改写、拼接两处原文。

## 粒度匹配原则

- 论断强度决定锚点精度：主结果数值 → 句级（lines + quote）；
  方法设定 → 句级；背景性转述 → 节级（仅 section + quote）也接受。
- 一个字段多条支撑 → anchors 数组逐条列出，不合并成一个"大锚点"。
- 图表中的数值：quote 取自正文对该图表的引用句，锚点行范围指向该句；
  在笔记中注明"数值见表 N"（表 N 的引用标记豁免数值落地检查）。

## 常见错误（verify 会检出）

| 错误 | 核验表现 | 处置 |
|---|---|---|
| 凭记忆写 quote（近义改写） | `quote_mismatch`（匹配度低于 0.85） | 回原文照抄 |
| quote 与锚点页码不符 | `anchor_invalid` 或 `quote_mismatch` | 修正 page/lines，不回退全节 |
| 编造 section id / 坏行号 / 跨节窗口 | `anchor_invalid`（error） | 只用 sections.json 与锚定全文的实际坐标 |
| 只给笼统出处（"见第 3 节"无 quote） | `quote_missing`（error） | 补短引 |
| 极短公式/缩写短引或换行近似 | `quote_short` / `quote_near_match`（warning） | 优先扩为上下文；保留告警说明但不拖垮整篇 |
