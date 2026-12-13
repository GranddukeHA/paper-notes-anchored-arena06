#!/usr/bin/env python3
"""结构化笔记与可选逐项作答的精确证据核验（v3）。

七族检查：锚点结构、原文短引、数值接地、卡片完整性、任务答案覆盖、
章节覆盖、知识点与冲突。指定 lines/page 后只检查精确窗口，绝不回退到
全节，因此「同节别处有该数值」不能替错误锚点开脱。数值保留正负号、
科学计数法和 %；短纯公式/代码只告警，quote 匹配与数值证据仍精确检查。

任何异常都写入报告，不因坏行号崩溃。verdict = fail（有 error）、
pass_with_warnings（仅 warning）、pass。实质错误（错锚点/伪引文/无源数值/
缺字段）必须修复；短引长度、近似匹配等格式告警应如实记录，不把
完整有用的笔记自动拖成 partial。最终完成与否由题目覆盖和真实产物决定。

退出码：0 = pass；1 = fail/pass_with_warnings；2 = IO/JSON 错误。
仅用标准库。
"""
import argparse
import hashlib
import json
import re
import sys
import unicodedata
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path

PAGE_RE = re.compile(r"^\[\[page (\d+)\]\]\s*$")
NUM_RE = re.compile(
    r"(?<![\w.])([+-]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)"
    r"(?:[eE][+-]?\d+)?%?)(?![\w]|\.\d)")
MIN_RATIO_DEFAULT = 0.85
REQUIRED_FIELDS = ("research_question", "data_materials", "methods_conditions",
                   "key_findings", "limitations")
PLACEHOLDER_RE = re.compile(r"^(?:tbd|todo|待填写|待定|待补|填写此处|placeholder|"
                            r"lorem ipsum|待回答|待完善)[.!。…\s]*$", re.I)

_DASHES = [("‐", "-"), ("‑", "-"), ("–", "-"), ("—", "-"), ("−", "-")]
NUM_WORDS = {
    "1": ("one", "一"), "2": ("two", "二", "两"), "3": ("three", "三"),
    "4": ("four", "四"), "5": ("five", "五"), "6": ("six", "六"),
    "7": ("seven", "七"), "8": ("eight", "八"), "9": ("nine", "九"),
    "10": ("ten", "十"), "11": ("eleven", "十一"), "12": ("twelve", "十二"),
}
PRE_REF_RE = re.compile(
    r"(第|表|图|式|公式|section|sec\.|chapter|appendix|table|figure|fig\."
    r"|eq\.?|equation|page|pp\.|承接|引出|转入|详见|参见)\s*$", re.I)
POST_REF_RE = re.compile(r"^\s*(节|章|小节|部分|条|页)")


