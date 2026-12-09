"""Excel / CSV 导入导出：别人自己记的投递表格式五花八门，所以先猜列对应关系，再让用户在界面上调整。"""
from __future__ import annotations

import io
import re

import pandas as pd

from .db import LABELS, STAGES, STATUSES

# 可以导入的字段（顺序就是界面上的顺序），company / position 必填
IMPORT_FIELDS = ["company", "position", "city", "channel", "contact_date", "applied_date", "status",
                 "resume_version", "jd_url", "jd_text", "notes", "next_step", "next_date", *STAGES]
REQUIRED = {"company", "position"}
DATE_FIELDS = {"contact_date", "applied_date", "next_date"}

# 列名关键词 -> 字段。先按完全等于 LABELS 匹配（导出的表能原样导回），再按关键词包含匹配
SYNONYMS = {
    "company": ["公司", "企业", "单位", "雇主", "company"],
    "position": ["岗位", "职位", "职务", "position", "title", "job"],
    "city": ["城市", "地点", "工作地", "base", "city"],
    "channel": ["渠道", "来源", "平台", "途径", "channel"],
    "contact_date": ["沟通", "联系", "打招呼", "首次接触"],
    "applied_date": ["投递日期", "投递时间", "申请日期", "申请时间", "日期", "date"],
    "status": ["状态", "进度", "结果", "status"],
    "resume_version": ["简历"],
    "jd_url": ["链接", "网址", "url", "link"],
    "jd_text": ["jd", "职位描述", "岗位描述", "岗位要求", "职位要求"],
    "notes": ["备注", "说明", "note", "remark"],
    "next_step": ["下一步", "待办", "todo"],
    "next_date": ["下一步日期", "截止", "deadline"],
    "phone_screen": ["电话面", "电面", "电话沟通", "电话初筛"],
    "written_test": ["笔试", "测评"],
    "interview1": ["一面", "初面"],      # 也能匹配「业务一面」和以前导出的「一面」
    "interview2": ["二面", "复面", "复试"],
    "interview3": ["三面", "终面"],
    "hr_interview": ["hr面", "hr 面", "hr"],
}

# 状态列里常见的写法 -> 系统状态
STATUS_WORDS = [
    (["非投递"], "放弃"),
    (["offer", "录用", "签约", "意向"], "Offer"),
    (["未通过", "不合适", "不匹配", "被否", "拒", "挂", "淘汰", "fail", "reject", "凉"], "未通过"),
    (["放弃", "不去", "取消"], "放弃"),
    (["待投", "未投", "准备投", "想投"], "待投递"),
    (["面试", "笔试", "测评", "流程", "进行", "约面", "一面", "二面", "三面", "终面", "hr面", "ai面", "电话面", "电面"], "流程中"),
    (["已投", "投递", "已申请", "申请", "沟通", "已读", "未读", "筛选"], "已投递"),
]
# 状态列里提到哪个环节，就把那个环节勾上
STAGE_WORDS = {"phone_screen": ["电话面", "电面"], "written_test": ["笔试", "测评"], "interview1": ["一面", "初面"], "interview2": ["二面", "复试"],
               "interview3": ["三面", "终面"], "hr_interview": ["hr面", "hr 面"]}
# 环节列里表示"没参加"的写法："无"=没有这一环，"—"=没走到，"?"=不确定
FALSY = {"", "否", "no", "n", "0", "false", "×", "x", "✗", "无", "未", "没有", "nan", "none", "-", "/",
         "—", "–", "－", "?", "？", "不确定", "未知", "待定", "未记录"}


def read_file(name: str, data: bytes) -> dict[str, pd.DataFrame]:
    """读上传的文件，返回 {工作表名: DataFrame}，CSV 只有一张"""
    lower = name.lower()
    if lower.endswith((".xlsx", ".xlsm")):
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, dtype=object)
    elif lower.endswith(".csv"):
        for enc in ("utf-8-sig", "gbk"):
            try:
                sheets = {"CSV": pd.read_csv(io.BytesIO(data), dtype=object, encoding=enc)}
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("CSV 编码识别不了，请用 Excel 另存为 .xlsx 再上传")
    else:
        raise ValueError("只支持 .xlsx 和 .csv（老的 .xls 请用 Excel 另存为 .xlsx）")
    # 去掉全空的行和列，列名转成字符串
    out = {}
    for sheet, df in sheets.items():
        df = df.dropna(how="all").dropna(axis=1, how="all")
        df.columns = [str(c).strip() for c in df.columns]
        if not df.empty:
            out[str(sheet)] = df.reset_index(drop=True)
    return out


