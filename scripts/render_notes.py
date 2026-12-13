#!/usr/bin/env python3
"""从 canonical note_fields.json 确定性渲染最终 Markdown（v2）。

Markdown 不再是第二份手工维护的事实来源；每次分片合并后重跑即可生成
可交付中间稿。可附 verify_report.json 记录真实核验状态与输入摘要。

退出码：0 正常；2 IO/JSON 错误。仅用标准库。
"""
import argparse
import html
import json
import sys
from pathlib import Path

CARD_ORDER = ["research_question", "data_materials", "methods_conditions",
              "key_findings", "limitations", "contributions", "future_work"]
LABELS = {
    "research_question": "研究问题",
    "data_materials": "数据与材料",
    "methods_conditions": "方法与条件（含前提）",
    "key_findings": "主要发现",
    "limitations": "局限与适用范围",
    "contributions": "作者声明的贡献",
    "future_work": "后续工作",
}
SLOT_LABELS = {
    "purpose": "本节目的",
    "methods_conditions": "方法与条件",
    "results": "结果与发现",
    "conclusion_transition": "结论与承接",
}
STATUS_LABELS = {"filled": "已填", "not_reported": "原文未报告",
                 "unclear": "原文歧义/无法判断", "answered": "已回答",
                 "skipped": "显式跳过", "empty": "未处理"}
TYPE_LABELS = {"concept": "概念", "term": "术语", "abbreviation": "缩写",
               "variable": "变量", "method": "方法", "dataset": "数据集",
               "metric": "指标", "finding": "发现"}


def esc(text):
    return str(text).replace("|", "\\|").replace("\n", "<br>")


def value_text(value):
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def render_anchor(anchor):
    section = anchor.get("section") or "—"
    page = anchor.get("page")
    line = anchor.get("lines") or []
    loc = section
    if page is not None:
        loc += f" p{page}"
    if isinstance(line, list) and len(line) == 2:
        loc += f" L{line[0]}–L{line[1]}"
    quote = str(anchor.get("quote") or "")
    return f"`{loc}`：“{quote}”" if quote else f"`{loc}`"


def anchor_lines(anchors):
    return [f"  - 证据：{render_anchor(a)}" for a in anchors or [] if isinstance(a, dict)]


