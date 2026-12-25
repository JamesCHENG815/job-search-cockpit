"""项目文件夹 → 简历「项目经历」「核心优势」：扫描交付物、按后缀推断技能、推断公司、
抽取文件摘要、拼 prompt 调模型、项目库导出 Markdown、解析以前存的 resumes/*.md。"""
from __future__ import annotations

import json
import os
import re
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import grounding, llm
from . import paths
from .i18n import is_en, t

# ---------- 后缀 → 技能（可在界面里改，改动存到 data/skill_map.json） ----------

DEFAULT_SKILL_MAP = {
    ".py": "Python", ".ipynb": "Jupyter", ".sql": "SQL", ".r": "R", ".rmd": "R",
    ".xlsx": "Excel", ".xlsm": "Excel", ".xls": "Excel", ".csv": "数据文件",
    ".pbix": "Power BI", ".twb": "Tableau", ".twbx": "Tableau",
    ".docx": "文档撰写", ".doc": "文档撰写", ".pdf": "文档/报告", ".md": "文档撰写", ".txt": "文本",
    ".pptx": "汇报演示", ".ppt": "汇报演示",
    ".js": "JavaScript", ".ts": "TypeScript", ".java": "Java", ".go": "Go", ".sh": "Shell",
    ".yaml": "配置/部署", ".yml": "配置/部署", ".json": "JSON 数据/配置",
    ".prompt": "Prompt 工程", ".jsonl": "数据集/评测集",
}
def skill_map_path() -> Path:
    return paths.user_file("skill_map.json")

TEXT_EXTS = {".py", ".sql", ".md", ".txt", ".r", ".rmd", ".js", ".ts", ".java", ".go", ".sh",
             ".yaml", ".yml", ".prompt", ".json", ".jsonl"}
READABLE_EXTS = TEXT_EXTS | {".xlsx", ".xlsm", ".csv", ".ipynb", ".docx", ".pptx", ".pdf"}
SKIP_DIRS = {".git", ".svn", "__pycache__", "node_modules", ".venv", "venv", ".idea", ".vscode",
             ".ipynb_checkpoints", "$recycle.bin"}
MAX_FILES = 3000
MAX_SUMMARY_MB = 10  # 超过这个大小的 Excel / PDF / Word 等不读内容，只给文件名和技能


def load_skill_map() -> dict[str, str]:
    m = {k: t(v) for k, v in DEFAULT_SKILL_MAP.items()}   # 没自己改过的：技能名跟着界面语言
    if skill_map_path().exists():
        try:
            m = {k.lower(): v for k, v in json.loads(skill_map_path().read_text("utf-8")).items()}
        except (ValueError, OSError):
            pass
    return m


def save_skill_map(m: dict[str, str]) -> None:
    skill_map_path().parent.mkdir(parents=True, exist_ok=True)
    clean = {}
    for k, v in m.items():
        k = str(k or "").strip().lower()
        v = str(v or "").strip()
        if k and v:
            clean[k if k.startswith(".") else "." + k] = v
    skill_map_path().write_text(json.dumps(clean, ensure_ascii=False, indent=2), "utf-8")


# ---------- 检索同义词（可在界面里改，存到 data/synonyms.json） ----------
# 检索是按字面打分的：查询里写「留存」，文件里写「retention」就对不上。
# 查询里出现一组里的任何一个词，就把这组其他的词一起加进查询。

DEFAULT_SYNONYMS = [
    # 数据分析
    ["留存", "retention", "复购", "回访", "cohort"],
    ["看板", "dashboard", "报表", "仪表盘", "BI", "Tableau", "Power BI"],
    ["A/B", "AB 实验", "实验", "显著性", "假设检验", "ttest", "p-value", "uplift"],
    ["转化", "conversion", "漏斗", "funnel"],
    ["指标", "metric", "KPI", "口径"],
    ["用户分群", "用户画像", "segmentation", "RFM", "聚类", "cluster"],
    ["归因", "attribution", "拆解"],
    ["取数", "SQL", "查询", "query", "select"],
    ["清洗", "cleaning", "预处理", "缺失值", "去重", "pandas"],
    ["Python", "pandas", "numpy", "scipy", "sklearn", "scikit-learn", "jupyter"],
    ["可视化", "visualization", "图表", "chart", "matplotlib", "seaborn", "plotly"],
    ["预测", "forecast", "回归", "regression", "时间序列"],
    ["汇报", "报告", "report", "复盘", "周报", "PPT"],
    # AI 应用
    ["RAG", "检索增强", "检索", "retrieval", "向量", "embedding", "召回", "recall", "rerank"],
    ["Prompt", "提示词", "few-shot", "system prompt"],
    ["Agent", "智能体", "工具调用", "function calling", "tool"],
    ["评测", "eval", "evaluation", "准确率", "accuracy", "测试集", "benchmark"],
    ["大模型", "LLM", "GPT", "Qwen", "千问", "DeepSeek", "OpenAI"],
    ["微调", "fine-tune", "finetune", "LoRA", "SFT"],
    ["部署", "deploy", "Docker", "FastAPI", "接口", "API", "服务"],
    ["爬虫", "crawler", "scrapy", "采集", "requests"],
    ["自动化", "automation", "定时任务", "调度", "airflow"],
]
def synonyms_path() -> Path:
    """同义词表（每个用户自己的）；本机测试时 JOB_AGENT_SYNONYMS 可指向临时文件"""
    return paths.user_file("synonyms.json", "JOB_AGENT_SYNONYMS")


