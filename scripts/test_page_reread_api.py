#!/usr/bin/env python3
"""API page-reader runner: spend cap, resume, refusals, cost and training export, with a fake client.

No network, no key, no spend. Run: python scripts/test_page_reread_api.py
"""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fitz  # noqa: E402

from page_reread.api_reader import (  # noqa: E402
    Budget, call_cost, prepare_api_run, read_key_file, run_api_readers, run_cost_summary,
)
from page_reread.notation import load_sheet  # noqa: E402
from page_reread.training import LOCKED_SHEETS, compare_strips, export_pairs  # noqa: E402

failures = 0


def check(ok, label):
    global failures
    failures += not ok
    print(("PASS" if ok else "FAIL"), label)


class FakeClient:
    """Answers like the Messages API. Reader 2 disagrees on strip p002_1; p003_0 is refused."""

    def __init__(self):
        self.calls = 0
        self.messages = self

    def create(self, **kw):
        self.calls += 1
        assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
        assert kw["output_config"]["effort"] in ("low", "medium", "high")
        img = kw["messages"][0]["content"][0]
        assert img["type"] == "image" and img["source"]["media_type"] == "image/png"
        usage = SimpleNamespace(input_tokens=1200, output_tokens=900, cache_read_input_tokens=700,
                                cache_creation_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="ya·pʾ ką'\nwood fire")],
                               stop_reason="end_turn", usage=usage)


def make_pdf(path: Path, pages: int = 3):
    doc = fitz.open()
    for i in range(pages):
        pg = doc.new_page(width=300, height=420)
        for line in range(12):
            pg.insert_text((20, 30 + line * 30), f"page {i + 1} line {line}")
    doc.save(str(path))


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    pdf = td / "src.pdf"
    make_pdf(pdf)
    sheet = load_sheet("speck1934")
    run = td / "run"

    # key file: env style and bare
    (td / "k1.env").write_text("ANTHROPIC_API_KEY=sk-ant-test-123\n")
    (td / "k2").write_text("sk-ant-test-456\n")
    check(read_key_file(td / "k1.env") == "sk-ant-test-123", "key read from env-style file")
    check(read_key_file(td / "k2") == "sk-ant-test-456", "key read from bare file")

    m = prepare_api_run(pdf, run, sheet, [1, 2, 3], readers=2, dpi=72, effort="medium")
    n_strips = len(list((run / "reader_1" / "strips").glob("*.png")))
    check(n_strips == 18 and len(list((run / "reader_2" / "strips").glob("*.png"))) == 18,
          f"18 strips cut and copied to both readers ({n_strips})")
    check(m["readers"][1]["double_read"] and not m["readers"][0]["double_read"], "reader 2 is the double read")

    # cost
    u = {"input_tokens": 1_000_000, "output_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000,
         "cache_creation_input_tokens": 0}
    check(abs(call_cost("claude-opus-5-5", u) - 24.2) < 1e-9, "cost = $4 in + $20 out + $0.20 cache read per M")

    # budget cap: each fake call costs ~$0.0229; cap $0.20 allows only a few
    fake = FakeClient()
    res = run_api_readers(run, key="sk-ant-test", budget_usd=0.20, workers=1,
                          client_factory=lambda k: fake, log=lambda s: None)
    check(res["skipped_budget"] > 0 and res["spent_usd"] <= 0.20 + 1e-9,
          f"budget cap stops new calls (done {res['done']}, skipped {res['skipped_budget']}, spent ${res['spent_usd']})")

    # resume: higher cap finishes the rest without re-reading finished strips
    before = fake.calls
    res2 = run_api_readers(run, key="sk-ant-test", budget_usd=5.0, workers=3,
                           client_factory=lambda k: fake, log=lambda s: None)
    check(fake.calls - before == 36 - res["done"], f"resume reads only pending strips ({fake.calls - before})")
    done_files = len(list(run.glob("reader_*/out/*.txt")))
    check(done_files == 36, f"all 36 strip reads written ({done_files})")
    s = run_cost_summary(run)
    check(s["ok"] == 36 and s["per_page_double_read_usd"] > 0, f"cost summary {s['per_page_double_read_usd']}/page")

    # refusals and truncation are logged, not written as transcriptions
    class Refuser(FakeClient):
        def create(self, **kw):
            r = super().create(**kw)
            r.stop_reason = "refusal"
            return r
    run_b = td / "run_b"
    prepare_api_run(pdf, run_b, sheet, [1], readers=2, dpi=72)
    rb = run_api_readers(run_b, key="x", budget_usd=1.0, workers=2, client_factory=lambda k: Refuser(),
                         log=lambda s: None)
    check(rb["refused"] == 12 and not list(run_b.glob("reader_*/out/*.txt")), "refused reads write nothing")

    # export: make reader 2 disagree on one strip
    (run / "reader_2" / "out" / "p002_1.txt").write_text("ya·p ką'\nwood fire\n")
    rows = compare_strips(run, sheet)
    check(sum(not r["agreed"] for r in rows) == 1, "one disputed strip detected")
    ex = export_pairs(run, sheet, td / "training")
    pairs = [json.loads(l) for l in (td / "training" / "speck1934" / "pairs.jsonl").read_text().splitlines()]
    check(ex["agreed"] == 17 and ex["disputed"] == 1 and len(pairs) == 17, f"export: {ex['agreed']} agreed, {ex['disputed']} disputed")
    check((td / "training" / "speck1934" / pairs[0]["image"]).exists(), "pair images copied")

    # locked sources and validation splits are never exported
    try:
        export_pairs(run, load_sheet("rudes2000"), td / "training")
        check(False, "locked sheet refused")
    except PermissionError:
        check("rudes2000" in LOCKED_SHEETS, "locked Woccon sheet (rudes2000) refused for training")
    run_v = td / "run_v"
    prepare_api_run(pdf, run_v, sheet, [1], readers=2, dpi=72, split="validation")
    try:
        export_pairs(run_v, sheet, td / "training")
        check(False, "validation split refused")
    except PermissionError:
        check(True, "validation-split run refused for training")

    # budget object
    b = Budget(cap_usd=0.1, est_per_call=0.04)
    check(b.reserve() and b.reserve() and not b.reserve(), "budget reserves within the cap only")

    # different pages in an existing run dir are refused
    try:
        prepare_api_run(pdf, run, sheet, [1], readers=2, dpi=72)
        check(False, "different run refused")
    except FileExistsError:
        check(True, "existing run dir with different pages refused")

print("all passed" if not failures else f"{failures} failed")
sys.exit(1 if failures else 0)