def main():
    ap = argparse.ArgumentParser(description="JSON 单一来源渲染 Markdown")
    ap.add_argument("--notes", required=True)
    ap.add_argument("--sections", required=True)
    ap.add_argument("--manifest")
    ap.add_argument("--verify")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    try:
        notes = json.loads(Path(args.notes).read_text(encoding="utf-8"))
        sections_doc = json.loads(Path(args.sections).read_text(encoding="utf-8"))
        manifest = (json.loads(Path(args.manifest).read_text(encoding="utf-8"))
                    if args.manifest else None)
        verify = (json.loads(Path(args.verify).read_text(encoding="utf-8"))
                  if args.verify else None)
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "message": str(exc)}, ensure_ascii=False))
        return 2
    sec_map = {s["id"]: s for s in sections_doc.get("sections", [])}
    meta = notes.get("paper_meta") or {}
    title = meta.get("title") or "（论文标题未在材料中确认）"
    out = [f"# 结构化阅读笔记：{title}", ""]
    if meta.get("authors") or meta.get("venue_year"):
        out.append(f"- 作者：{value_text(meta.get('authors'))}；"
                   f"来源/年份：{value_text(meta.get('venue_year'))}")
    out.append(f"- 笔记版本：v{notes.get('version', 2)}，修订号 {notes.get('revision', 0)}")
    out.append("- 坐标：章节 id 与页码来自 sections.json；L 为锚定全文全局行号；"
               "短引照抄原文。")
    if sections_doc.get("warnings"):
        out.append("- 章节图诊断：" + "；".join(sections_doc["warnings"]))
    out.append("")

    manifest_names = {r.get("id") for r in (manifest or {}).get("requirements", [])
                      if isinstance(r, dict)}
    answers = notes.get("task_answers") or []
    answer_ids = {a.get("id") for a in answers if isinstance(a, dict)}
    missing = sorted(manifest_names - answer_ids)
    out.append("## 1. 任务要求逐项作答")
    out.append("")
    if not answers:
        out.append("- 未单列额外任务问答（若 task.md 含具体问题，此状态不完整）。")
        out.append("")
    for a in answers:
        if not isinstance(a, dict):
            continue
        out.append(f"### {a.get('id', 'q?')}｜{a.get('question') or '（未抄录原问题）'}")
        out.append("")
        out.append(f"- 状态：{STATUS_LABELS.get(a.get('status'), a.get('status'))}")
        out.append(f"- 回答：{value_text(a.get('answer'))}")
        out.extend(anchor_lines(a.get("anchors")))
        out.append("")
    for qid in missing:
        out.append(f"- **{qid}：缺失答案，必须补写。**")
        out.append("")

    out.append("## 2. 论文卡片")
    out.append("")
    card = {c.get("field"): c for c in notes.get("card", []) if isinstance(c, dict)}
    for field in CARD_ORDER:
        c = card.get(field)
        if not c:
            out.append(f"### {LABELS[field]}")
            out.append("")
            out.append("- **缺失必填字段。**" if field in CARD_ORDER[:5] else "- 未提供。")
            out.append("")
            continue
        out.append(f"### {LABELS[field]}")
        out.append("")
        out.append(f"- 状态：{STATUS_LABELS.get(c.get('status'), c.get('status'))}")
        value = c.get("value")
        if field == "key_findings" and isinstance(value, list):
            for i, f in enumerate(value, 1):
                if isinstance(f, dict):
                    out.append(f"- {i}. {f.get('finding', '—')}")
                    out.extend(anchor_lines(f.get("anchors")))
        else:
            out.append(f"- 内容：{value_text(value)}")
            out.extend(anchor_lines(c.get("anchors")))
        out.append("")

    out.append("## 3. 章节摘要（保持论文原文顺序）")
    out.append("")
    for slot in notes.get("section_summaries") or []:
        if not isinstance(slot, dict):
            continue
        sid = slot.get("section_id")
        sec = sec_map.get(sid, {})
        title = slot.get("title") or sec.get("title") or sid
        out.append(f"### {sid}｜{title}")
        out.append("")
        st = slot.get("status")
        if st == "skipped":
            out.append(f"- 显式跳过：{slot.get('skip_reason', '未给理由')}")
            out.append("")
            continue
        if st not in ("filled", "skipped"):
            out.append(f"- 状态：{STATUS_LABELS.get(st, st)}（该槽尚未完成）")
        slots = slot.get("slots") or {}
        for key in ("purpose", "methods_conditions", "results", "conclusion_transition"):
            if key in slots and slots[key]:
                out.append(f"- **{SLOT_LABELS[key]}**：{slots[key]}")
        out.extend(anchor_lines(slot.get("anchors")))
        out.append("")

    out.append("## 4. 知识点清单")
    out.append("")
    if notes.get("knowledge_points"):
        out.append("| 术语 | 类型 | 别名 | 原文定义与定位 |")
        out.append("|---|---|---|---|")
        for kp in notes["knowledge_points"]:
            anchors = kp.get("anchors") or ([kp.get("anchor")] if kp.get("anchor") else [])
            evidence = "<br>".join(render_anchor(a) for a in anchors if isinstance(a, dict))
            out.append(f"| {esc(kp.get('term', '—'))} | "
                       f"{TYPE_LABELS.get(kp.get('type'), kp.get('type', '—'))} | "
                       f"{esc('、'.join(kp.get('aliases') or []) or '—')} | "
                       f"{esc(kp.get('definition', '—'))}<br>{evidence} |")
        out.append("")
    else:
        out.append("未建立额外知识点条目（章节短编码不影响卡片与答案的证据核验）。")
        out.append("")

    out.append("## 5. 未报告、无法判断与冲突")
    out.append("")
    if not notes.get("not_reported") and not notes.get("conflicts"):
        out.append("未发现需要单列的材料缺口或冲突；此结论以本次阅读范围为限。")
        out.append("")
    for g in notes.get("not_reported") or []:
        if isinstance(g, dict):
            out.append(f"- **未报告｜{g.get('field') or g.get('id') or '未命名项'}**："
                       f"{g.get('note', '—')} 影响：{g.get('impact', '—')}")
        else:
            out.append(f"- 未报告：{g}")
    for g in notes.get("conflicts") or []:
        out.append(f"- 冲突：{value_text(g)}")
        if isinstance(g, dict):
            out.extend(anchor_lines(g.get("anchors")))
    out.append("")

    out.append("## 6. 机器核验与边界")
    out.append("")
    if verify:
        out.append(f"- 核验结论：`{verify.get('verdict')}`；"
                   f"error={verify.get('errors')}，warning={verify.get('warnings')}。")
        out.append(f"- 实际检查：{json.dumps(verify.get('checked') or {}, ensure_ascii=False)}")
        digest = (verify.get("input_digests") or {})
        out.append(f"- 被核验 JSON SHA256：`{digest.get('notes_sha256')}`；"
                   f"修订号：{digest.get('notes_revision')}。")
        if verify.get("issues"):
            out.append("- 未清零事项（不得称为完全通过）：")
            for issue in verify["issues"][:50]:
                out.append(f"  - `{issue.get('severity')}` {issue.get('item')}："
                           f"{issue.get('detail')}")
    else:
        out.append("- 尚无 verify_report.json；不得把本稿描述为已完成机器核验。")
    out.append("- 机器核验检查锚点、短引、数值与覆盖，不等同于语义蕴含或图表像素判读；"
               "异常情况见第 5 节及上方章节诊断。")
    out.append("")
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out), encoding="utf-8")
    print(json.dumps({"ok": True, "out": args.out, "lines": len(out),
                      "answers": len(answers), "has_verify": verify is not None},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
