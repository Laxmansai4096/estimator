"""Text extraction for uploaded client material.

Supported: .pdf .docx .xlsx .xlsm .csv .txt .md .json
If the workbook is the reference estimator (sheet '02 Inputs'), its inputs are also mapped to
delivery-profile values, each with the cell reference as evidence.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any, Dict, Tuple

MAX_BYTES = 25 * 1024 * 1024
MAX_CHARS = 400_000
ALLOWED = {".pdf", ".docx", ".xlsx", ".xlsm", ".csv", ".txt", ".md", ".json"}

# '02 Inputs' cell -> profile field
WORKBOOK_INPUTS = {
    "B8": "tier", "B9": "duration_weeks", "B10": "start_date", "B11": "geography", "B12": "domain",
    "B15": "usecases", "B16": "personas", "B17": "integrations", "B18": "datasources", "B19": "channels",
    "B20": "languages", "B21": "envs", "B22": "components", "B23": "complexity", "B24": "compliance",
    "B25": "security", "B28": "hosting", "B29": "dr_platform", "B30": "region", "B31": "on_prem",
    "B34": "named_users", "B35": "concurrent_users", "B36": "requests_per_day", "B37": "peak_rps",
    "B42": "docs", "B44": "corpus_gb", "B48": "ha_dr",
}


class UnsupportedFile(ValueError):
    pass


def extract(path: Path, original_name: str) -> Tuple[str, Dict[str, Any]]:
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED:
        raise UnsupportedFile(f"Unsupported file type {ext}. Allowed: {', '.join(sorted(ALLOWED))}")
    meta: Dict[str, Any] = {"type": ext}
    if ext == ".pdf":
        text = _pdf(path)
    elif ext == ".docx":
        text = _docx(path)
    elif ext in (".xlsx", ".xlsm"):
        text, profile = _workbook(path)
        if profile:
            meta["profile"] = profile
            meta["workbook"] = workbook_extras(path)
    elif ext == ".csv":
        raw = path.read_text(encoding="utf-8", errors="replace")
        text = "\n".join(" | ".join(r) for r in csv.reader(io.StringIO(raw)))
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
    text = text.strip()
    if len(text) > MAX_CHARS:
        meta["truncated_from"] = len(text)
        text = text[:MAX_CHARS]
    if not text:
        raise UnsupportedFile("No readable text found. Scanned PDFs need OCR before upload.")
    meta["chars"] = len(text)
    return text, meta


def _pdf(path: Path) -> str:
    try:
        import fitz  # PyMuPDF
        with fitz.open(path) as doc:
            return "\n\n".join(f"[page {i + 1}]\n{p.get_text()}" for i, p in enumerate(doc))
    except ImportError:
        import pypdf
        reader = pypdf.PdfReader(str(path))
        return "\n\n".join(f"[page {i + 1}]\n{p.extract_text() or ''}" for i, p in enumerate(reader.pages))


def _docx(path: Path) -> str:
    import docx
    d = docx.Document(str(path))
    parts = []
    for p in d.paragraphs:
        if p.text.strip():
            style = (p.style.name or "").lower() if p.style is not None else ""
            parts.append(("## " if style.startswith("heading") else "") + p.text)
    for t in d.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts)


def _workbook(path: Path) -> Tuple[str, Dict[str, Any]]:
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=False)
    profile: Dict[str, Any] = {}
    parts = []
    if "02 Inputs" in wb.sheetnames:
        ws = wb["02 Inputs"]
        for cell, field in WORKBOOK_INPUTS.items():
            v = ws[cell].value
            if hasattr(v, "isoformat"):  # dates: keep the calendar date only
                v = v.isoformat()[:10]
            if v not in (None, ""):
                profile[field] = {"value": v, "evidence": f"Workbook '02 Inputs'!{cell} ({ws['A' + cell[1:]].value})"}
        brief = "\n".join(f"{ws['A' + str(r)].value}: {ws['B' + str(r)].value}" for r in range(5, 8)
                          if ws["B" + str(r)].value)
        parts.append("--- Sheet: 02 Inputs ---\n" + brief)
        # Clarifications the client already answered in the workbook are client material too.
        if "10 Questions" in wb.sheetnames:
            qa = []
            for row in wb["10 Questions"].iter_rows(min_row=5, values_only=True):
                qid, q, who, ans = (row + (None,) * 10)[0], (row + (None,) * 10)[2], (row + (None,) * 10)[4], (row + (None,) * 10)[7]
                if qid and q and ans not in (None, ""):
                    qa.append(f"{qid} ({who}): {str(q).strip()}\nAnswer: {str(ans).strip()}")
            if qa:
                parts.append("--- Sheet: 10 Questions (client answers) ---\n" + "\n\n".join(qa))
        sheets = ["02 Inputs"]  # an estimator workbook: the rest is model/output, not client requirements
    else:
        sheets = wb.sheetnames
    if not profile:
        for name in sheets:
            ws = wb[name]
            if ws.sheet_state != "visible":
                continue
            lines = []
            for row in ws.iter_rows(values_only=True):
                vals = [str(v).strip() for v in row if v not in (None, "") and not str(v).startswith("=")]
                if vals:
                    lines.append(" | ".join(vals))
                if len(lines) > 3000:
                    break
            if lines:
                parts.append(f"--- Sheet: {name} ---\n" + "\n".join(lines))
    return "\n\n".join(parts), profile


# --------------------------------------------------------------------------- the rest of an estimator workbook
# sheet -> (key, column names in sheet order). Rows start under the header in row 4; column A is the row's ID.
WORKBOOK_SHEETS = {
    "10 Questions": ("questions", ["id", "category", "question", "why", "who", "priority", "default", "answer", "answered_by", "date"]),
    "13 Assumptions": ("assumptions", ["id", "type", "category", "statement", "impact", "owner", "confidence", "status", "correction",
                                       "reviewed_by", "date", "affects_tasks", "affects_components"]),
    "11 Solution": ("sections", ["id", "section", "content", "references", "confidence", "source"]),
    "12 Tech Design": ("components", ["id", "component", "purpose", "technology", "decisions", "interfaces", "data", "scalability",
                                      "security", "failure_modes", "dependencies", "open_items"]),
    "30 Bill of Materials": ("bom", ["id", "category", "component", "purpose", "platform", "sku", "quantity", "unit", "sizing_metric",
                                     "environment", "licence", "note", "source"]),
}
EMPTY = (None, "", "NOT PROVIDED")


def workbook_extras(path: Path) -> Dict[str, Any]:
    """What an estimator workbook holds besides its inputs: its own questions and answers, assumptions and prerequisites,
    solution narrative, technical design, bill of materials and sizing inputs. Read as written; nothing is interpreted."""
    import openpyxl
    from .sizing import INPUTS
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=False)
    out: Dict[str, Any] = {"sizing": {}}
    if "02 Inputs" in wb.sheetnames:
        ws = wb["02 Inputs"]
        for field, spec in INPUTS.items():
            v = ws[spec["cell"]].value
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out["sizing"][field] = v
    for sheet, (key, cols) in WORKBOOK_SHEETS.items():
        rows = []
        if sheet in wb.sheetnames:
            for row in wb[sheet].iter_rows(min_row=5, max_col=len(cols), values_only=True):
                if row[0] in EMPTY:
                    continue
                item = {}
                for name, v in zip(cols, row):
                    if hasattr(v, "isoformat"):
                        v = v.isoformat()[:10]
                    item[name] = "" if v in EMPTY else (v if isinstance(v, (int, float)) else str(v).strip())
                rows.append(item)
        out[key] = rows
    return out
