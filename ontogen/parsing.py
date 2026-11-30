"""Documents -> text chunks, and the competency-question file. Deliberately simple:
production swaps `parse_document` for the existing extraction pipeline."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from .schema import CQ, Chunk

SUPPORTED = {".pdf", ".docx", ".txt", ".md"}
CHUNK_CHARS = 12_000


class ParseError(RuntimeError):
    pass


def parse_document(path: Path, language: str = "fr") -> list[tuple[int, str]]:
    """[(page number, text)]. Raises rather than silently losing a page."""
    ext = path.suffix.lower()
    if ext in {".txt", ".md"}:
        pages = [(1, path.read_text(encoding="utf-8-sig"))]
    elif ext == ".docx":
        pages = [(1, _docx(path))]
    elif ext == ".pdf":
        pages = _pdf(path, language)
    else:
        raise ParseError(f"{path.name} : type non pris en charge (utilisez {', '.join(sorted(SUPPORTED))})")
    empty = [p for p, t in pages if not t.strip()]
    if len(empty) == len(pages):
        raise ParseError(f"{path.name} : aucun texte trouvé")
    return pages


def _pdf(path: Path, language: str) -> list[tuple[int, str]]:
    from liteparse import LiteParse

    lang = {"fr": "fra", "en": "eng", "de": "deu", "es": "spa", "it": "ita"}.get(language, "eng")
    result = LiteParse(ocr_language=lang, output_format="markdown", image_mode="off", quiet=True).parse(str(path))
    return [(p.page_num, p.markdown or p.text or "") for p in result.pages]


def _docx(path: Path) -> str:
    import docx
    from docx.table import Table

    out = []
    for block in docx.Document(str(path)).iter_inner_content():
        if isinstance(block, Table):
            out += [" | ".join(c.text.strip() for c in row.cells) for row in block.rows]
        else:
            out.append(block.text)
    return "\n".join(out)


def chunk_document(doc: str, pages: list[tuple[int, str]], size: int = CHUNK_CHARS) -> list[Chunk]:
    """Pack paragraphs up to `size` characters, remembering the first page."""
    paras: list[tuple[int, str]] = []
    for page, text in pages:
        for p in re.split(r"\n\s*\n", text):
            p = p.strip()
            while len(p) > size:  # a single huge block: split on a line or space
                cut = max(p.rfind("\n", 0, size), p.rfind(" ", 0, size))
                cut = cut if cut > 0 else size
                paras.append((page, p[:cut]))
                p = p[cut:].strip()
            if p:
                paras.append((page, p))
    chunks: list[Chunk] = []
    buf: list[str] = []
    first = length = 0
    for page, p in paras:
        if buf and length + len(p) > size:
            chunks.append(Chunk(id=f"{doc}#{len(chunks) + 1}", doc=doc, page=first, text="\n\n".join(buf)))
            buf, length = [], 0
        if not buf:
            first = page
        buf.append(p)
        length += len(p) + 2
    if buf:
        chunks.append(Chunk(id=f"{doc}#{len(chunks) + 1}", doc=doc, page=first, text="\n\n".join(buf)))
    return chunks


def parse_questions(filename: str, text: str) -> list[CQ]:
    """One question per line, or a CSV with a `question` column (optional `id`)."""
    rows: list[tuple[str | None, str]] = []
    if filename.lower().endswith(".csv"):
        sep = ";" if text.splitlines()[:1] and text.splitlines()[0].count(";") else ","
        reader = csv.DictReader(io.StringIO(text.lstrip("﻿")), delimiter=sep)
        cols = {(c or "").strip().lower(): c for c in reader.fieldnames or []}
        col = next((cols[c] for c in ("question", "cq", "competency_question") if c in cols), None)
        if col is None:
            raise ParseError("le CSV doit avoir une colonne « question »")
        rows = [((r.get(cols["id"]) if "id" in cols else None), r[col] or "") for r in reader]
    else:
        for line in text.lstrip("﻿").splitlines():
            line = re.sub(r"^\s*(?:[-*•]|\d+[.)]|CQ\s*\d+\s*[:.)-])\s*", "", line, flags=re.I).strip()
            if line and not line.startswith("#"):
                rows.append((None, line))
    out, seen = [], set()
    for i, (cid, q) in enumerate(((c, q.strip()) for c, q in rows if q.strip()), 1):
        cid = (cid or f"CQ{i}").strip() or f"CQ{i}"
        if cid in seen:
            raise ParseError(f"identifiant de question en double : « {cid} »")
        seen.add(cid)
        out.append(CQ(id=cid, text=q))
    if not out:
        raise ParseError("aucune question de compétence trouvée")
    return out
