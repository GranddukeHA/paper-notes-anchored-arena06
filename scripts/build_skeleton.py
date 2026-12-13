#!/usr/bin/env python3
"""笔记骨架生成（文献总结与结构化笔记版）。

依据 sections.json 的实际章节结构生成两份配套骨架：

  * note_skeleton.md  —— 供人/模型阅读填写的 Markdown 骨架：
    论文卡片字段表 → 按章节顺序的摘要槽（每节：目的 / 方法与条件 /
    结果与发现 / 结论与承接）→ 知识点清单 → 未报告与冲突清单。
  * note_fields.json  —— 同一骨架的机读版，模型填好后交给
    verify_notes.py 核验、build_index.py 建索引。

设计约束：骨架的章节顺序严格等于 sections.json 的顺序（论文自身论证
顺序），不套用通用模板重排；每个槽位预留 anchors 数组，锚点格式见
references/anchor-format.md；字段填写规则见 references/field-dictionary.md。

退出码：0 = 正常；2 = 参数/IO 错误。仅用标准库。
"""
import argparse
import json
import sys
from pathlib import Path

CARD_FIELDS = [
    ("research_question", "研究问题 / 目标", True),
    ("data_materials", "数据与材料", True),
    ("methods_conditions", "方法与条件（含让结论成立的前提）", True),
    ("key_findings", "主要发现（逐条，含数值）", True),
    ("limitations", "局限与适用范围", True),
    ("contributions", "作者声明的贡献", False),
    ("future_work", "后续工作", False),
]

STATUS_ENUM = ["empty", "filled", "not_reported", "unclear"]

SUMMARY_SLOTS = [
    ("purpose", "本节目的（在全文论证中承担什么）"),
    ("methods_conditions", "方法与条件（数据/设定/前提）"),
    ("results", "结果与发现（数值照抄，不换算）"),
    ("conclusion_transition", "结论与向下一节的承接"),
]

KP_TYPES = ["concept", "term", "abbreviation", "variable", "method",
            "dataset", "metric", "finding"]


def make_card():
    return [{"field": name, "label": label, "required": req,
             "value": None, "status": "empty", "anchors": []}
            for name, label, req in CARD_FIELDS]


def make_section_slots(sections):
    slots = []
    for s in sections:
        if s["kind"] in ("references", "back"):
            continue
        slots.append({
            "section_id": s["id"],
            "title": (f"{s['number']} " if s.get("number") else "") + s["title"],
            "kind": s["kind"],
            "level": s.get("level", 1),
            "page_start": s["page_start"], "page_end": s["page_end"],
            "line_start": s["line_start"], "line_end": s["line_end"],
            "slots": {k: None for k, _ in SUMMARY_SLOTS},
            "anchors": [],
            "status": "empty",
        })
    return slots


def skeleton_md(meta, card, sec_slots):
    lines = []
    lines.append(f"# 结构化阅读笔记：{meta.get('title') or '（待填写：论文标题）'}")
    lines.append("")
    lines.append("> 本骨架由 build_skeleton.py 按论文实际章节生成；槽位顺序与")
    lines.append("> 原文一致，不得重排。每条关键内容须在 anchors 中给出")
    lines.append("> {\"section\": \"sN\", \"page\": n, \"lines\": [a, b],")
    lines.append(">  \"quote\": \"≤25 词原文\"}。填法见 references/field-dictionary.md")
    lines.append("> 与 references/anchor-format.md。")
    lines.append("")
    lines.append("## 1. 论文卡片")
    lines.append("")
    lines.append("| 字段 | 内容 | 状态 | 锚点 |")
    lines.append("|---|---|---|---|")
    for c in card:
        req = "（必填）" if c["required"] else "（可选）"
        lines.append(f"| {c['label']}{req} | 待填写 | empty | 待填写 |")
    lines.append("")
    lines.append("## 2. 章节摘要（按原文顺序）")
    lines.append("")
    for slot in sec_slots:
        lines.append(f"### {slot['section_id']}｜{slot['title']}"
                     f"（p{slot['page_start']}–p{slot['page_end']}，"
                     f"L{slot['line_start']}–L{slot['line_end']}）")
        lines.append("")
        for key, label in SUMMARY_SLOTS:
            lines.append(f"- **{label}**：待填写")
        lines.append("- **锚点**：待填写")
        lines.append("")
    lines.append("## 3. 知识点清单（可检索条目）")
    lines.append("")
    lines.append("逐条记录：term（术语/缩写/变量/方法/数据集/指标）｜"
                 "type（见 field-dictionary.md）｜definition（≤2 句，"
                 "来自原文）｜anchor。同义表述归并到同一条，不重复建条。")
    lines.append("")
    lines.append("## 4. 未报告、无法判断与冲突")
    lines.append("")
    lines.append("- **未报告（not_reported）**：字段字典要求但原文未给出的项，"
                 "逐条列出并说明该空缺影响的结论。")
    lines.append("- **无法判断（unclear）**：原文表述歧义、无法定夺的项。")
    lines.append("- **冲突（conflict）**：原文内部或单位/数值不一致处，"
                 "两处取值与各自锚点都列出，不擅自取舍。")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="按实际章节生成笔记骨架")
    ap.add_argument("--sections", required=True, help="segment_sections.py 输出")
    ap.add_argument("--case", help="可选 case.json（取标题与任务要求）")
    ap.add_argument("--out-md", required=True, help="note_skeleton.md 输出路径")
    ap.add_argument("--out-json", required=True, help="note_fields.json 输出路径")
    args = ap.parse_args()

    sec_path = Path(args.sections)
    if not sec_path.is_file():
        print(json.dumps({"ok": False, "message": f"找不到 {args.sections}"},
                         ensure_ascii=False))
        return 2
    doc = json.loads(sec_path.read_text(encoding="utf-8"))
    sections = doc.get("sections", [])

    meta = {"title": None, "authors": None, "venue_year": None,
            "source_file": doc.get("source")}
    if args.case:
        try:
            case = json.loads(Path(args.case).read_text(encoding="utf-8"))
            meta["title"] = (case.get("paper_title") or case.get("title")
                             or meta["title"])
            meta["case_id"] = case.get("case_id") or case.get("id")
        except (OSError, json.JSONDecodeError):
            pass

    card = make_card()
    sec_slots = make_section_slots(sections)
    notes = {
        "version": 1,
        "source": doc.get("source"),
        "paper_meta": meta,
        "task_answers": [],
        "card": card,
        "section_summaries": sec_slots,
        "knowledge_points": [],
        "not_reported": [],
        "conflicts": [],
        "notes_status": "draft",
        "_anchor_format": {"section": "sN（sections.json 的 id）",
                           "page": "页码（整数）",
                           "lines": "[起始行, 结束行]（锚定文件全局行号）",
                           "quote": "目标≤25个拉丁词原文照抄；>40词/220字符为格式告警"},
    }
    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(json.dumps(notes, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    md = skeleton_md(meta, card, sec_slots)
    Path(args.out_md).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_md).write_text(md, encoding="utf-8")
    print(json.dumps({"ok": True, "card_fields": len(card),
                      "section_slots": len(sec_slots),
                      "out_md": args.out_md, "out_json": args.out_json},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
