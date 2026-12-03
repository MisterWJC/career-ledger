"""Render resumes to HTML and PDF, and check the PDF against the source (L009)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import unicodedata
from importlib import resources
from pathlib import Path

from jinja2 import Environment, select_autoescape

from .checks import Finding
from .schema import Resume
from .workspace import Workspace

RULE = "L009"
LABELS = {
    "en": {"summary": "Summary", "skills": "Skills", "experience": "Experience", "education": "Education"},
    "zh": {"summary": "个人概述", "skills": "核心技能", "experience": "工作经历", "education": "教育背景"},
}
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def to_html(resume: Resume, annotate: bool = False) -> str:
    source = resources.files("career_ledger").joinpath("templates/resume.html.j2").read_text(encoding="utf-8")
    env = Environment(autoescape=select_autoescape(default=True), trim_blocks=True, lstrip_blocks=True)
    labels = LABELS.get(resume.language, LABELS["en"])
    return env.from_string(source).render(resume=resume, labels=labels, annotate=annotate)


def find_chrome() -> str | None:
    """Return a Chrome or Chromium binary. CHROME_BIN overrides the search."""
    candidates = [os.environ.get("CHROME_BIN"), "google-chrome", "chromium", "chromium-browser", "chrome", MAC_CHROME]
    for name in candidates:
        if name and (shutil.which(name) or Path(name).exists()):
            return shutil.which(name) or name
    return None


def to_pdf(html_path: Path, pdf_path: Path, chrome: str) -> None:
    cmd = [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}"]
    if os.environ.get("CI"):
        cmd.append("--no-sandbox")
    subprocess.run(cmd + [html_path.resolve().as_uri()], check=True, capture_output=True, timeout=120)


def _squash(text: str) -> str:
    """Normalize text for comparison. PDF extraction returns ligatures and compatibility forms of CJK characters."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def check_pdf(ws: Workspace, file: str, pdf_path: Path) -> list[Finding]:
    """L009: every source text appears in the PDF, and the PDF stays within the page limit."""
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    pdf_text = _squash("".join(page.extract_text() or "" for page in reader.pages))
    out = []
    if len(reader.pages) > ws.config.max_pages:
        out.append(Finding(RULE, file, "pdf", f"{len(reader.pages)} pages, the limit is {ws.config.max_pages}"))
    for location, text in ws.texts(file):
        if _squash(text) not in pdf_text:
            out.append(Finding(RULE, file, location, "the text is missing from the rendered PDF"))
    return out


def render_all(ws: Workspace, out_dir: Path, pdf: bool, annotate: bool) -> tuple[list[Path], list[Finding]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    chrome = find_chrome() if pdf else None
    if pdf and not chrome:
        raise RuntimeError("no Chrome or Chromium found; set CHROME_BIN or render without --pdf")
    written: list[Path] = []
    findings: list[Finding] = []
    for file, resume in ws.resumes.items():
        html_path = out_dir / (Path(file).stem + ".html")
        html_path.write_text(to_html(resume, annotate), encoding="utf-8")
        written.append(html_path)
        if chrome:
            pdf_path = html_path.with_suffix(".pdf")
            to_pdf(html_path, pdf_path, chrome)
            written.append(pdf_path)
            findings += check_pdf(ws, file, pdf_path)
    return written, findings
