#!/usr/bin/env python3
"""可检索笔记索引生成（文献总结与结构化笔记版）。

把核验通过的 note_fields.json 与 sections.json 合成 notes_index.json：
面向「用得上」的机读产物——同领域多篇论文各出一份索引，即可并排比较
字段、检索术语、回链原文。

索引内容：
  * fields：卡片字段 → 状态 + 锚点列表（not_reported/unclear 保留原状）；
  * terms：归一化术语 → {term, aliases, type, definition, anchor}；
  * sections：section id → 标题/页码/行范围；
  * not_reported / conflicts：原样收录，便于横向比较多篇论文的缺口。

退出码：0 = 正常；2 = 参数/IO 错误。仅用标准库。
"""
import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path


def norm_term(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"[-\s_]+", "", s)


def main():
    ap = argparse.ArgumentParser(description="可检索笔记索引生成")
    ap.add_argument("--notes", required=True, help="核验后的 note_fields.json")
    ap.add_argument("--sections", required=True, help="sections.json")
    ap.add_argument("--out", required=True, help="notes_index.json 输出路径")
    args = ap.parse_args()

    for p in (args.notes, args.sections):
        if not Path(p).is_file():
            print(json.dumps({"ok": False, "message": f"找不到 {p}"},
                             ensure_ascii=False))
            return 2
    notes = json.loads(Path(args.notes).read_text(encoding="utf-8"))
    sections_doc = json.loads(Path(args.sections).read_text(encoding="utf-8"))

    fields = {}
    for c in notes.get("card", []):
        fields[c.get("field")] = {
            "status": c.get("status"),
            "value": c.get("value"),
            "anchors": c.get("anchors") or [],
        }
    terms = {}
    for kp in notes.get("knowledge_points", []):
        key = norm_term(kp.get("term"))
        if not key or key in terms:
            continue
        terms[key] = {
            "term": kp.get("term"),
            "aliases": kp.get("aliases") or [],
            "type": kp.get("type"),
            "definition": kp.get("definition"),
            "anchor": kp.get("anchor"),
        }
    sections = {}
    for s in sections_doc.get("sections", []):
        sections[s["id"]] = {
            "title": (f"{s['number']} " if s.get("number") else "") + s["title"],
            "kind": s["kind"],
            "page_start": s["page_start"], "page_end": s["page_end"],
            "line_start": s["line_start"],
            "line_end": s.get("span_line_end") or s["line_end"],
            "heading_line_end": s["line_end"],
        }
    index = {
        "version": 1,
        "paper": notes.get("paper_meta") or {},
        "source": notes.get("source"),
        "task_answers": notes.get("task_answers") or [],
        "fields": fields,
        "terms": terms,
        "sections": sections,
        "not_reported": notes.get("not_reported") or [],
        "conflicts": notes.get("conflicts") or [],
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(index, ensure_ascii=False, indent=2),
                              encoding="utf-8")
    answers = index["task_answers"]
    print(json.dumps({"ok": True, "fields": len(fields), "terms": len(terms),
                      "task_answers": len(answers), "sections": len(sections), "out": args.out},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
