"""把选好的个人信息、教育、工作、项目、核心优势、技能排成一页简历（.docx，界面是英文时标题也用英文）。

版式：姓名居中大字 → 求职意向 → 联系方式一行；每个模块标题带下分隔线；
每段经历一行「名称｜角色｜…」，时间靠右（右对齐制表位），下面跟要点。"""
from __future__ import annotations

import io

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from . import db
from .i18n import is_en, t

CJK_FONT = "微软雅黑"
ACCENT = RGBColor(0x4F, 0x46, 0xE5)   # 和界面主色一致
GRAY = RGBColor(0x55, 0x5B, 0x6E)
MARGIN = Cm(1.8)


def _latin() -> str:
    return "Calibri" if is_en() else CJK_FONT


def _font(run, size: float, bold: bool = False, color: RGBColor | None = None) -> None:
    run.font.name = _latin()
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), CJK_FONT)
    run.font.size = Pt(size)
    run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def _spacing(p, before: float = 0, after: float = 0, line: float = 1.15) -> None:
    pf = p.paragraph_format
    pf.space_before, pf.space_after, pf.line_spacing = Pt(before), Pt(after), line


def _bottom_border(p) -> None:
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in {"w:val": "single", "w:sz": "8", "w:space": "1", "w:color": "4F46E5"}.items():
        bottom.set(qn(k), v)
    pbdr.append(bottom)
    p._p.get_or_add_pPr().append(pbdr)


def _period(start: str, end: str) -> str:
    start, end = (start or "").strip(), (end or "").strip()
    return f"{start} - {end}" if start and end else start or end


class _Builder:
    def __init__(self):
        self.doc = Document()
        sec = self.doc.sections[0]
        sec.page_height, sec.page_width = Cm(29.7), Cm(21)
        sec.left_margin = sec.right_margin = MARGIN
        sec.top_margin = sec.bottom_margin = Cm(1.5)
        self.text_width = sec.page_width - sec.left_margin - sec.right_margin
        normal = self.doc.styles["Normal"]
        normal.font.name = _latin()
        normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), CJK_FONT)
        normal.font.size = Pt(10)

    def header(self, profile: dict) -> None:
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _spacing(p, after=2)
        _font(p.add_run(profile.get("name") or t("姓名")), 20, bold=True)
        if profile.get("headline"):
            p = self.doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _spacing(p, after=2)
            _font(p.add_run(t("求职意向：{v}", v=profile["headline"])), 10.5, color=ACCENT)
        labels = [("phone", ""), ("email", ""), ("wechat", t("微信：")), ("github", "GitHub: " if is_en() else "GitHub："),
                  ("city", "")]
        contact = "  |  ".join(f"{lab}{profile[k]}" for k, lab in labels if profile.get(k))
        if contact:
            p = self.doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            _spacing(p, after=4)
            _font(p.add_run(contact), 9.5, color=GRAY)

    def section(self, title: str) -> None:
        p = self.doc.add_paragraph()
        _spacing(p, before=8, after=3)
        _font(p.add_run(title), 12, bold=True, color=ACCENT)
        _bottom_border(p)

    def entry(self, parts: list[str], period: str) -> None:
        """一行：名称｜角色｜…，时间右对齐"""
        p = self.doc.add_paragraph()
        _spacing(p, before=3, after=1)
        p.paragraph_format.tab_stops.add_tab_stop(self.text_width, WD_TAB_ALIGNMENT.RIGHT)
        parts = [x for x in parts if x]
        if parts:
            _font(p.add_run(parts[0]), 10.5, bold=True)
        if len(parts) > 1:
            sep = " | " if is_en() else "｜"
            _font(p.add_run(sep + sep.join(parts[1:])), 10.5)
        if period:
            _font(p.add_run("\t" + period), 10, color=GRAY)

    def line(self, text: str, color: RGBColor | None = None) -> None:
        p = self.doc.add_paragraph()
        _spacing(p, after=1)
        _font(p.add_run(text), 10, color=color)

    def bullets(self, items: list[str]) -> None:
        for b in items:
            b = b.strip().lstrip("-•·* ").strip()
            if not b:
                continue
            p = self.doc.add_paragraph()
            _spacing(p, after=1)
            pf = p.paragraph_format
            pf.left_indent, pf.first_line_indent = Cm(0.45), Cm(-0.3)
            _font(p.add_run("• " + b), 10)

    def bytes(self) -> bytes:
        buf = io.BytesIO()
        self.doc.save(buf)
        return buf.getvalue()


def _lines(v) -> list[str]:
    return [x for x in (v.splitlines() if isinstance(v, str) else (v or [])) if str(x).strip()]


def build(profile: dict, education: list[dict] = (), work: list[dict] = (), projects: list[dict] = (),
          strengths: list[str] = (), skills: str = "", order: list[str] | None = None) -> bytes:
    """profile 用 db.PROFILE_FIELDS 的键；education / work 是 db 的行；projects 是项目库的行。
    order 决定模块顺序，默认：核心优势、教育、工作、项目、技能。空的模块不输出。"""
    b = _Builder()
    b.header(profile)
    blocks = {
        "strengths": (t("核心优势"), lambda: b.bullets(_lines(strengths)), bool(_lines(strengths))),
        "education": (t("教育经历"), lambda: [
            (b.entry([e.get("school", ""), e.get("degree", ""), e.get("major", "")],
                     _period(e.get("start_date", ""), e.get("end_date", ""))),
             e.get("note") and b.line(e["note"], GRAY)) for e in education], bool(education)),
        "work": (t("工作经历"), lambda: [
            (b.entry([w.get("company", ""), db.work_title(w)], _period(w.get("start_date", ""), w.get("end_date", ""))),
             b.bullets(_lines(w.get("bullets")))) for w in work], bool(work)),
        "projects": (t("项目经历"), lambda: [
            (b.entry([p.get("name", ""), p.get("company") or t("个人项目"), p.get("role", "")], p.get("period", "")),
             b.bullets(_lines(p.get("bullets")))) for p in projects], bool(projects)),
        "skills": (t("专业技能"), lambda: b.bullets(_lines(skills)), bool(_lines(skills))),
    }
    for key in order or ["strengths", "education", "work", "projects", "skills"]:
        title, render, has = blocks[key]
        if has:
            b.section(title)
            render()
    return b.bytes()
