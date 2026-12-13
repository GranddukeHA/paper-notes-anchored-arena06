#!/usr/bin/env python3
"""材料文本提取与页锚定（文献总结与结构化笔记版）。

把输入论文（PDF / TXT / MD）转成带页标记的锚定全文，供章节切分、骨架生成
与锚点核验使用。PDF 提取顺序：pdftotext → pypdf / PyPDF2；均不可用时如实
标记，不凭文件名或常识猜测内容。

锚定文本格式（写入 <outdir>/<原名>.anchored.txt）：

    [[page 1]]
    <第 1 页文本行……>
    [[page 2]]
    <第 2 页文本行……>

行号是锚定文件的 1-based 全局行号（含 [[page N]] 行本身），由
segment_sections.py 计算并写入 sections.json，后续所有锚点共用同一坐标系。

退出码：0 = 至少一个材料提取成功；1 = 全部材料失败；2 = 参数/IO 错误。
仅用标准库；不修改输入文件。
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

PAGE_MARK = "[[page {n}]]"
SCAN_CHARS_PER_PAGE = 100  # 每页非空白字符低于此值视为疑似扫描件


def probe_pdftotext():
    return shutil.which("pdftotext")


def probe_pypdf():
    import importlib.util
    for mod in ("pypdf", "PyPDF2"):
        try:
            if importlib.util.find_spec(mod):
                return mod
        except (ImportError, ValueError):
            continue
    return None


def extract_pdf_pdftotext(path, layout=False):
    cmd = ["pdftotext", "-enc", "UTF-8"]
    if layout:
        cmd.append("-layout")
    cmd += [str(path), "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, "tool_error", f"pdftotext 运行失败: {exc}"
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        low = err.lower()
        if "password" in low or "encrypt" in low:
            return None, "encrypted", err
        return None, "tool_error", err or f"pdftotext 退出码 {proc.returncode}"
    return proc.stdout, "ok", err


def extract_pdf_pypdf(path, modname):
    try:
        if modname == "pypdf":
            from pypdf import PdfReader
        else:
            from PyPDF2 import PdfReader
        reader = PdfReader(str(path))
        if getattr(reader, "is_encrypted", False):
            try:
                reader.decrypt("")
            except Exception:
                return None, "encrypted", "pypdf: 文档加密且空口令不可解"
        pages = []
        for page in reader.pages:
            try:
                pages.append(page.extract_text() or "")
            except Exception:
                pages.append("")
        return "\f".join(pages), "ok", ""
    except Exception as exc:  # 第三方库异常类型不一，统一归纳
        msg = str(exc)
        low = msg.lower()
        if "password" in low or "encrypt" in low:
            return None, "encrypted", msg
        return None, "tool_error", msg


def read_text_file(path):
    data = Path(path).read_bytes()
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8(replace)"


def split_pages(raw):
    parts = raw.split("\f")
    while parts and not parts[-1].strip():
        parts.pop()
    return parts if parts else [""]


def anchor_pages(pages):
    lines = []
    for i, pg in enumerate(pages, 1):
        lines.append(PAGE_MARK.format(n=i))
        lines.extend(pg.splitlines())
    return "\n".join(lines) + "\n"


def process_one(src, outdir, layout=False, output_name=None):
    """处理单个材料，返回记录 dict（写盘成功时含 output 字段）。
    同名异内容输入由 main 传入基于源文件摘要的唯一 output_name。"""
    rec = {"input": str(src), "tool": None, "status": None,
           "pages": 0, "chars": 0, "non_ws_chars": 0, "warnings": []}
    src = Path(src)
    if not src.is_file():
        rec.update(status="unreadable", warnings=["文件不存在或不可读"])
        return rec
    suffix = src.suffix.lower()
    raw, enc = None, None
    if suffix == ".pdf":
        attempts = []
        raw, st = None, "tool_unavailable"
        tool = probe_pdftotext()
        if tool:
            raw, st, err = extract_pdf_pdftotext(src, layout=layout)
            rec["tool"] = "pdftotext" + (" -layout" if layout else "")
            attempts.append({"tool": rec["tool"], "status": st, "error": err})
            if st != "ok":
                rec["warnings"].append(f"pdftotext 失败：{err}；尝试 pypdf 降级")
        if st != "ok":
            mod = probe_pypdf()
            if mod:
                raw, st, err = extract_pdf_pypdf(src, mod)
                rec["tool"] = mod
                attempts.append({"tool": mod, "status": st, "error": err})
                if st != "ok":
                    rec["warnings"].append(f"{mod} 失败：{err}")
            elif not tool:
                rec["warnings"].append("未找到 pdftotext 与 pypdf/PyPDF2；该 PDF 未能读取")
        rec["extraction_attempts"] = attempts
        if st != "ok":
            rec.update(status=st)
            return rec
        # 合同要求不能凭空假定文件内容：保留原 PDF 的 SHA256 与后端。
        rec["source_sha256"] = hashlib.sha256(src.read_bytes()).hexdigest()
    elif suffix in (".txt", ".md", ".markdown", ".tex"):
        try:
            raw, enc = read_text_file(src)
        except OSError as exc:
            rec.update(status="unreadable", warnings=[str(exc)])
            return rec
        rec["tool"] = f"direct-read({enc})"
    else:
        rec.update(status="unsupported_type",
                   warnings=[f"暂不支持的类型 {suffix}；请先用合适工具转成文本或 PDF"])
        return rec

    pages = split_pages(raw)
    anchored = anchor_pages(pages)
    non_ws = len(re.sub(r"\s", "", raw))
    rec["pages"] = len(pages)
    rec["chars"] = len(raw)
    rec["non_ws_chars"] = non_ws
    coverage = []
    for i, pg in enumerate(pages, 1):
        n = len(re.sub(r"\s", "", pg))
        coverage.append({"page": i, "non_ws_chars": n,
                         "low_text": n < SCAN_CHARS_PER_PAGE})
    rec["page_coverage"] = coverage
    low_text_pages = [str(x["page"]) for x in coverage if x["low_text"]]
    if low_text_pages and non_ws:
        rec["warnings"].append(
            "低文本页：" + ",".join(low_text_pages) + "；这些页可能为扫描图、"
            "图表或图片页，涉及其内容须做针对性渲染/OCR，不能只做全篇平均")
    if len(pages) == 1 and suffix != ".pdf":
        rec["warnings"].append("纯文本无页码：锚点粒度为行/章节，page 恒为 1")
    if non_ws == 0:
        rec["status"] = "empty_text_layer"
        rec["warnings"].append("未提取到任何文本：疑似扫描件或图片型文档，"
                               "应改用 OCR 路径或列入缺口")
        return rec
    if len(pages) >= 1 and non_ws / len(pages) < SCAN_CHARS_PER_PAGE:
        rec["warnings"].append(
            f"平均每页非空白字符 {non_ws // len(pages)} < {SCAN_CHARS_PER_PAGE}："
            "部分页面疑似扫描件/图片页，相关页结论需标注提取不充分")
    out_path = Path(outdir) / (output_name or (src.stem + ".anchored.txt"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(anchored, encoding="utf-8")
    rec["output"] = str(out_path)
    rec["status"] = "ok"
    return rec


def main():
    ap = argparse.ArgumentParser(description="材料文本提取与页锚定")
    ap.add_argument("--input", nargs="+", required=True, help="PDF/TXT/MD 材料路径")
    ap.add_argument("--outdir", required=True, help="锚定文本输出目录")
    ap.add_argument("--report", required=True, help="extract_report.json 输出路径")
    ap.add_argument("--layout", action="store_true",
                    help="pdftotext 加 -layout（单栏/版式敏感时；双栏论文建议关闭）")
    args = ap.parse_args()

    from collections import Counter
    stem_counts = Counter(Path(src).stem for src in args.input)
    records = []
    for src in args.input:
        output_name = None
        if stem_counts[Path(src).stem] > 1:
            # 非冲突输入沿用既有文件名；同名文件加内容摘要，确定性区分
            # a/paper.pdf 与 b/paper.pdf，且不暴露作者机器目录。
            try:
                digest = hashlib.sha256(Path(src).read_bytes()).hexdigest()[:12]
                output_name = f"{Path(src).stem}.{digest}.anchored.txt"
            except OSError:
                output_name = None
        rec = process_one(src, args.outdir, layout=args.layout,
                          output_name=output_name)
        if stem_counts[Path(src).stem] > 1:
            rec["warnings"].append("输入存在同名材料：已按内容摘要生成唯一锚定文件名")
        records.append(rec)

    ok = sum(1 for r in records if r["status"] == "ok")
    summary = {"total": len(records), "ok": ok,
               "failed": len(records) - ok,
               "needs_gap_listing": [r["input"] for r in records
                                     if r["status"] != "ok"]}
    report = {"summary": summary, "files": records}
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if ok >= 1 else 1


if __name__ == "__main__":
    sys.exit(main())