def load_synonyms() -> list[list[str]]:
    if synonyms_path().exists():
        try:
            data = json.loads(synonyms_path().read_text("utf-8"))
            return [[str(t) for t in g if str(t).strip()] for g in data if isinstance(g, list)]
        except (ValueError, OSError):
            pass
    return [list(g) for g in DEFAULT_SYNONYMS]


def parse_synonym_line(line: str) -> list[str]:
    """界面上一行一组，用逗号 / 顿号分隔"""
    return [t.strip() for t in re.split(r"[,，、;；]", str(line or "")) if t.strip()]


def save_synonyms(groups: list[list[str]]) -> None:
    synonyms_path().parent.mkdir(parents=True, exist_ok=True)
    clean = [g for g in ([t.strip() for t in grp if t and t.strip()] for grp in groups) if len(g) >= 2]
    synonyms_path().write_text(json.dumps(clean, ensure_ascii=False, indent=1), "utf-8")


# ---------- 上传项目（多用户模式：服务器上不能按路径读文件，改成上传 zip） ----------

MAX_ZIP_FILES = 5000
MAX_UNZIPPED = 500 * 1024 * 1024  # 解压后最多 500 MB
KEEP_UPLOADS = 3                  # 每人只留最近 3 个上传的项目，省磁盘


def check_root(folder: str | Path) -> Path:
    """多用户模式下只允许读自己上传目录里的东西（防止输入服务器上的路径去读别的文件）"""
    root = Path(folder).expanduser()
    if paths.MULTIUSER:
        base = paths.upload_dir().resolve()
        if not root.resolve().is_relative_to(base):
            raise PermissionError(t("只能扫描自己上传的项目"))
    return root


def _zip_name(info) -> str:
    """Windows 自带压缩生成的 zip 文件名是 GBK 编码、却没标 UTF-8：按 GBK 再解一次"""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("gbk")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def extract_zip(data: bytes, name: str) -> Path:
    """把上传的项目 zip 解压到自己的上传目录，返回项目文件夹。挡住路径穿越（../）、链接、压缩炸弹"""
    import io
    import shutil
    import stat
    import zipfile
    base = paths.upload_dir()
    base.mkdir(parents=True, exist_ok=True)
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError(t("不是有效的 zip 文件")) from None
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if len(infos) > MAX_ZIP_FILES:
        raise ValueError(t("文件太多（{n} 个），最多 {max} 个", n=len(infos), max=MAX_ZIP_FILES))
    if sum(i.file_size for i in infos) > MAX_UNZIPPED:
        raise ValueError(t("解压后超过 500 MB，请只打包需要的文件"))
    for old in sorted((d for d in base.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime)[:-(KEEP_UPLOADS - 1) or None]:
        shutil.rmtree(old, ignore_errors=True)
    dest = (base / f"{safe_name(Path(name).stem) or '项目'}_{datetime.now():%m%d%H%M%S}").resolve()
    dest.mkdir()
    for i in infos:
        if stat.S_ISLNK(i.external_attr >> 16):
            continue
        target = (dest / _zip_name(i)).resolve()
        if not target.is_relative_to(dest):
            continue  # ../ 或绝对路径
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(i) as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out)
    # 只有一个顶层文件夹时（常见：右键压缩整个文件夹），直接用它当项目根目录
    kids = list(dest.iterdir())
    return kids[0] if len(kids) == 1 and kids[0].is_dir() else dest


# ---------- 扫描 ----------