def guess_mapping(columns: list[str]) -> dict[str, str | None]:
    """{字段: 表格里的列名或 None}，每一列最多对应一个字段"""
    used: set[str] = set()
    mapping: dict[str, str | None] = {}
    label_to_field = {v: k for k, v in LABELS.items()}
    for col in columns:  # 1) 列名正好等于系统的中文名
        f = label_to_field.get(col)
        if f in IMPORT_FIELDS and f not in mapping:
            mapping[f] = col
            used.add(col)
    # 2) 关键词包含；关键词越长越先匹配，避免"日期"抢了"下一步日期"
    pairs = sorted(((kw, f) for f, kws in SYNONYMS.items() for kw in kws), key=lambda p: -len(p[0]))
    for kw, f in pairs:
        if f in mapping:
            continue
        for col in columns:
            if col not in used and kw in col.lower():
                mapping[f] = col
                used.add(col)
                break
    return {f: mapping.get(f) for f in IMPORT_FIELDS}


def _text(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    if isinstance(v, pd.Timestamp):
        return v.date().isoformat()
    return str(v).strip()


def _date(v) -> str | None:
    s = _text(v)
    if not s:
        return None
    if re.fullmatch(r"\d{5}(\.0)?", s):  # Excel 序列号日期
        return (pd.Timestamp("1899-12-30") + pd.Timedelta(days=int(float(s)))).date().isoformat()
    s = re.sub(r"[年月/.]", "-", s).replace("日", "")
    if re.fullmatch(r"\d{1,2}-\d{1,2}", s):  # 只写了月-日，按今年算
        s = f"{pd.Timestamp.today().year}-{s}"
    ts = pd.to_datetime(s, errors="coerce")
    return None if pd.isna(ts) else ts.date().isoformat()


def _stage_date(v) -> str | None:
    """环节列里填的是日期（如 2026-12-05、12/05、12月5日、Excel 日期）就取出来当面试日期；"是/✓/1" 这类不算"""
    if isinstance(v, pd.Timestamp):
        return v.date().isoformat()
    s = _text(v)
    if re.fullmatch(r"\d{5}(\.0)?", s) or re.search(r"\d{1,4}\s*[-/.年月]\s*\d{1,2}", s):
        return _date(s)
    return None


def _status(raw: str) -> str:
    if raw in STATUSES:
        return raw
    low = raw.lower()
    for words, status in STATUS_WORDS:
        if any(w in low for w in words):
            return status
    return "已投递"


def convert(df: pd.DataFrame, mapping: dict[str, str | None]) -> tuple[list[dict], list[str]]:
    """按对应关系把表格转成记录，返回 (records, 跳过的原因)"""
    records, skipped = [], []
    for i, row in df.iterrows():
        get = lambda f: row[mapping[f]] if mapping.get(f) else None  # noqa: E731
        rec = {f: _text(get(f)) for f in IMPORT_FIELDS if f not in STAGES and f not in DATE_FIELDS}
        if not rec["company"] or not rec["position"]:
            skipped.append(f"第 {i + 2} 行：缺公司或岗位")
            continue
        for f in DATE_FIELDS:
            rec[f] = _date(get(f))
        raw_status = rec["status"]
        rec["status"] = _status(raw_status) if raw_status else ("已投递" if rec["applied_date"] else "待投递")
        rec["_stage_dates"] = {}  # 环节列里填了日期的：导入时当作这一场的面试日期
        for f in STAGES:  # 环节列：有内容且不是"否/0/×"就算参加过（填日期也算）
            rec[f] = int(_text(get(f)).lower() not in FALSY)
            if rec[f] and (d := _stage_date(get(f))):
                rec["_stage_dates"][f] = d
        low = raw_status.lower()
        for f, words in STAGE_WORDS.items():  # 状态写的是"二面"这类，也把环节勾上
            if any(w in low for w in words):
                rec[f] = 1
        records.append(rec)
    return records, skipped


def to_xlsx(df: pd.DataFrame, sheet: str = "投递记录") -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        df.to_excel(w, index=False, sheet_name=sheet)
        ws = w.sheets[sheet]
        for col in ws.columns:  # 列宽按内容大致调一下，最宽 40
            width = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max(width * 1.6, 8), 40)
    return buf.getvalue()


def template_xlsx() -> bytes:
    """导入模板：表头就是系统的中文列名，填好直接导回来"""
    cols = [LABELS[f] for f in IMPORT_FIELDS]
    sample = {LABELS["company"]: "示例公司", LABELS["position"]: "数据分析师", LABELS["city"]: "上海",
              LABELS["channel"]: "BOSS直聘", LABELS["contact_date"]: "2026-12-01",
              LABELS["applied_date"]: "2026-12-02", LABELS["status"]: "流程中", LABELS["interview1"]: "是"}
    return to_xlsx(pd.DataFrame([sample], columns=cols))
