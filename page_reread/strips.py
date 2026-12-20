"""Cut PDF pages into zoomed, overlapping horizontal strips, one isolated folder per reader.

Framing matters more than prompting: on Rudes 2000 the same model scored 92/153 on whole spreads
and 106/153 on strips. Six strips per page at ~300 dpi worked for both Rudes and Speck.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from .notation import Sheet
from .prompt import READER_TASK, build_reader_prompt


def page_strips(doc, page_index: int, strips_per_page: int = 6, dpi: int = 300, overlap: float = 0.03,
                x_range: Sequence[float] = (0.0, 1.0)):
    """Yield (n, pixmap) for one page. ``x_range`` selects a column, e.g. (0, 0.505) for a left page."""
    import fitz

    page = doc[page_index]
    rect = page.rect
    h = 1.0 / strips_per_page
    x0, x1 = rect.width * x_range[0], rect.width * x_range[1]
    for n in range(strips_per_page):
        y0 = max(0.0, n * h - overlap)
        y1 = min(1.0, (n + 1) * h + overlap)
        clip = fitz.Rect(x0, rect.height * y0, x1, rect.height * y1)
        yield n, page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), clip=clip, alpha=False)


def prepare_run(
    pdf: Path,
    run_dir: Path,
    sheet: Sheet,
    *,
    pages: Optional[Iterable[int]] = None,
    pages_per_reader: int = 12,
    strips_per_page: int = 6,
    dpi: int = 300,
    double_read_pages: Sequence[int] = (),
    overwrite: bool = False,
) -> Dict:
    """Create ``run_dir/reader_<k>/{strips,out,PROMPT.txt,TASK.txt}`` and ``run_dir/manifest.json``.

    ``pages`` and ``double_read_pages`` are 1-based PDF page numbers. Double-read pages are copied
    into one extra reader folder so a second, independent reader transcribes them.
    """
    import fitz

    run_dir = Path(run_dir)
    if run_dir.exists():
        if not overwrite:
            raise FileExistsError(f"{run_dir} exists; pass overwrite=True to replace it")
        shutil.rmtree(run_dir)
    doc = fitz.open(pdf)
    page_list = sorted(pages) if pages else list(range(1, len(doc) + 1))
    groups: List[List[int]] = [page_list[i:i + pages_per_reader] for i in range(0, len(page_list), pages_per_reader)]
    if double_read_pages:
        groups.append(sorted(double_read_pages))
    prompt = build_reader_prompt(sheet)
    readers = []
    for k, group in enumerate(groups, 1):
        folder = run_dir / f"reader_{k}"
        (folder / "strips").mkdir(parents=True)
        (folder / "out").mkdir()
        (folder / "PROMPT.txt").write_text(prompt, encoding="utf-8")
        (folder / "TASK.txt").write_text(READER_TASK.format(folder=folder), encoding="utf-8")
        for p in group:
            for n, pix in page_strips(doc, p - 1, strips_per_page, dpi):
                pix.save(str(folder / "strips" / f"p{p:03d}_{n}.png"))
        readers.append({"reader": k, "folder": str(folder), "pages": group,
                        "double_read": bool(double_read_pages) and k == len(groups)})
    manifest = {
        "pdf": str(pdf), "sheet": sheet.id, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "strips_per_page": strips_per_page, "overlap": 0.03, "x_range": [0.0, 1.0], "dpi": dpi, "pages": page_list,
        "double_read_pages": sorted(double_read_pages), "readers": readers,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def run_status(run_dir: Path) -> List[Dict]:
    out = []
    for r in json.loads((Path(run_dir) / "manifest.json").read_text())["readers"]:
        f = Path(r["folder"])
        out.append({"reader": r["reader"], "pages": f"{r['pages'][0]}-{r['pages'][-1]}",
                    "done": len(list((f / "out").glob("*.txt"))), "total": len(list((f / "strips").glob("*.png"))),
                    "double_read": r["double_read"]})
    return out