def sha256_file(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def sha256_obj(obj):
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    for a, b in _DASHES:
        s = s.replace(a, b)
    s = re.sub(r"[^0-9a-z%+一-鿿.\-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def nospace(s):
    return re.sub(r"\s+", "", s or "")


def has_cjk(s):
    return bool(re.search(r"[一-鿿]", s or ""))


def is_empty_value(value):
    if value is None or value == "" or value == [] or value == {}:
        return True
    return isinstance(value, str) and bool(PLACEHOLDER_RE.match(value.strip()))


def num_token(raw):
    s = raw.strip().replace(",", "")
    # 68%. Reactions 等写法中 % 被下一个标点匹配成后文时仍须保留；
    # 仅去掉真正的句末分隔符，绝不能把百分号信息一并吞掉。
    s = s.rstrip(".,;:!?。；：！？")
    percent = s.endswith("%") or raw.rstrip().endswith("%")
    if s.endswith("%"):
        s = s[:-1]
    try:
        return Decimal(s), percent
    except InvalidOperation:
        return None, percent


def numbers_of(text, section_numbers=()):
    """返回 [(Decimal值, 是否百分数, 原token)]，跳过明确的交叉引用与
    与已有小节编号相同的小数（承接 2.2）。"""
    out = []
    text = text or ""
    for m in NUM_RE.finditer(text):
        pre = text[max(0, m.start() - 16):m.start()]
        post = text[m.end():m.end() + 8]
        raw = m.group(1)
        if PRE_REF_RE.search(pre) or POST_REF_RE.match(post):
            continue
        if raw.rstrip("%") in section_numbers and "." in raw and not raw.endswith("%"):
            continue
        if text[m.end():m.end() + 1] == "%":
            raw += "%"
        val, pct = num_token(raw)
        if val is not None:
            out.append((val, pct, raw))
    return out


def num_equal(a, b):
    return a[0] == b[0] and a[1] == b[1]


def best_ratio(quote, window):
    q_ns, w_ns = nospace(norm(quote)), nospace(norm(window))
    if not q_ns:
        return 0.0
    if q_ns in w_ns:
        return 1.0
    if has_cjk(quote):
        if len(w_ns) > 6000 or len(q_ns) > 400:
            return 0.0
        n = len(q_ns)
        best = 0.0
        for size in range(max(4, int(n * 0.8)), int(n * 1.2) + 1):
            for i in range(max(1, len(w_ns) - size + 1)):
                best = max(best, SequenceMatcher(None, q_ns,
                                                w_ns[i:i + size]).ratio())
            if best >= 0.995:
                return best
        return best
    q_tok, w_tok = norm(quote).split(), norm(window).split()
    if not q_tok or not w_tok:
        return 0.0
    n = len(q_tok)
    best = 0.0
    for size in range(max(1, n - 2), n + 3):
        for i in range(max(1, len(w_tok) - size + 1)):
            best = max(best, SequenceMatcher(None, q_tok,
                                            w_tok[i:i + size]).ratio())
        if best >= 0.995:
            return best
    return best


class Checker:
    def __init__(self, anchored_path, sections_doc, notes, manifest, min_ratio):
        self.lines = Path(anchored_path).read_text(encoding="utf-8").splitlines()
        self.sec_doc = sections_doc if isinstance(sections_doc, dict) else {}
        self.notes = notes if isinstance(notes, dict) else {}
        self.manifest = manifest if isinstance(manifest, dict) else None
        self.sections = {s.get("id"): s for s in self.sec_doc.get("sections", [])
                         if isinstance(s, dict) and s.get("id")}
        self.min_ratio = min_ratio
        self.section_numbers = {s.get("number") for s in self.sections.values()
                                if s.get("number")}
        self.issues = []
        self.checked = {"anchors": 0, "quotes": 0, "numbers": 0, "fields": 0,
                        "task_answers": 0, "sections": 0, "kps": 0}
        self.page_of_line = []
        page = 0
        for ln in self.lines:
            m = PAGE_RE.match(ln)
            if m:
                page = int(m.group(1))
            self.page_of_line.append(page)

    def issue(self, item, kind, severity, detail, fix):
        self.issues.append({"item": item, "kind": kind, "severity": severity,
                            "detail": detail, "fix": fix})

    def parse_range(self, anchor):
        """坏行号只返回 None；上层登记 error，不使用任何宽泛窗口。"""
        lr = anchor.get("lines")
        if lr is None:
            return None, None
        try:
            if not isinstance(lr, (list, tuple)) or len(lr) != 2:
                raise ValueError
            a, b = int(lr[0]), int(lr[1])
            if not (1 <= a <= b <= len(self.lines)):
                raise ValueError
            return a, b
        except (TypeError, ValueError, IndexError):
            return "invalid", "invalid"

    def anchor_window(self, item, anchor):
        """返回 (窗口文本, 说明) 或 (None, reason)；坐标齐全即不重找窗口。"""
        aid = anchor.get("section")
        sec = self.sections.get(aid) if aid else None
        if aid and not sec:
            return None, f"section id {aid!r} 不在 sections.json 中"
        a, b = self.parse_range(anchor)
        if a == "invalid":
            return None, f"lines {anchor.get('lines')} 非 [起始,结束] 或越界"
        page = anchor.get("page")
        tp = self.sec_doc.get("total_pages") or max(self.page_of_line or [1])
        if page is not None:
            try:
                page = int(page)
                if not 1 <= page <= tp:
                    raise ValueError
            except (TypeError, ValueError):
                return None, f"page {anchor.get('page')} 超出 1..{tp} 或非整数"
        if sec:
            start = sec["line_start"]
            end = sec.get("span_line_end") or sec["line_end"]
            if a is not None and not (start <= a <= end and start <= b <= end):
                return None, (f"lines [{a},{b}] 不在 {aid} 的 "
                              f"L{start}-L{end} 范围内")
            if a is None and b is None:
                a, b = start, end
            if a < start or b > end:
                return None, f"行范围与 {aid} 无有效交集"
            if page is not None:
                selected = []
                for idx in range(a - 1, b):
                    if self.page_of_line[idx] == page:
                        selected.append(self.lines[idx])
                if not selected:
                    return None, f"{aid} L{a}-L{b} 与 page {page} 无交集"
                return "\n".join(selected), f"{aid} p{page} L{a}-L{b}"
            return ("\n".join(self.lines[a - 1:b]),
                    f"{aid} L{a}-L{b}" + ("（全节含子节）" if (a, b) == (start, end) else ""))
        if a is not None:
            selected = self.lines[a - 1:b]
            if page is not None:
                selected = [ln for idx, ln in enumerate(selected, a)
                            if self.page_of_line[idx - 1] == page]
                if not selected:
                    return None, f"L{a}-L{b} 与 page {page} 无交集"
            return "\n".join(selected), f"行窗口 L{a}-L{b} p{page or '未限定'}"
        if page is not None:
            selected = [ln for idx, ln in enumerate(self.lines)
                        if self.page_of_line[idx] == page]
            return "\n".join(selected), f"page {page} 窗口"
        return None, "未提供 section/lines/page 任一可定位坐标"

    def check_anchor(self, item, anchor):
        self.checked["anchors"] += 1
        if not isinstance(anchor, dict):
            self.issue(item, "anchor_invalid", "error", "锚点不是对象",
                       "使用 section/page/lines/quote 对象")
            return []
        window, where = self.anchor_window(item, anchor)
        if window is None:
            self.issue(item, "anchor_invalid", "error", where,
                       "修正坐标；不得靠回退到整节消除此错误")
        quote = anchor.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            self.issue(item, "quote_missing", "error", "锚点缺少原文短引",
                       "补能定位论断的自然语言原文（通常 5–25 词）")
            return [window] if window is not None else []
        quote = quote.strip()
        latin_words = re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)?", quote)
        cjk_chars = re.findall(r"[一-鿿]", quote)
        if len(latin_words) < 3 and len(cjk_chars) < 4:
            self.issue(item, "quote_short", "warning",
                       "短引不足 3 个拉丁词且少于 4 个汉字，定位可靠性较低",
                       "若论断依赖公式或缩写，扩充其上下句原文而非翻译；非阻断性格式警告")
        if len(quote.split()) > 40 or len(nospace(quote)) > 220:
            self.issue(item, "quote_too_long", "warning",
                       "quote 超过建议上限，锚点粒度过粗",
                       "截取能定位论断的 ≤25 词片段")
        self.checked["quotes"] += 1
        if window is None:
            return []
        ratio = best_ratio(quote, window)
        if ratio >= 0.995:
            pass
        elif ratio >= self.min_ratio:
            self.issue(item, "quote_near_match", "warning",
                       f"quote 与精确窗口 {where} 的最佳匹配度 {ratio:.2f}",
                       "照抄原文并核对换行/连字符；格式告警应在交付说明中记录")
        else:
            self.issue(item, "quote_mismatch", "error",
                       f"quote 在精确窗口 {where} 的最佳匹配度仅 {ratio:.2f}",
                       "修正 quote 或锚点；不得回退到整节搜索")
        return [window]

    def check_numbers(self, item, text, allowed_windows):
        nums = numbers_of(text, self.section_numbers)
        if not nums:
            return
        if not allowed_windows or any(w is None for w in allowed_windows):
            self.issue(item, "unsourced_number", "error",
                       f"含 {len(nums)} 处数值但无有效证据窗口",
                       "先修复锚点；禁止以数值恰在同节出现代替精确证据")
            return
        window_nums = []
        window_text = []
        for w in allowed_windows:
            window_nums.extend(numbers_of(w, self.section_numbers))
            window_text.append(w)
        win_text_norm = norm(" ".join(window_text))
        for val, pct, raw in nums:
            self.checked["numbers"] += 1
            token = (val, pct, raw)
            if any(num_equal(token, w) for w in window_nums):
                continue
            words = NUM_WORDS.get(str(val), ()) if not pct else ()
            if words and any(re.search(rf"(?<![a-z]){w}(?![a-z])", win_text_norm)
                             for w in words):
                continue
            self.issue(item, "unsourced_number", "error",
                       f"数值 {raw}（含符号/指数/% 的严格语义）未在精确证据窗口出现",
                       "照抄原文；确需换算时写原值并显式标注笔记换算")

    def field_anchors(self, item, entry, text):
        anchors = entry.get("anchors") or []
        if not anchors:
            self.issue(item, "anchor_missing", "error",
                       "已填结论缺少原文锚点", "补精确锚点和自然语言短引")
            return []
        windows = []
        for an in anchors:
            windows.extend(self.check_anchor(item, an))
        self.check_numbers(item, text, windows)
        return windows

    def check_task_answers(self, not_reported_names):
        answers = self.notes.get("task_answers") or []
        if not isinstance(answers, list):
            self.issue("task_answers", "schema", "error", "task_answers 应为数组", "改为数组")
            return
        by_id = {}
        for i, entry in enumerate(answers):
            self.checked["task_answers"] += 1
            item = f"task_answers[{i}]"
            if not isinstance(entry, dict):
                self.issue(item, "schema", "error", "答案条目不是对象", "补 id/question/answer/status/anchors")
                continue
            qid = entry.get("id")
            if not qid:
                self.issue(item, "answer_id_missing", "error", "答案缺稳定 id", "与 task_manifest 对齐")
                continue
            item = f"task_answer.{qid}"
            if qid in by_id:
                self.issue(item, "duplicate_answer_id", "error", "答案 id 重复", "合并答案")
            by_id[qid] = entry
            if not str(entry.get("question") or "").strip():
                self.issue(item, "question_missing", "warning", "未抄录原问题",
                           "保留 task.md 原问题，便于独立对账")
            status = entry.get("status")
            answer = entry.get("answer")
            if status == "answered":
                if is_empty_value(answer):
                    self.issue(item, "answer_empty", "error", "answered 但为空/占位", "填写答案")
                else:
                    text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
                    self.field_anchors(item, entry, text)
            elif status in ("not_reported", "unclear"):
                if is_empty_value(answer):
                    self.issue(item, "answer_empty", "error",
                               f"{status} 未解释原因/歧义", "写明查证位置与不能回答的原因")
                if qid not in not_reported_names and str(entry.get("field")) not in not_reported_names:
                    self.issue(item, "not_reported_unlisted", "error",
                               f"{status} 未登记清单", "登记 not_reported/unclear 及影响")
                if status == "unclear":
                    self.field_anchors(item, entry, str(answer))
                elif entry.get("anchors") or numbers_of(str(answer), self.section_numbers):
                    self.field_anchors(item, entry, str(answer))
            else:
                self.issue(item, "answer_bad_status", "error",
                           f"无效答案状态 {status!r}", "answered/not_reported/unclear")
        if self.manifest:
            required = {str(r.get("id")) for r in self.manifest.get("requirements", [])
                        if isinstance(r, dict) and r.get("id")
                        and r.get("answer_required", True)}
            for qid in sorted(required - set(by_id)):
                self.issue(f"task_answer.{qid}", "answer_missing", "error",
                           "manifest 要求的答案不存在", "不得漏题；补 qid/answer/锚点")
            for qid in sorted(set(by_id) - required):
                if required:
                    self.issue(f"task_answer.{qid}", "answer_unknown_id", "error",
                               "答案 id 不在 manifest 中", "修正 id 或 manifest")

    def check_card(self, not_reported_names):
        entries = self.notes.get("card") or []
        if not isinstance(entries, list):
            self.issue("card", "schema", "error", "card 应为数组", "改为数组")
            return
        seen = set()
        for c in entries:
            if not isinstance(c, dict):
                continue
            name = c.get("field")
            if not name:
                continue
            seen.add(name)
            self.checked["fields"] += 1
            item = f"card.{name}"
            status, value = c.get("status"), c.get("value")
            if name in REQUIRED_FIELDS and status == "empty":
                self.issue(item, "field_empty", "error", "必填字段未处理", "填写或显式 not_reported/unclear")
            if status == "filled":
                if is_empty_value(value):
                    self.issue(item, "field_empty", "error", "filled 但为空/占位", "补内容或改状态")
                elif name == "key_findings" and isinstance(value, list):
                    for i, f in enumerate(value):
                        sub = f"{item}[{i}]"
                        if not isinstance(f, dict):
                            self.issue(sub, "schema", "error", "finding 不是对象", "用 finding/anchors")
                            continue
                        self.field_anchors(sub, f, str(f.get("finding") or ""))
                else:
                    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                    self.field_anchors(item, c, text)
            elif status == "not_reported":
                if name not in not_reported_names:
                    self.issue(item, "not_reported_unlisted", "error",
                               "字段标记 not_reported 但未登记清单", "登记缺口与影响")
            elif status == "unclear":
                if is_empty_value(value):
                    self.issue(item, "unclear_no_explanation", "error", "unclear 但未解释歧义", "写两种读法及依据")
                self.field_anchors(item, c, str(value))
            elif status not in ("filled", "not_reported", "unclear", "empty"):
                self.issue(item, "field_bad_status", "error", f"状态 {status!r} 非法", "filled/not_reported/unclear/empty")
        for name in REQUIRED_FIELDS:
            if name not in seen:
                self.issue(f"card.{name}", "field_missing", "error",
                           "必填字段整条被删除", "不得删字段规避核验；恢复并填写")

    def check_sections(self):
        slots = self.notes.get("section_summaries") or []
        if not isinstance(slots, list):
            self.issue("section_summaries", "schema", "error", "章节摘要应为数组", "改为数组")
            return
        ids = {s.get("section_id") for s in slots if isinstance(s, dict)}
        for s in self.sections.values():
            if s.get("level", 1) == 1 and s.get("kind") == "body" and s["id"] not in ids:
                self.issue(f"section.{s['id']}", "section_missing_from_notes", "error",
                           f"一级正文小节被删除（{s['title']}）", "恢复槽位并填写或显式 skipped + 理由")
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            self.checked["sections"] += 1
            sid, st = slot.get("section_id"), slot.get("status")
            item = f"section.{sid}"
            required = slot.get("level", 1) == 1 and slot.get("kind") == "body"
            if not required and st not in ("filled", "skipped"):
                continue
            if st == "skipped":
                if is_empty_value(slot.get("skip_reason")):
                    self.issue(item, "section_skip_no_reason", "error", "跳过但无理由", "补 skip_reason")
                continue
            if st != "filled":
                if required:
                    self.issue(item, "section_uncovered", "error", f"一级节状态为 {st!r}", "至少填目的与结果两槽")
                continue
            values = slot.get("slots") or {}
            texts = {k: v for k, v in values.items() if isinstance(v, str) and v.strip()}
            if len(texts) < 2:
                self.issue(item, "section_thin", "error", f"仅 {len(texts)}/4 槽有内容", "至少补目的与结果")
            self.field_anchors(item, slot, "\n".join(texts.values()))

    def check_knowledge(self):
        seen = {}
        kps = self.notes.get("knowledge_points") or []
        if not isinstance(kps, list):
            self.issue("knowledge_points", "schema", "error", "知识点应为数组", "改为数组")
            return
        for i, kp in enumerate(kps):
            if not isinstance(kp, dict):
                continue
            self.checked["kps"] += 1
            item = f"knowledge_points[{i}]"
            term = str(kp.get("term") or "").strip()
            if not term:
                self.issue(item, "kp_no_term", "error", "知识点缺 term", "补术语名")
                continue
            key = re.sub(r"[-\s_]+", "", norm(term))
            if key in seen:
                self.issue(item, "duplicate_term", "error", f"与 [{seen[key]}] 术语重复", "归并，别名写 aliases")
            else:
                seen[key] = i
            definition = str(kp.get("definition") or "")
            if not definition.strip():
                self.issue(item, "kp_no_definition", "error", "知识点缺定义", "用 ≤2 句原文含义填写")
            anchors = kp.get("anchors") or ([kp.get("anchor")] if kp.get("anchor") else [])
            entry = dict(kp)
            entry["anchors"] = anchors
            self.field_anchors(item, entry, definition)
        for i, cf in enumerate(self.notes.get("conflicts") or []):
            item = f"conflicts[{i}]"
            if not isinstance(cf, dict):
                self.issue(item, "conflict_schema", "error", "冲突应为对象", "写 values/anchors/note")
                continue
            anchors = cf.get("anchors") or ([cf.get("anchor")] if cf.get("anchor") else [])
            distinct = {json.dumps(a, sort_keys=True, ensure_ascii=False)
                        for a in anchors if isinstance(a, dict)}
            if len(anchors) < 2 or len(distinct) < 2:
                self.issue(item, "conflict_missing_anchor", "error",
                           "冲突未给两处独立证据锚点", "列出两处取值及各自锚点，不合并成一个")
            else:
                self.field_anchors(item, cf,
                                   json.dumps(cf, ensure_ascii=False))

    def run(self):
        nr = set()
        for entry in self.notes.get("not_reported") or []:
            if isinstance(entry, dict):
                if entry.get("field"):
                    nr.add(str(entry["field"]))
                if entry.get("id"):
                    nr.add(str(entry["id"]))
                if is_empty_value(entry.get("note")) and is_empty_value(entry.get("impact")):
                    self.issue("not_reported", "gap_no_explanation", "error",
                               "缺口未解释影响", "补 note/impact 与查证范围")
                gap_text = json.dumps({"note": entry.get("note"),
                                       "impact": entry.get("impact")}, ensure_ascii=False)
                gap_anchors = entry.get("anchors") or []
                # 纯缺失声明不要求证据（无法给一个不存在数值的锚点）；
                # 一旦写了具体数值或主动提供证据，也必须走同一精确核验。
                if gap_anchors or numbers_of(gap_text, self.section_numbers):
                    self.field_anchors(f"not_reported.{entry.get('field') or entry.get('id')}",
                                       entry, gap_text)
            elif isinstance(entry, str):
                nr.add(entry)
        self.check_task_answers(nr)
        self.check_card(nr)
        self.check_sections()
        self.check_knowledge()
        errors = sum(x["severity"] == "error" for x in self.issues)
        warnings = sum(x["severity"] == "warning" for x in self.issues)
        counts = {}
        for x in self.issues:
            counts[x["kind"]] = counts.get(x["kind"], 0) + 1
        verdict = "fail" if errors else ("pass_with_warnings" if warnings else "pass")
        return {"verdict": verdict, "errors": errors, "warnings": warnings,
                "counts_by_kind": counts, "checked": self.checked, "issues": self.issues}


def main():
    ap = argparse.ArgumentParser(description="笔记锚点与内容核验")
    ap.add_argument("--anchored", required=True)
    ap.add_argument("--sections", required=True)
    ap.add_argument("--notes", required=True)
    ap.add_argument("--manifest", help="可选 task_manifest.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-ratio", type=float, default=MIN_RATIO_DEFAULT)
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    for p in (args.anchored, args.sections, args.notes):
        if not Path(p).is_file():
            print(json.dumps({"ok": False, "message": f"找不到 {p}"}, ensure_ascii=False))
            return 2
    try:
        sections_doc = json.loads(Path(args.sections).read_text(encoding="utf-8"))
        notes = json.loads(Path(args.notes).read_text(encoding="utf-8"))
        manifest = (json.loads(Path(args.manifest).read_text(encoding="utf-8"))
                    if args.manifest else None)
        checker = Checker(args.anchored, sections_doc, notes, manifest, args.min_ratio)
        report = checker.run()
    except (OSError, json.JSONDecodeError, TypeError, KeyError) as exc:
        report = {"verdict": "fail", "errors": 1, "warnings": 0,
                  "issues": [{"item": "input", "kind": "input_error", "severity": "error",
                              "detail": str(exc), "fix": "修复输入 JSON/sections 结构"}]}
    report["input_digests"] = {
        "anchored_sha256": sha256_file(args.anchored),
        "sections_sha256": sha256_file(args.sections),
        "notes_sha256": sha256_file(args.notes),
        "manifest_sha256": sha256_file(args.manifest) if args.manifest else None,
        "notes_revision": notes.get("revision") if isinstance(notes, dict) else None,
    }
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"verdict": report["verdict"], "errors": report["errors"],
                      "warnings": report["warnings"],
                      "checked": report.get("checked"),
                      "counts_by_kind": report.get("counts_by_kind")}, ensure_ascii=False))
    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
