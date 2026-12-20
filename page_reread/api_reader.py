"""Page readers through the Anthropic API, for unattended runs on a server (UIC).

Same job as the clean-context Claude Code readers (``.claude/agents/page-reader.md``): each strip
is transcribed with the source's notation sheet prompt, with no other context. Every strip is
read by two independent calls (reader 1 and reader 2), so each page is double-read and the
calibration gate and training export work exactly as for a session run.

Output layout matches ``strips.prepare_run``: ``run_dir/reader_<k>/{strips,out,PROMPT.txt}`` plus
``manifest.json``; ``calls.jsonl`` logs tokens and cost for every call. Runs are resumable: a strip
with an output file is not read again. A hard ``budget_usd`` cap stops new calls once spent.

The key is read from a file (``--key-file``), never from the environment, so a job cannot pick up
another service's key. See docs/LOCAL_READER_PLAN.md and the "Setting API keys" rule.
"""
from __future__ import annotations

import base64
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence

from .notation import Sheet
from .prompt import build_reader_prompt
from .strips import page_strips

DEFAULT_MODEL = "claude-opus-5-5"
# USD per million tokens. Opus 5.5 list prices; cache writes are 1.25x input for the 5-minute TTL.
PRICES = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
}
USER_TEXT = "Transcribe this strip following the instructions."


def read_key_file(path: Path) -> str:
    """Return the key from an env-style file (``ANTHROPIC_API_KEY=...``) or a bare-key file."""
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("ANTHROPIC_API_KEY="):
            return line.split("=", 1)[1].strip().strip("'\"")
        if line.startswith("sk-ant-"):
            return line
    raise ValueError(f"no ANTHROPIC_API_KEY in {path}")


def call_cost(model: str, usage) -> float:
    p = PRICES.get(model) or PRICES[DEFAULT_MODEL]
    get = (lambda k: getattr(usage, k, 0) or 0) if not isinstance(usage, dict) else (lambda k: usage.get(k, 0) or 0)
    return (get("input_tokens") * p["input"] + get("output_tokens") * p["output"]
            + get("cache_read_input_tokens") * p["cache_read"]
            + get("cache_creation_input_tokens") * p["cache_write"]) / 1_000_000


@dataclass
class Budget:
    """Thread-safe spend tracker. ``reserve`` blocks new calls once the cap would be crossed."""
    cap_usd: float
    est_per_call: float = 0.05
    spent: float = 0.0
    in_flight: int = 0

    def __post_init__(self):
        self._lock = threading.Lock()

    def reserve(self) -> bool:
        with self._lock:
            if self.spent + (self.in_flight + 1) * self.est_per_call > self.cap_usd:
                return False
            self.in_flight += 1
            return True

    def settle(self, cost: float) -> None:
        with self._lock:
            self.in_flight = max(0, self.in_flight - 1)
            self.spent += cost
            # keep the reservation estimate honest once real costs come in
            self.est_per_call = max(self.est_per_call * 0.8 + cost * 0.2, cost)


def prepare_api_run(pdf: Path, run_dir: Path, sheet: Sheet, pages: Sequence[int], *, readers: int = 2,
                    strips_per_page: int = 6, dpi: int = 300, model: str = DEFAULT_MODEL,
                    effort: str = "medium", split: str = "train") -> Dict:
    """Cut strips once into reader_1 and copy them to the other readers; write the manifest.

    Re-running with the same arguments keeps existing outputs (resumable).
    """
    import fitz

    if split not in ("train", "validation", "test"):
        raise ValueError("split must be train, validation or test")
    run_dir = Path(run_dir)
    manifest_path = run_dir / "manifest.json"
    if manifest_path.exists():
        m = json.loads(manifest_path.read_text())
        if sorted(m["pages"]) != sorted(pages) or m.get("sheet") != sheet.id:
            raise FileExistsError(f"{run_dir} holds a different run; use a new run dir")
        return m
    doc = fitz.open(pdf)
    prompt = build_reader_prompt(sheet)
    first = run_dir / "reader_1"
    (first / "strips").mkdir(parents=True, exist_ok=True)
    for p in sorted(pages):
        for n, pix in page_strips(doc, p - 1, strips_per_page, dpi):
            pix.save(str(first / "strips" / f"p{p:03d}_{n}.png"))
    reader_rows = []
    for k in range(1, readers + 1):
        folder = run_dir / f"reader_{k}"
        (folder / "out").mkdir(parents=True, exist_ok=True)
        (folder / "PROMPT.txt").write_text(prompt, encoding="utf-8")
        if k > 1:
            (folder / "strips").mkdir(exist_ok=True)
            for f in (first / "strips").glob("*.png"):
                target = folder / "strips" / f.name
                if not target.exists():
                    target.write_bytes(f.read_bytes())
        reader_rows.append({"reader": k, "folder": str(folder), "pages": sorted(pages), "double_read": k > 1})
    manifest = {
        "engine": "api", "model": model, "effort": effort, "split": split,
        "pdf": str(pdf), "sheet": sheet.id, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "strips_per_page": strips_per_page, "overlap": 0.03, "x_range": [0.0, 1.0], "dpi": dpi,
        "pages": sorted(pages), "double_read_pages": sorted(pages) if readers > 1 else [],
        "readers": reader_rows,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def _one_call(client, model: str, effort: str, prompt: str, image_path: Path, max_tokens: int):
    data = base64.standard_b64encode(image_path.read_bytes()).decode("utf-8")
    return client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": effort},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}},
            {"type": "text", "text": USER_TEXT},
        ]}],
    )


