#!/usr/bin/env python3
"""result.json 脚手架与合并工具（文献总结与结构化笔记版）。

读取 /input/case.json，提取 case_id 与 output_contract 的全部字段，
生成（或合并更新）/app/output/result.json：
  - 保留 output_contract 的每一个原始字段名（未填的置 null 并列入
    pending_fields）；
  - 附加 status / sources / uncertainty / changes 等诚实性字段；
  - 可选并入 extract / segment / verify / index 的报告摘要。

重复执行不覆盖已填入的非空值，支持「先落盘部分结果再增量完善」。
status 只能取 complete / partial / blocked，必须与证据相符。
退出码：0 = 正常；1 = case.json 不可读。仅用标准库。
"""
import argparse
import json
import sys
from pathlib import Path

META_DEFAULTS = {
    "status": "partial",
    "sources": [],
    "uncertainty": [],
    "changes": [],
}


def load_json(path, default=None):
    if not path:
        return default
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def contract_fields(case):
    contract = case.get("output_contract") or case.get("outputContract") or {}
    if isinstance(contract, dict):
        return list(contract.keys())
    if isinstance(contract, list):
        names = []
        for item in contract:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and "name" in item:
                names.append(item["name"])
        return names
    return []


def main():
    ap = argparse.ArgumentParser(description="result.json 脚手架与合并")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out", default="/app/output/result.json")
    ap.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE",
                    help="把契约字段映射为真实产物路径或直接答案，可重复")
    ap.add_argument("--status", choices=["complete", "partial", "blocked"],
                    help="显式提升/降级状态，默认保留既有 status")
    ap.add_argument("--extract", help="extract_report.json")
    ap.add_argument("--sections", help="sections.json")
    ap.add_argument("--verify", help="verify_report.json")
    ap.add_argument("--index", help="notes_index.json")
    args = ap.parse_args()

    case = load_json(args.case)
    if case is None:
        print(json.dumps({"ok": False, "message": f"无法读取 {args.case}"},
                         ensure_ascii=False))
        return 1
    case_id = case.get("case_id") or case.get("id") or "unknown"
    fields = contract_fields(case)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_json(out_path, default={}) or {}

    result = dict(existing)
    result["case_id"] = case_id
    for assignment in args.set:
        if "=" not in assignment:
            print(json.dumps({"ok": False, "message": f"--set 应为 FIELD=VALUE：{assignment}"},
                             ensure_ascii=False))
            return 1
        key, value = assignment.split("=", 1)
        if key not in fields:
            print(json.dumps({"ok": False, "message": f"{key} 不在 output_contract 中"},
                             ensure_ascii=False))
            return 1
        result[key] = value
    for key in fields:
        result.setdefault(key, None)
    for key, val in META_DEFAULTS.items():
        result.setdefault(key, val)
    if args.status:
        result["status"] = args.status

    evidence = dict(existing.get("evidence") or {})
    extract = load_json(args.extract)
    if extract:
        evidence["extract"] = {"summary": extract.get("summary")}
    sections = load_json(args.sections)
    if sections:
        evidence["sections"] = {
            "heading_count": sections.get("heading_count"),
            "fallback": sections.get("fallback"),
            "total_pages": sections.get("total_pages"),
            "warnings": sections.get("warnings")}
    verify = load_json(args.verify)
    if verify:
        evidence["verify"] = {"verdict": verify.get("verdict"),
                              "errors": verify.get("errors"),
                              "warnings": verify.get("warnings"),
                              "counts_by_kind": verify.get("counts_by_kind"),
                              "checked": verify.get("checked")}
    index = load_json(args.index)
    if index:
        evidence["index"] = {"fields": len(index.get("fields") or {}),
                             "terms": len(index.get("terms") or {})}
    if evidence:
        result["evidence"] = evidence

    pending = [k for k in fields if result.get(k) is None or result.get(k) == ""
               or result.get(k) == [] or result.get(k) == {}]
    result["pending_fields"] = pending
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(json.dumps({"ok": True, "case_id": case_id, "contract_fields": fields,
                      "pending_fields": pending, "out": str(out_path)},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
