#!/usr/bin/env python3
"""保守的论文章节切分与统一锚点坐标系（v3）。

锚定全文由 extract_text.py 生成：page = [[page N]]，line = 文件全局
1-based 行号。编号标题支持同行与编号独占行两种形态；附录支持 A./B./A.1。

与 v1 的关键差别：候选不是「短行即标题」。数字候选必须通过编号状态
（父节存在、同父顺序、至多一个待补缺号、拒绝重复）；标题需非公式、非
脚注/长句、后接正文；普通正文不启用无编号全大写/任意 Title Case
标题。References 之后仅接受显式附录及保守的后置小节，双栏乱序保持
行号单调并记录诊断，不重排。

退出码：0 = 正常（含 fallback）；2 = 参数/IO 错误。仅用标准库。
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

PAGE_RE = re.compile(r"^\[\[page (\d+)\]\]\s*$")
NUM_INLINE_RE = re.compile(
    r"^\s{0,3}(\d{1,2}(?:\.\d{1,2}){0,3})[.)]?\s+"
    r"([A-Z\u4e00-\u9fff][^\n]{1,110}?)\s*$")
BARE_NUM_RE = re.compile(r"^\s{0,3}(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s*$")
ROMAN_RE = re.compile(
    r"^\s{0,3}(I{1,3}|IV|V|VI{0,3}|IX|X|XI{0,2})[.)]\s+"
    r"([A-Z][^\n]{2,100}?)\s*$")
APPENDIX_RE = re.compile(r"^\s{0,3}([A-Z])[.)]\s+([A-Z][^\n]{1,100}?)\s*$")
APPENDIX_SUB_RE = re.compile(
    r"^\s{0,3}([A-Z](?:\.\d{1,2}){1,3})[.)]?\s+"
    r"([A-Z][^\n]{1,100}?)\s*$")
MATH_RE = re.compile(
    r"(?:^|\b)[A-Za-z]{1,3}\s*\(|[=+*/∞√∑∏∈≈≠≤≥]|\bO\s*\(|"
    r"\bQK\b|<EOS>|<pad>|\d\s*[·×x]\s*\d", re.I)

KEYWORD_KIND = [
    (r"^abstract$", "abstract", "front"),
    (r"^summary$", "abstract", "front"),
    (r"^摘要$", "abstract", "front"),
    (r"^introduction$", "introduction", "body"),
    (r"^引言$", "introduction", "body"),
    (r"^background( and related work)?$", "background", "body"),
    (r"^related work$", "related_work", "body"),
    (r"^preliminaries$", "preliminaries", "body"),
    (r"^(materials and )?methods?$", "methods", "body"),
    (r"^methodology$", "methods", "body"),
    (r"^方法(学)?$", "methods", "body"),
    (r"^(experimental (setup|section)|experiments)$", "experiments", "body"),
    (r"^(data|dataset(s)?|materials)( and (data|methods))?$", "data", "body"),
    (r"^results?( and discussion)?$", "results", "body"),
    (r"^结果(与讨论)?$", "results", "body"),
    (r"^discussion$", "discussion", "body"),
    (r"^讨论$", "discussion", "body"),
    (r"^conclusions?$", "conclusion", "body"),
    (r"^结论$", "conclusion", "body"),
    (r"^acknowledg?e?ments?$", "acknowledgments", "back"),
    (r"^致谢$", "acknowledgments", "back"),
    (r"^(references|bibliography)$", "references", "references"),
    (r"^参考文献$", "references", "references"),
    (r"^appendix( [a-z])?$", "appendix", "back"),
    (r"^supplementary (materials?|information)$", "supplementary", "back"),
]
KEYWORD_RES = [(re.compile(p, re.IGNORECASE), name, kind)
               for p, name, kind in KEYWORD_KIND]
MAX_TITLE_WORDS = 12
PAIR_LOOKAHEAD = 24
BAD_TITLE_END = {"a", "an", "the", "of", "and", "or", "with", "to", "for",
                 "in", "on", "by", "we", "our", "our,", "their", "its"}
PROSE_START_RE = re.compile(r"^[A-Z\u4e00-\u9fff(“‘\[]")
TITLE_LOWER_OK = {"a", "an", "the", "of", "and", "or", "with", "to", "for",
                  "in", "on", "by", "vs", "via", "our", "from", "as", "at"}


def keyword_classify(title):
    s = re.sub(r"^(?:\d+(?:\.\d+)*[.)]?\s+)", "", title.strip().strip("* "))
    for rx, name, kind in KEYWORD_RES:
        if rx.match(s):
            return name, kind
    return None, None


def next_nonempty(lines, idx, limit=4):
    for j in range(idx + 1, min(idx + 1 + limit, len(lines))):
        s = lines[j].strip()
        if s and not PAGE_RE.match(lines[j]):
            return j, s
    return None, ""


def following_prose(lines, idx):
    """标题后应是正文起句（大写长句），不接受表格行/公式鱼贯。"""
    _, s = next_nonempty(lines, idx, 5)
    if len(s) < 45 or not PROSE_START_RE.match(s):
        return False
    if re.match(r"^(table|figure|fig\.|algorithm)\s*\d+", s, re.I):
        return False
    # 正文起句可合法包含 80/10/10、x+y 等实验数值；只在候选标题中
    # 使用 MATH_RE，不把正文含公式/斜杠误当成非正文。
    cjk_count = len(re.findall(r"[一-鿿]", s))
    if cjk_count:
        # 中文引言/方法/结果/结论后应是完整段落，而非表格短标签。
        return cjk_count >= 28
    words = re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)?", s)
    return len(words) >= 7


def formula_or_label(text):
    s = text.strip()
    if MATH_RE.search(s):
        return True
    if re.fullmatch(r"[A-Z0-9 .+%=_()\-/]{1,28}", s):
        return True
    if re.match(r"^(iter\.|params|# params|std|error \(%\)|EN-[A-Z]{2})$",
                s, re.I):
        return True
    letters = [c for c in s if c.isalpha()]
    if len(letters) <= 1:
        return True
    return False


def sentence_like(text):
    s = text.strip()
    if re.search(r"\be\.g\.|\bi\.e\.|\bFig\.|\bEq\.", s, re.I):
        return True
    if re.search(r"\d+\.\d+|%", s, re.I):
        return True
    if s.endswith((";", ":", "，", "。")):
        return True
    words = s.split()
    if len(words) > MAX_TITLE_WORDS:
        return True
    if len(words) >= 7 and "." in s:
        return True
    return False


def title_case_ok(text):
    words = re.findall(r"[A-Za-z\u4e00-\u9fff][\w'\-]*", text)
    if len(words) < 2:
        return False
    for i, w in enumerate(words):
        if i and w.lower() in TITLE_LOWER_OK:
            continue
        if w[0].isalpha() and not w[0].isupper() and not re.search(
                r"[一-鿿]", w):
            return False
    return True


def plausible_title(text, numbered=False, back=False):
    s = text.strip()
    if not s or s.endswith("."):
        return False
    back_caps = bool(back and len(s) <= 32 and s.upper() == s
                     and any(c.isalpha() for c in s) and len(s.split()) >= 2)
    if len(s.split()) > MAX_TITLE_WORDS or (formula_or_label(s) and not back_caps):
        return False
    if re.match(r"^(figure|table|fig\.|eq\.|equation|step|abstract\s*\d)\b",
                s, re.I):
        return False
    if sentence_like(s):
        return False
    if not re.search(r"[A-Za-z\u4e00-\u9fff]", s):
        return False
    if s.split()[-1].lower() in BAD_TITLE_END:
        return False
    if numbered and ", also " in s.lower():
        return False
    if back and not title_case_ok(s):
        return False
    return True


class Sectioner:
    def __init__(self, lines):
        self.lines = lines
        self.headings = []
        self.rejected = []
        self.used_numbers = set()
        self.number_blocks = []
        self.seen_references = False
        self.appendix = False
        self.active_letter_appendix = None
        self.non_monotonic = []
        self.parent_uncertain = False
        self.unnumbered_back_seen = False
        self.consumed = set()

    def reject(self, line, family, title, reason):
        self.rejected.append({"line": line, "family": family,
                              "title": title, "reason": reason})

    def number_key(self, number):
        return tuple(int(x) for x in number.split("."))

    def validate_number(self, number):
        """返回 (ok, reason, non_monotonic)。同一父节允许一个前跳缺号，
        缺号可在后文补回；编号轨迹不用于重排文本。"""
        key = self.number_key(number)
        reason = "numbering_state"
        if number in self.used_numbers:
            return False, "duplicate_number", False
        blocks = self.number_blocks
        if len(key) == 1:
            n = key[0]
            if n < 1:
                return False, "zero_or_score", False
            last_top = max((b[0] for b in blocks if len(b) == 1), default=0)
            tops = {b[0] for b in blocks if len(b) == 1}
            if n == 1 and not tops:
                return True, "ok", False
            if n == last_top + 1:
                return True, "ok", False
            nonmono = (n in tops and n != last_top)
            if nonmono:
                return False, "duplicate_top_level", True
            return False, f"unexpected_top_level_{n}_after_{last_top}", False
        parent, n = key[:-1], key[-1]
        if parent not in blocks:
            return False, "orphan_parent_" + ".".join(map(str, parent)), False
        siblings = [b[-1] for b in blocks if b[:-1] == parent and len(b) == len(key)]
        if not siblings:
            return (n == 1), "first_child_expected_1", False
        hi = max(siblings)
        if n == hi + 1:
            return True, "ok", False
        if n == hi + 2 and len(set(siblings)) == len(siblings):
            # 例如 3.1 → 3.3：可有且仅有一个待补的 3.2
            return True, "forward_gap", True
        if n == hi - 1 or (n < hi and n >= 1):
            return True, "out_of_order_gap_fill", True
        return False, "unexpected_child_" + str(n) + "_after_" + str(hi), False

    def append_heading(self, line, title_line, number, title, level,
                       keyword, kind, family, nonmono=False):
        heading = {"line": line, "title_line": title_line or line,
                   "level": min(level, 4), "number": number,
                   "title": title.strip(), "keyword": keyword,
                   "kind": kind, "family": family}
        self.headings.append(heading)
        heading_id = len(self.headings)
        self.consumed.add(line)
        self.consumed.add(heading["title_line"])
        if number and re.match(r"^\d+(?:\.\d+)*$", number):
            key = self.number_key(number)
            self.used_numbers.add(number)
            self.number_blocks.append(key)
            if nonmono:
                msg = f"L{line} {number} {title.strip()}"
                self.non_monotonic.append(msg)
        if keyword == "references":
            self.seen_references = True
        if kind == "back" and (number and re.fullmatch(r"[A-Z]", number)):
            self.appendix = True
        return heading_id

    def numbered_ok(self, number, title, idx, family):
        if self.seen_references:
            self.reject(idx + 1, family, title, "numbered_after_references")
            return None
        if sentence_like(title) or formula_or_label(title):
            self.reject(idx + 1, family, title, "sentence_or_formula_title")
            return None
        ok, reason, nonmono = self.validate_number(number)
        if not ok:
            self.reject(idx + 1, family, title, reason)
            return None
        # 标题若续接小写从句，通常是脚注，而不是独立标题。
        j, follow = next_nonempty(self.lines, idx, 4)
        if follow and follow[0].islower() and len(follow.split()) >= 4:
            self.reject(idx + 1, family, title, "lowercase_continuation")
            return None
        return nonmono

    def run(self):
        # 第一遍：同行编号标题。
        for i, raw in enumerate(self.lines):
            if i + 1 in self.consumed or self.seen_references:
                continue
            m = NUM_INLINE_RE.match(raw)
            if not m:
                continue
            number, title = m.group(1).rstrip("."), m.group(2).strip()
            if not plausible_title(title, numbered=True):
                self.reject(i + 1, "numeric_inline", title, "implausible_title")
                continue
            nonmono = self.numbered_ok(number, title, i, "numeric_inline")
            if nonmono is None:
                continue
            kw, kind = keyword_classify(title)
            self.append_heading(i + 1, i + 1, number, title,
                                number.count(".") + 1, kw, kind or "body",
                                "numeric_inline", nonmono)

        # 第二遍：编号独占行。选择窗口内第一个结构合格的标题而非首个
        # 非空表格单元；编号状态保持候选不通过不推进。
        for i, raw in enumerate(self.lines):
            if i + 1 in self.consumed or self.seen_references:
                continue
            m = BARE_NUM_RE.match(raw)
            if not m:
                continue
            number = m.group(1).rstrip(".")
            if number in self.used_numbers:
                continue
            for j in range(i + 1, min(i + 1 + PAIR_LOOKAHEAD, len(self.lines))):
                if j + 1 in self.consumed:
                    break
                s = self.lines[j].strip()
                if not s or PAGE_RE.match(self.lines[j]):
                    continue
                if BARE_NUM_RE.match(self.lines[j]) or NUM_INLINE_RE.match(self.lines[j]):
                    break
                if not plausible_title(s, numbered=True):
                    continue
                if len(s.split()) < 2 and s[0].islower() and not keyword_classify(s)[0]:
                    # 图内的 model、residual-110 等小写孤立标签不是标题；
                    # 大写的 Attention、Training 等真实单字小节保留。
                    continue
                # 一般标题离编号很近；宽窗口只留给跨表格的 Pair，必须
                # 后接正文，避免恢复出图注或脚注。
                _, after_title = next_nonempty(self.lines, j, 4)
                if after_title != number + ".1" and not following_prose(self.lines, j):
                    # 真标题后有正文起句，或直接接下级小节编号；表格数据、
                    # 图内标签和公式不接正文者一律拒绝，包括紧随编号的 Pair。
                    self.reject(j + 1, "numeric_pair", s, "no_following_prose")
                    continue
                if j > i + 1 and following_prose(self.lines, i) and j - i <= 2:
                    # 编号后已直接接正文，不能跨段再拼一个短语。
                    break
                nonmono = self.numbered_ok(number, s, j, "numeric_pair")
                if nonmono is None:
                    # 有效编号遇到坏标题后继续找；无效编号不会通过，
                    # 但保留窗口搜索以便后面关键词独立识别。
                    continue
                kw, kind = keyword_classify(s)
                self.append_heading(i + 1, j + 1, number, s,
                                    number.count(".") + 1, kw, kind or "body",
                                    "numeric_pair", nonmono)
                break

        # 第三遍：关键词、罗马编号、附录与后置标题。正文中的普通 CAPS /
        # Title Case 不再放行；真实摘要与常见 IMRaD 标题要求后接正文。
        seen_unnumbered = set()
        for i, raw in enumerate(self.lines):
            if i + 1 in self.consumed:
                continue
            s = raw.strip()
            if not s or PAGE_RE.match(raw):
                continue
            m = ROMAN_RE.match(raw)
            if m and plausible_title(m.group(2), back=self.seen_references):
                title = m.group(2).strip()
                kw, kind = keyword_classify(title)
                self.append_heading(i + 1, i + 1, m.group(1), title, 1,
                                    kw, kind or ("back" if self.seen_references else "body"),
                                    "roman_numbered")
                continue
            if self.seen_references:
                ms = APPENDIX_SUB_RE.match(raw)
                if (ms and self.active_letter_appendix
                        and ms.group(1).startswith(self.active_letter_appendix + ".")
                        and plausible_title(ms.group(2), back=True)):
                    number = ms.group(1)
                    self.append_heading(i + 1, i + 1, number, ms.group(2).strip(),
                                        number.count(".") + 1, "appendix", "back",
                                        "numbered_appendix_subsection")
                    continue
                m = APPENDIX_RE.match(raw)
                if m and plausible_title(m.group(2), back=True):
                    self.append_heading(i + 1, i + 1, m.group(1), m.group(2).strip(),
                                        1, "appendix", "back", "letter_appendix")
                    self.active_letter_appendix = m.group(1)
                    continue
            kw, kind = keyword_classify(s)
            if kw:
                if kw in seen_unnumbered and kind == "body":
                    self.reject(i + 1, "keyword", s, "duplicate_unnumbered_keyword")
                    continue
                prose_exempt = kw in ("abstract", "references", "appendix", "supplementary")
                if not prose_exempt and not following_prose(self.lines, i):
                    self.reject(i + 1, "keyword", s, "no_following_prose")
                    continue
                if kw == "abstract" or i > 0:
                    seen_unnumbered.add(kw)
                    self.append_heading(i + 1, i + 1, None, s.strip("* "), 1,
                                        kw, kind, "keyword")
                    continue
            if self.seen_references and plausible_title(s, back=True):
                if not title_case_ok(s):
                    continue
                is_caps = len(s) <= 32 and s.upper() == s and any(c.isalpha() for c in s)
                if self.unnumbered_back_seen and not self.appendix:
                    # 后附独立图注常反复出现 Input-Input Layer5 等图内文本；
                    # 没有显式附录编号时，只保守接受一个后置总标题。
                    continue
                if is_caps:
                    # VGG-16/19 类模型表行不能冒充附录标题。
                    if re.match(r"^(VGG|ResNet|AlexNet|GoogLeNet)\b", s, re.I):
                        continue
                    if not following_prose(self.lines, i):
                        continue
                    level = 2 if self.appendix else 1
                else:
                    # Attention Visualizations 后可直接接图注；其他 title case
                    # 则要求正文。多行参考文献条目不满足此短标题结构。
                    _, nxt = next_nonempty(self.lines, i, 3)
                    figure_next = bool(re.match(r"^Figure\s+\d+[:.]", nxt))
                    if not figure_next and not following_prose(self.lines, i):
                        continue
                    level = 1
                if self.appendix and not is_caps:
                    level = 2
                self.append_heading(i + 1, i + 1, None, s, level, "appendix",
                                    "back", "unnumbered_back")
                self.unnumbered_back_seen = True
                if level == 2:
                    self.parent_uncertain = True
                continue
            # 常规正文的任意 CAPS 行全部记录为拒识；已知关键词已在上文处理。
            if re.fullmatch(r"[A-Z][A-Z0-9 &/\-()]{2,70}", s):
                self.reject(i + 1, "caps", s, "generic_caps_disabled_in_body")

        self.headings.sort(key=lambda h: h["line"])
        deduped = []
        for h in self.headings:
            if deduped and deduped[-1]["line"] == h["line"]:
                continue
            deduped.append(h)
        self.headings = deduped
        return self.headings


def content_end(lines, start, end):
    while end >= start and (not lines[end - 1].strip()
                            or PAGE_RE.match(lines[end - 1])):
        end -= 1
    return max(start, end)


def main():
    ap = argparse.ArgumentParser(description="保守的章节切分与锚点坐标系")
    ap.add_argument("--anchored", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    path = Path(args.anchored)
    if not path.is_file():
        print(json.dumps({"ok": False, "message": f"找不到 {args.anchored}"},
                         ensure_ascii=False))
        return 2
    lines = path.read_text(encoding="utf-8").splitlines()
    total_pages = sum(1 for ln in lines if PAGE_RE.match(ln)) or 1
    page_of_line = []
    page = 0
    for ln in lines:
        m = PAGE_RE.match(ln)
        if m:
            page = int(m.group(1))
        page_of_line.append(page)
    sectioner = Sectioner(lines)
    headings = sectioner.run()
    warnings = []
    fallback = False
    if len(headings) < 2:
        fallback = True
        warnings.append("识别到的标题少于 2 个：退化为全文单节；章节对齐不可机器核验，"
                        "锚点退化为段落/行级")
        headings = [{"line": 1, "title_line": 1, "level": 1, "number": None,
                     "title": "Full text (headings not detected)", "keyword": None,
                     "kind": "body", "family": "fallback"}]
    sections = []
    for j, h in enumerate(headings):
        end = headings[j + 1]["line"] - 1 if j + 1 < len(headings) else len(lines)
        span_end = len(lines)
        for k in range(j + 1, len(headings)):
            if headings[k]["level"] <= h["level"]:
                span_end = headings[k]["line"] - 1
                break
        ce = content_end(lines, h["line"], end)
        se = content_end(lines, h["line"], span_end)
        sections.append({
            "id": f"s{j + 1}", "level": h["level"], "number": h["number"],
            "title": h["title"], "keyword": h["keyword"], "kind": h["kind"],
            "family": h["family"], "line_start": h["line"],
            "title_line": h["title_line"], "line_end": end,
            "content_line_end": ce, "span_line_end": span_end,
            "page_start": page_of_line[h["title_line"] - 1] or 1,
            "page_end": page_of_line[ce - 1] or total_pages,
            "span_content_line_end": se,
        })
    kinds = {s["keyword"] for s in sections}
    if "references" not in kinds:
        warnings.append("未识别到 References 节：若论文含参考文献，请人工确认起始位置")
    if "abstract" not in kinds:
        warnings.append("未识别到 Abstract：论文卡片元信息需人工从首页确认")
    if sectioner.non_monotonic:
        warnings.append("编号或双栏提取顺序非单调：" + "; ".join(
            sectioner.non_monotonic[:8]) + "；保持行号顺序，不重排")
    if sectioner.parent_uncertain:
        warnings.append("附录存在未编号小节，双栏交错时父节归属需人工确认")
    density = len(sections) / max(1, total_pages)
    if density > 6:
        warnings.append(f"标题密度异常：{len(sections)} 节/{total_pages} 页，"
                        "先核查 sections.json 再批量填槽")
    rejected_counts = Counter(r["reason"] for r in sectioner.rejected)
    doc = {
        "source": str(path), "total_lines": len(lines), "total_pages": total_pages,
        "heading_count": len(sections), "fallback": fallback,
        "fallback_is_not_quality_validation": True,
        "warnings": warnings, "sections": sections,
        "diagnostics": {
            "accepted_count": len(sections),
            "rejected_candidate_count": len(sectioner.rejected),
            "rejected_by_reason": dict(rejected_counts),
            "non_monotonic_numbers": sectioner.non_monotonic,
            "appendix_parent_uncertain": sectioner.parent_uncertain,
            "rejected_candidates": sectioner.rejected[:200],
        },
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(doc, ensure_ascii=False, indent=2),
                              encoding="utf-8")
    print(json.dumps({"ok": True, "sections": len(sections),
                      "fallback": fallback, "pages": total_pages,
                      "warnings": len(warnings),
                      "rejected_candidates": len(sectioner.rejected)},
                     ensure_ascii=False))
    for s in sections:
        print(f"  {s['id']:>4} L{s['level']} p{s['page_start']}-"
              f"p{s['page_end']} [{s['kind']}] "
              f"{(s['number'] + ' ') if s['number'] else ''}{s['title']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