def run_api_readers(run_dir: Path, *, key: str, budget_usd: float, workers: int = 4, max_tokens: int = 16000,
                    client_factory: Optional[Callable] = None, log: Callable[[str], None] = print) -> Dict:
    """Read every pending strip for every reader until done or the budget is reached."""
    run_dir = Path(run_dir)
    m = json.loads((run_dir / "manifest.json").read_text())
    model, effort = m["model"], m["effort"]
    if client_factory is None:
        import anthropic

        client = anthropic.Anthropic(api_key=key, max_retries=4)
    else:
        client = client_factory(key)
    calls_log = run_dir / "calls.jsonl"
    prior = 0.0
    if calls_log.exists():
        for line in calls_log.read_text().splitlines():
            if line.strip():
                prior += json.loads(line).get("cost_usd", 0.0)
    budget = Budget(cap_usd=budget_usd, spent=prior)
    jobs = []
    for r in m["readers"]:
        folder = Path(r["folder"])
        prompt = (folder / "PROMPT.txt").read_text(encoding="utf-8")
        for img in sorted((folder / "strips").glob("*.png")):
            out = folder / "out" / (img.stem + ".txt")
            if not out.exists():
                jobs.append((r["reader"], img, out, prompt))
    # Page by page, both readers of a strip together: if the budget runs out, what finished is
    # whole double-read pages rather than one reader's half of the run.
    jobs.sort(key=lambda j: (j[1].stem, j[0]))
    log(f"{len(jobs)} strip reads pending; already spent ${prior:.2f} of ${budget_usd:.2f}")
    lock = threading.Lock()
    stats = {"done": 0, "skipped_budget": 0, "failed": 0, "refused": 0, "truncated": 0}

    def work(job):
        reader, img, out, prompt = job
        if not budget.reserve():
            with lock:
                stats["skipped_budget"] += 1
            return
        t0 = time.time()
        cost = 0.0
        try:
            resp = _one_call(client, model, effort, prompt, img, max_tokens)
            cost = call_cost(model, resp.usage)
            text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
            row = {"reader": reader, "strip": img.stem, "stop_reason": resp.stop_reason, "cost_usd": round(cost, 6),
                   "seconds": round(time.time() - t0, 1),
                   **{k: getattr(resp.usage, k, 0) or 0 for k in
                      ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}}
            if resp.stop_reason == "end_turn" and text:
                out.write_text(text + "\n", encoding="utf-8")
                key_ = "done"
            elif resp.stop_reason == "refusal":
                key_ = "refused"
            elif resp.stop_reason == "max_tokens":
                key_ = "truncated"
            else:
                key_ = "failed"
        except Exception as e:  # network or API error after the SDK's retries
            row = {"reader": reader, "strip": img.stem, "error": f"{type(e).__name__}: {str(e)[:200]}",
                   "cost_usd": 0.0, "seconds": round(time.time() - t0, 1)}
            key_ = "failed"
        finally:
            budget.settle(cost)
        with lock:
            stats[key_] += 1
            with calls_log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            n = sum(stats.values())
            if n % 10 == 0 or n == len(jobs):
                log(f"  {n}/{len(jobs)} · spent ${budget.spent:.2f}")

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for fut in as_completed([ex.submit(work, j) for j in jobs]):
            fut.result()
    return {**stats, "spent_usd": round(budget.spent, 4), "budget_usd": budget_usd}


def run_cost_summary(run_dir: Path) -> Dict:
    rows = [json.loads(l) for l in (Path(run_dir) / "calls.jsonl").read_text().splitlines() if l.strip()]
    m = json.loads((Path(run_dir) / "manifest.json").read_text())
    ok = [r for r in rows if r.get("stop_reason") == "end_turn"]
    spent = sum(r.get("cost_usd", 0.0) for r in rows)
    pages = len(m["pages"])
    tot = lambda k: sum(r.get(k, 0) for r in ok)
    return {
        "calls": len(rows), "ok": len(ok), "spent_usd": round(spent, 4),
        "per_strip_read_usd": round(spent / len(ok), 4) if ok else None,
        "per_page_double_read_usd": round(spent / pages, 4) if pages else None,
        "avg_output_tokens": round(tot("output_tokens") / len(ok)) if ok else None,
        "avg_input_tokens": round((tot("input_tokens") + tot("cache_read_input_tokens") + tot("cache_creation_input_tokens")) / len(ok)) if ok else None,
        "cache_read_share": round(tot("cache_read_input_tokens") / max(1, tot("input_tokens") + tot("cache_read_input_tokens") + tot("cache_creation_input_tokens")), 3) if ok else None,
        "avg_seconds": round(sum(r.get("seconds", 0) for r in ok) / len(ok), 1) if ok else None,
    }