def scan(folder: str | Path, skill_map: dict[str, str] | None = None) -> pd.DataFrame:
    """列出文件夹里的交付物文件（跳过隐藏文件、临时文件、.git 等）"""
    root = check_root(folder)
    if not root.is_dir():
        raise FileNotFoundError(t("找不到文件夹：{p}", p=root))
    skill_map = skill_map or load_skill_map()
    rows = []
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if any(part.startswith(".") or part.lower() in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        if not p.is_file() or p.name.startswith((".", "~$")):
            continue
        ext = p.suffix.lower()
        st_ = p.stat()
        rows.append({
            "path": rel.as_posix(),
            "folder": rel.parts[0] if len(rel.parts) > 1 else t("（根目录）"),
            "ext": ext or t("（无后缀）"),
            "skill": skill_map.get(ext, ""),
            "size_kb": round(st_.st_size / 1024, 1),
            "modified": datetime.fromtimestamp(st_.st_mtime).date().isoformat(),
            "readable": ext in READABLE_EXTS and (
                st_.st_size <= MAX_SUMMARY_MB * 1024 * 1024 or ext in TEXT_EXTS | {".py", ".sql", ".csv"}),
        })
        if len(rows) >= MAX_FILES:
            break
    return pd.DataFrame(rows, columns=["path", "folder", "ext", "skill", "size_kb", "modified", "readable"])


def stats(files: pd.DataFrame) -> dict:
    """文件太多时给模型看的汇总：按技能、后缀、子文件夹计数，时间范围"""
    if files.empty:
        return {"total": 0}
    return {
        "total": len(files),
        "by_skill": files[files["skill"] != ""]["skill"].value_counts().to_dict(),
        "by_ext": files["ext"].value_counts().head(15).to_dict(),
        "by_folder": files["folder"].value_counts().head(15).to_dict(),
        "date_range": (files["modified"].min(), files["modified"].max()),
    }


# ---------- 推断公司 ----------

_SPLIT = re.compile(r"[\s_\-—.、,，()（）\[\]【】{}+&@#]+")
_COMPANY_RE = re.compile(r"[一-龥A-Za-z]{2,12}?(?:公司|集团|银行|科技|股份|证券|保险|有限)")
_GENERIC = {
    "数据", "分析", "报告", "项目", "最终", "最终版", "终版", "初稿", "修改", "修订", "汇总", "明细", "模板",
    "副本", "备份", "新建", "文件夹", "文档", "附件", "资料", "会议", "纪要", "周报", "月报", "日报", "年度",
    "final", "draft", "copy", "backup", "new", "test", "data", "report", "output", "input", "src", "docs",
    "sql", "code", "notebook", "readme", "tmp", "temp", "old", "archive", "result", "results",
}


def _tokens(text: str) -> set[str]:
    out = set(_COMPANY_RE.findall(text))
    for tok in _SPLIT.split(text):
        tok = tok.strip()
        if len(tok) < 2 or tok.lower() in _GENERIC or re.fullmatch(r"[vV]?\d+[\d.]*", tok):
            continue
        if re.search(r"\d{4}", tok) and not re.search(r"[A-Za-z一-龥]{2}", tok):
            continue
        out.add(tok)
    return out


def infer_company(folder: str | Path, files: pd.DataFrame) -> tuple[str, float]:
    """从文件夹名和文件路径里找出现最多的名称。覆盖一半以上文件（或就是文件夹名里的公司字样）才算推断出来。
    返回 (名称, 覆盖比例)；推不出来返回 ("", 0)。"""
    if files.empty:
        return "", 0.0
    df = Counter()
    for path in files["path"]:
        df.update(_tokens(Path(path).with_suffix("").as_posix().replace("/", " ")))
    root_name = Path(folder).name
    n = len(files)
    best, share = "", 0.0
    for tok, c in df.most_common(30):
        s = c / n
        if s > share:
            best, share = tok, s
    root_companies = _COMPANY_RE.findall(root_name)
    if share < 0.5 and root_companies:
        return root_companies[0], 1.0
    return (best, share) if share >= 0.5 else ("", 0.0)


# ---------- 抽取文件摘要 ----------

def _clip(s: str, n: int) -> str:
    s = re.sub(r"\n\s*\n+", "\n", s).strip()
    return s if len(s) <= n else s[:n] + "…"


def _read_text(p: Path, limit: int = 200_000) -> str:
    raw = p.read_bytes()[:limit]
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _xml_text(z: zipfile.ZipFile, names: list[str]) -> str:
    parts = []
    for name in names:
        xml = z.read(name).decode("utf-8", errors="ignore")
        xml = re.sub(r"</w:p>|</a:p>", "\n", xml)
        parts.append(re.sub(r"<[^>]+>", "", xml))
    return "\n".join(parts)


_SUMMARY_CACHE: dict[tuple, str] = {}


def summarize_file(p: Path, n: int = 500) -> str:
    """读得了的文件抽一段摘要；读不了返回空字符串。
    页面每次刷新都会重拼 prompt，大 Excel 用 openpyxl 打开要好几秒，所以按（路径, 修改时间, 大小, 长度）缓存"""
    try:
        st_ = p.stat()
        key = (str(p), st_.st_mtime, st_.st_size, n)
    except OSError:
        return ""
    # 大文件不读内容：几十 MB 的 Excel 打开时会把整张共享字符串表读进内存，能吃掉好几 GB 把电脑卡死。
    # 文本类只读开头一段，不受影响
    if st_.st_size > MAX_SUMMARY_MB * 1024 * 1024 and p.suffix.lower() not in TEXT_EXTS | {".py", ".sql", ".csv"}:
        return ""
    if key not in _SUMMARY_CACHE:
        _SUMMARY_CACHE[key] = _summarize(p, n)
    return _SUMMARY_CACHE[key]


def _summarize(p: Path, n: int) -> str:
    ext = p.suffix.lower()
    try:
        if ext == ".py":
            src = _read_text(p)
            doc = re.match(r'\s*(?:"""|\'\'\')(.*?)(?:"""|\'\'\')', src, re.S)
            imports = sorted(set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", src, re.M)))
            defs = re.findall(r"^\s*(?:async\s+)?(?:def|class)\s+(\w+)", src, re.M)
            comments = re.findall(r"^\s*#\s*(.+)", src, re.M)[:5]
            return _clip(f"说明：{doc.group(1).strip() if doc else ''}\n导入：{', '.join(imports[:15])}\n"
                         f"函数/类：{', '.join(defs[:20])}\n注释：{'; '.join(comments)}", n)
        if ext == ".sql":
            src = _read_text(p)
            tables = sorted(set(re.findall(r"\b(?:from|join|into|table)\s+([\w.\"`\[\]]+)", src, re.I)))
            comments = re.findall(r"--\s*(.+)", src)[:5]
            funcs = sorted({f.upper() for f in re.findall(
                r"\b(row_number|rank|dense_rank|lag|lead|sum|count|avg|case|window|partition by|with)\b", src, re.I)})
            return _clip(f"涉及表：{', '.join(tables[:15])}\n用到：{', '.join(funcs)}\n注释：{'; '.join(comments)}", n)
        if ext == ".ipynb":
            nb = json.loads(_read_text(p, 2_000_000))
            md, imports = [], set()
            for cell in nb.get("cells", []):
                src = "".join(cell.get("source", []))
                if cell.get("cell_type") == "markdown":
                    md.append(src)
                else:
                    imports |= set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", src, re.M))
            return _clip(f"导入：{', '.join(sorted(imports)[:15])}\n笔记：{' '.join(md)}", n)
        if ext in {".xlsx", ".xlsm"}:
            import openpyxl
            wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
            parts = []
            for ws in wb.worksheets[:6]:
                header = []
                for row in ws.iter_rows(max_row=5, values_only=True):
                    header = [str(v) for v in row if v not in (None, "")]
                    if len(header) >= 2:
                        break
                parts.append(f"[{ws.title}] {', '.join(header[:15])}")
            wb.close()
            return _clip("工作表/表头：" + " ".join(parts), n)
        if ext == ".csv":
            first = _read_text(p, 4096).splitlines()[:1]
            return _clip("表头：" + (first[0] if first else ""), n)
        if ext == ".docx":
            with zipfile.ZipFile(p) as z:
                return _clip(_xml_text(z, ["word/document.xml"]), n)
        if ext == ".pptx":
            with zipfile.ZipFile(p) as z:
                slides = sorted((x for x in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", x)),
                                key=lambda x: int(re.search(r"\d+", x.rsplit("/", 1)[1]).group()))
                return _clip(_xml_text(z, slides[:10]), n)
        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(p)
            return _clip("\n".join((pg.extract_text() or "") for pg in reader.pages[:3]), n)
        if ext in TEXT_EXTS:
            return _clip(_read_text(p, 20_000), n)
    except Exception:  # noqa: BLE001  读坏文件就当读不了
        return ""
    return ""


# ---------- 读全文切片段（给检索用） ----------
# 摘要只有几百字（导入、函数名、前几条注释），文件深处的内容检索不到。
# 这里按文件结构切：代码按函数 / 类，SQL 按语句，notebook 按单元格，表格按工作表，文档按段落 / 页。

CHUNK_SIZE = 360      # 每段最多字数（太长的段截断）
MAX_CHUNKS = 80       # 每个文件最多切这么多段
_CHUNK_CACHE: dict[tuple, list[str]] = {}


def _pack(parts: list[str], size: int = CHUNK_SIZE) -> list[str]:
    """把小段（段落、行）拼成不超过 size 字的片段；单段太长先按行拆，单行太长按字数切开（不丢后半段）"""
    pieces = []
    for x in parts:
        for line in (x.splitlines() if len(x) > size else [x]):
            line = re.sub(r"[ \t]+", " ", line).strip()
            pieces += [line[i:i + size] for i in range(0, len(line), size)]
    out, cur = [], ""
    for x in pieces:
        if not x:
            continue
        if cur and len(cur) + len(x) + 1 > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n{x}" if cur else x
    if cur:
        out.append(cur)
    return out


def _split_code(src: str, pattern: str) -> list[str]:
    """按顶层定义切代码：pattern 匹配到的行开始一段新的"""
    blocks, cur = [], []
    for line in src.splitlines():
        if re.match(pattern, line) and cur:
            blocks.append("\n".join(cur))
            cur = []
        cur.append(line)
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _long_blocks(blocks: list[str]) -> list[str]:
    """函数 / 语句太长就按行拆成几段，后面几段开头带上第一行（函数签名），检索和看材料时知道是哪个函数"""
    out = []
    for b in blocks:
        if not b.strip():
            continue
        if len(b) <= CHUNK_SIZE:
            out.append(b.strip())
            continue
        head = b.strip().splitlines()[0][:80]
        parts = _pack(b.splitlines())
        out += [parts[0]] + [f"{head} …\n{x}" for x in parts[1:]]
    return out


def file_chunks(p: Path) -> list[str]:
    """读文件全文，按结构切成片段；读不了返回 []。按（路径, 修改时间, 大小）缓存"""
    try:
        st_ = p.stat()
        key = (str(p), st_.st_mtime, st_.st_size)
    except OSError:
        return []
    if st_.st_size > MAX_SUMMARY_MB * 1024 * 1024 and p.suffix.lower() not in TEXT_EXTS | {".csv"}:
        return []
    if key not in _CHUNK_CACHE:
        try:
            chunks = _file_chunks(p)
        except Exception:  # noqa: BLE001  读坏文件就当读不了
            chunks = []
        _CHUNK_CACHE[key] = [c for c in chunks if c.strip()][:MAX_CHUNKS]
    return _CHUNK_CACHE[key]


def _file_chunks(p: Path) -> list[str]:
    ext = p.suffix.lower()
    if ext == ".py":
        return _long_blocks(_split_code(_read_text(p), r"(?:async\s+)?def |class |@|if __name__"))
    if ext in {".js", ".ts", ".java", ".go"}:
        return _long_blocks(_split_code(
            _read_text(p), r"(?:export\s+)?(?:async\s+)?(?:function|class|def|func|public|private)\b"))
    if ext == ".sql":
        # 按分号切语句，语句前面的注释跟着这条语句
        return _long_blocks([s for s in re.split(r";\s*\n", _read_text(p)) if re.search(r"\w", s)])
    if ext == ".ipynb":
        nb = json.loads(_read_text(p, 5_000_000))
        return _pack(["".join(c.get("source", [])) for c in nb.get("cells", [])])
    if ext in {".xlsx", ".xlsm"}:
        import openpyxl
        wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
        out = []
        for ws in wb.worksheets[:20]:
            rows = [" | ".join(str(v) for v in r if v not in (None, "")) for r in ws.iter_rows(max_row=6, values_only=True)]
            out.append(_clip(f"[工作表 {ws.title}]\n" + "\n".join(r for r in rows if r), CHUNK_SIZE))
        wb.close()
        return out
    if ext == ".csv":
        return [_clip("\n".join(_read_text(p, 8192).splitlines()[:6]), CHUNK_SIZE)]
    if ext == ".docx":
        with zipfile.ZipFile(p) as z:
            return _pack(_xml_text(z, ["word/document.xml"]).splitlines())
    if ext == ".pptx":
        with zipfile.ZipFile(p) as z:
            slides = sorted((x for x in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", x)),
                            key=lambda x: int(re.search(r"\d+", x.rsplit("/", 1)[1]).group()))
            return [_clip(f"[第 {i} 页] " + _xml_text(z, [s]), CHUNK_SIZE) for i, s in enumerate(slides[:40], 1)]
    if ext == ".pdf":
        from pypdf import PdfReader
        out = []
        for i, pg in enumerate(PdfReader(p).pages[:30], 1):
            out += _pack([f"[第 {i} 页]"] + (pg.extract_text() or "").splitlines())
        return out
    if ext in TEXT_EXTS:
        return _pack(re.split(r"\n\s*\n", _read_text(p, 300_000)))
    return []


# ---------- 生成 ----------

ROLE_GUIDE = {
    "数据分析师": (
        "突出：业务问题 → 数据获取与清洗（SQL / Python pandas / Excel）→ 分析方法（指标体系、对比、漏斗、"
        "A/B 实验、归因）→ 可视化与汇报（Tableau / Power BI / PPT）→ 业务结论或推动的动作。"
        "动词用「搭建、梳理、分析、定位、输出、推动」这类。核心优势侧重数据工具、指标与业务理解、汇报表达。"),
    "AI 应用工程师": (
        "突出：要解决的场景 → 大模型 API 调用 / Prompt 设计 / RAG / Agent 与工具调用 / 数据处理 → "
        "效果评测与迭代 → 做成可用的脚本、服务或产品。动词用「设计、实现、封装、接入、评测、优化」这类。"
        "核心优势侧重工程实现、LLM 应用能力、把模型能力落地。没有 AI 相关文件时，不要硬套 AI 词汇，"
        "而是写可迁移的编程、自动化、数据处理能力。"),
}

GENERIC_GUIDE = ("按这个岗位在招聘市场上最常见的能力要求来组织材料：突出和岗位直接相关的工具、方法、业务场景和产出，"
                 "动词具体（搭建、分析、实现、推动、优化……）。核心优势写这个岗位最看重、材料里又有支撑的 3-5 项能力。")
_ROLE_KEYWORDS = {"AI 应用工程师": ("ai", "大模型", "llm", "aigc", "agent", "智能体", "rag", "prompt", "算法", "nlp", "机器学习",
                                 "ml", "genai", "machine"),
               "数据分析师": ("数据", "分析", "bi", "商业", "经营", "增长", "数仓", "报表", "指标",
                         "data", "analyst", "analytics", "insights", "reporting")}


def role_guide(role: str) -> str:
    """目标岗位是用户自己填的：名字里像 AI 应用 / 数据分析的用对应写法，其他岗位用通用写法"""
    # 英文字母前后加空格再找，避免「Retail」「Email」里的 ai 被当成 AI
    r = " " + re.sub(r"([a-z]+)", r" \1 ", (role or "").strip().lower()) + " "
    if role in ROLE_GUIDE:
        return ROLE_GUIDE[role]
    for name, words in _ROLE_KEYWORDS.items():
        if any((f" {w} " if w.isascii() else w) in r for w in words):
            return ROLE_GUIDE[name]
    return GENERIC_GUIDE


GEN_PROMPT = """你是严谨的简历顾问。请根据「用户确认是自己做的文件」和「用户的职责说明」，为目标岗位写简历里的项目经历和核心优势。

## 硬性规则
1. 只能依据下面列出的文件和用户说明，不要编造没出现的工具、项目、职责或成果。
   每条经历、每条核心优势、每个技能都要在 src 里标出依据：文件编号（如 F3）或 N（用户的职责说明），可以标多个。
   找不到依据的内容不要写——写了也会被核对出来删掉。技能只写材料里出现过的工具和方法。
2. 职责范围以用户说明为准：用户说自己是执行者 / 只负责一部分，就写「参与」「负责其中 X 部分」，不要写成主导、牵头、带队。
3. 不要编造数字。需要量化但材料里没有的，用「[待补充：xxx]」占位，让用户自己填。
4. 每个项目按三段写，bullets 依次是：
   - 背景（1 条）：要解决什么问题、为什么要做。只写材料或职责说明里看得出来的，看不出来就写「[待补充：项目要解决的问题]」。
   - 方案（1-3 条）：怎么做的，用「动作 + 方法/工具 + 产出」的写法。第一条 label 写「方案」；
     后面几条如果是在讲一个具体难点（如「幻觉控制」「性能优化」），label 写这个难点的 2-6 字短名，否则也写「方案」。
   - 价值（1 条）：带来了什么结果或改变（效率、准确率、用户、业务决策……）。只写材料或职责说明里有的结果；
     没有就写「[待补充：xxx]」占位（如「[待补充：上线后节省的时间 / 使用人数]」），不要用「显著提升」「大幅优化」这类空话凑。
   每条一两句，不超过 80 字；text 里不要再写「背景：」这类前缀，前缀放在 part / label 里。
5. {lang_rule}

## 目标岗位：{role}
{role_guide}

{target}

## 基本信息
- 项目文件夹：{folder_name}
- 公司（推断/用户填写）：{company}
- 项目时间（用户填写，以此为准）：{period}
- 文件修改时间（只作参考，不等于项目时间）：{date_range}

## 用户的职责说明 [N]
{notes}

## 文件统计（仅用户确认的文件）
{stats}

## 材料（按和目标岗位 / JD 的相关程度挑出来的；[F数字] 是文件编号，「说明」是用户对该文件的补充，缩进的是文件内容片段）
{files}

## 输出
只输出一个 JSON，不要其他文字：
{{"projects": [{{"name": "项目名（按内容概括，可按子文件夹/主题拆成 1-4 个项目）", "company": "公司，不确定留空",
  "period": "时间段，如 2024.03 - 2024.08：按用户填写的项目时间写，拆成多个项目时在这个范围内划分，看不出来就都用整段", "role": "在项目中的角色，按用户说明写",
  "bullets": [{{"part": "背景", "text": "……", "src": ["N"]}}, {{"part": "方案", "label": "方案", "text": "……", "src": ["F3"]}}, {{"part": "价值", "text": "……", "src": ["N"]}}]}}],
 "strengths": [{{"text": "3-5 条核心优势，每条先给一个短标签再展开，如「SQL 取数与清洗：……」", "src": ["F1"]}}],
 "skills": [{{"name": "技能关键词", "src": ["F2"]}}],
 "questions": ["为了把简历写得更具体，还需要用户补充的信息，2-4 条"],
 "jd_match": {jd_match_spec}}}"""

TARGET_GENERAL = """## 写法：通用版（面向市面上这类岗位的常见要求）
不针对某一家公司。按招聘市场上「{role}」岗位最常见的要求，挑出材料里最能体现这些能力的内容来写，
用行业通用的说法和关键词（方便过简历筛选），不要用只有某个公司内部才懂的叫法。"""

TARGET_JD = """## 写法：按下面这份 JD 定制
{jd}

定制规则：
1. 先从 JD 里提炼 5-10 条核心要求（技能、工具、业务场景、能力）。
2. 项目经历的取舍和顺序、核心优势、技能关键词，都优先对应这些要求，尽量用 JD 里的说法。
3. 只写材料里有支撑的内容。JD 要求但材料里没有的，不要硬写进经历，放进 jd_match 标成「缺少」。"""

JD_MATCH_SPEC = ('[{{"req": "JD 里的一条核心要求", "status": "有支撑 / 部分支撑 / 缺少", '
                 '"evidence": "对应哪段经历或哪些文件；缺少的写建议怎么补（如准备一个小项目、面试时怎么讲）"}}]')


def period_from_files(files: pd.DataFrame) -> str:
    """文件修改时间的范围，写成「2024.03 - 2024.08」：只是项目时间的初始猜测，界面上让用户改"""
    dr = stats(files).get("date_range") if not files.empty else None
    if not dr or not dr[0]:
        return ""
    a, b = (str(x)[:7].replace("-", ".") for x in dr)
    return a if a == b else f"{a} - {b}"


def retrieval_query(role: str, jd: str, notes: str) -> str:
    """检索用的查询：目标岗位 + 写法要点 + JD（定制时）+ 职责说明（重复一遍，权重更高）"""
    return "\n".join([role, role_guide(role), jd.strip()[:4000], notes, notes])


def build_prompt(folder: str | Path, files: pd.DataFrame, role: str, company: str, notes: str,
                 budget: int = 12_000, period: str = "", jd: str = "") -> tuple[str, dict]:
    """files 是用户确认过的文件（带 note 列）。jd 非空就按这份 JD 定制，否则写通用版。
    返回 (prompt, 用量信息)；用量里的 materials 是交给模型的带编号材料，核对时要用。"""
    root = check_root(folder)
    st_ = stats(files)
    with llm.task("生成项目描述·检索向量"):
        materials, usage = grounding.select_materials(
            root, files, retrieval_query(role, jd, notes), summarize_file, budget=budget, chunker=file_chunks,
            synonyms=load_synonyms(), expand_from="\n".join([role, jd, notes]),
            embedder=llm.embed if llm.settings()["embed_model"] else None)
    text = grounding.materials_text(materials)
    if usage["omitted"]:
        text += f"\n（另有 {usage['omitted']} 个文件和岗位关系不大、因篇幅省略，见上面的统计）"
    lang_rule = ("用英文（English）写 text、strengths、skills、questions、jd_match；part 仍然只能是 背景 / 方案 / 价值 这三个词，"
                 "label 用英文；占位写成「[TBD: xxx]」（代替「[待补充：xxx]」）。" if is_en() else "用简体中文。")
    stat_text = (f"共 {st_['total']} 个文件；按技能：{st_.get('by_skill', {})}；按后缀：{st_.get('by_ext', {})}；"
                 f"按子文件夹：{st_.get('by_folder', {})}")
    dr = st_.get("date_range")
    prompt = GEN_PROMPT.format(
        role=role, role_guide=role_guide(role), folder_name=root.name, company=company or "（未知）", lang_rule=lang_rule,
        date_range=f"{dr[0]} ~ {dr[1]}" if dr else "未知",
        period=period.strip() or "（用户没填，按文件修改时间推断）", notes=notes.strip() or "（用户没有填写，按执行者的口吻保守地写）",
        stats=stat_text, files=text or "（无）",
        target=TARGET_JD.format(jd=jd.strip()[:6000]) if jd.strip() else TARGET_GENERAL.format(role=role),
        jd_match_spec=JD_MATCH_SPEC.replace("{{", "{").replace("}}", "}") if jd.strip() else "[]")
    return prompt, usage | {"chars": len(prompt), "materials": materials}


def _item(x, key: str = "text") -> tuple[str, list[str]]:
    """模型给的一条：{"text": ..., "src": [...]}，也兼容只给了字符串"""
    if isinstance(x, dict):
        return str(x.get(key) or x.get("text") or x.get("name") or ""), grounding._src_ids(x.get("src"))
    return str(x), []


PARTS = ("背景", "方案", "价值")


def _part_bullet(b) -> tuple[str, list[str]]:
    """三段式的一条：{"part": "背景/方案/价值", "label": 短名, "text", "src"} → (「背景：……」, src)。
    模型已经在 text 里写了前缀、或没给 part 的，原样保留"""
    text, src = _item(b)
    text = text.strip()
    if isinstance(b, dict) and text:
        part = str(b.get("part") or "").strip()
        label = str(b.get("label") or "").strip() if part == "方案" else ""
        prefix = (label or t(part)).strip("：: ")   # 英文界面：Background / Approach / Impact
        if prefix and not re.match(r"^[^\s：:\[\]［］]{1,12}[：:]", text):
            text = f"{prefix}{t('：')}{text}"
    return text, src


def generate(prompt: str, thinking: bool = False) -> dict:
    def validate(data: dict) -> None:
        for key in ("projects", "strengths", "skills", "questions", "jd_match"):
            llm.require_list(data, key)
        for i, project in enumerate(data["projects"]):
            if not isinstance(project, dict):
                raise ValueError(f"projects[{i}] 必须是对象")
            llm.require_list(project, "bullets")

    data = llm.chat_json([{"role": "user", "content": prompt}], temperature=0.4, thinking=thinking,
                         task="生成项目描述·生成", validator=validate)
    projects = []
    for p in data["projects"]:
        if isinstance(p, dict):
            bs = [_part_bullet(b) for b in p.get("bullets") or []]
            projects.append({k: str(p.get(k, "") or "") for k in ("name", "company", "period", "role")}
                            | {"bullets": [x for x, _ in bs if x], "bullet_src": [s_ for x, s_ in bs if x]})
    strengths = [_item(x) for x in data.get("strengths") or []]
    skills = [_item(x, "name") for x in data.get("skills") or []]
    return {
        "projects": projects,
        "strengths": [x for x, _ in strengths if x], "strength_src": [s_ for x, s_ in strengths if x],
        "skills": [x for x, _ in skills if x], "skill_src": [s_ for x, s_ in skills if x],
        "questions": [str(x) for x in data.get("questions") or []],
        "jd_match": [{k: str(m.get(k, "") or "") for k in ("req", "status", "evidence")}
                     for m in data.get("jd_match") or [] if isinstance(m, dict)],
    }


# ---------- Markdown 导出 / 旧的简历版本 ----------

def project_markdown(p: dict) -> list[str]:
    """一个项目（项目库的一行，bullets 是一行一条的文本或列表）→ Markdown 行"""
    sep = " | " if is_en() else "｜"
    meta = sep.join(x for x in (p.get("company") or t("个人项目"), p.get("role"), p.get("period")) if x)
    bullets = p.get("bullets") or []
    if isinstance(bullets, str):
        bullets = bullets.splitlines()
    return [f"### {p.get('name') or t('项目')}{sep}{meta}", "", *[f"- {b.strip()}" for b in bullets if b.strip()], ""]


def library_markdown(items: list[dict], strengths: dict[str, list[str]] | None = None,
                     title: str = "") -> str:
    """项目库导出：按目标岗位分组，先核心优势再项目经历"""
    lines = [f"# {title or t('项目库')}", "", "> " + t("导出于 {d}", d=f"{datetime.now():%Y-%m-%d}"), ""]
    strengths = strengths or {}
    roles = list(dict.fromkeys([*(p["target_role"] for p in items), *strengths]))
    for role in roles:
        ps = [p for p in items if p["target_role"] == role]
        lines += [f"## {t(role)}", ""]
        if strengths.get(role):
            lines += [t("**核心优势**"), "", *[f"- {s}" for s in strengths[role]], ""]
        for p in ps:
            lines += project_markdown(p)
    return "\n".join(lines).rstrip() + "\n"


_ROLE_WORDS = re.compile(r"负责|执行|参与|成员|主导|牵头|开发|分析师|工程师|实习|助理|经理|角色")


def _parse_project_heading(heading: str) -> dict:
    """'项目名｜公司｜角色｜时间'（空的部分在生成时被省略）→ 各字段。
    时间按含 4 位年份识别；只剩一段时，像角色就当角色，否则当公司。"""
    parts = [x.strip() for x in re.split(r"[｜|]", heading) if x.strip()]
    name = parts[0] if parts else "项目"
    rest = parts[1:]
    period = next((x for x in reversed(rest) if re.search(r"\d{4}", x)), "")
    rest = [x for x in rest if x != period]
    company = role = ""
    if len(rest) >= 2:
        company, role = rest[0], "｜".join(rest[1:])
    elif rest:
        if _ROLE_WORDS.search(rest[0]):
            role = rest[0]
        else:
            company = rest[0]
    return {"name": name, "company": company, "role": role, "period": period}


def split_markdown(text: str) -> list[dict]:
    """把简历版本的 Markdown 切成块，方便页面上把项目经历做成折叠列表：
    [{"kind": "md", "text": ...}, {"kind": "projects", "title": "## 项目经历", "items": [{name, company, role, period, body}]}]
    只认 '## 项目经历' 下面的 '### ' 小节，其他内容原样返回。"""
    blocks: list[dict] = []
    sections = re.split(r"(?m)^(?=## )", text)
    for sec in sections:
        if not re.match(r"## +项目经历", sec):
            if sec.strip():
                blocks.append({"kind": "md", "text": sec})
            continue
        title, _, body = sec.partition("\n")
        chunks = re.split(r"(?m)^### +", body)
        intro, items = chunks[0], []
        for ch in chunks[1:]:
            heading, _, content = ch.partition("\n")
            items.append(_parse_project_heading(heading) | {"body": content.strip()})
        blocks.append({"kind": "projects", "title": title.strip(), "intro": intro.strip(), "items": items})
    return blocks


def safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip(" ._")
    return name[:60] or "项目"


def old_projects() -> list[dict]:
    """以前存成 resumes/*.md 的版本里的项目，逐条拆出来（项目库风格展示、可导入项目库）"""
    out = []
    for path in list_versions():
        text = path.read_text("utf-8")
        m = re.search(r"目标岗位：\s*([^\s　·]+(?: [^\s　·]+)?)", text)
        target = m.group(1).strip() if m else ""
        for block in split_markdown(text):
            for item in block.get("items", []):
                bullets = [re.sub(r"^[-*•]\s*", "", x).strip() for x in item["body"].splitlines() if x.strip()]
                out.append(item | {"bullets": "\n".join(bullets), "target_role": target, "source": path.name})
    return out


def list_versions() -> list[Path]:
    """以前存成 resumes/*.md 的简历版本（只读展示，不再新建）"""
    if not paths.resume_dir().exists():
        return []
    return sorted(paths.resume_dir().glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
