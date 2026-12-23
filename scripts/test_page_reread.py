#!/usr/bin/env python3
"""Tests for the page re-reading workflow (page_reread/). No network, no model calls.

    python scripts/test_page_reread.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from page_reread.apply import apply_matches, check_staging_panel_agree, decide  # noqa: E402
from page_reread.grade import grade_double_read, grade_key, load_key  # noqa: E402
from page_reread.match import Matcher, match_entries, summarize  # noqa: E402
from page_reread.notation import load_sheet  # noqa: E402
from page_reread.prompt import build_reader_prompt  # noqa: E402
from page_reread.readings import Readings  # noqa: E402

FAILS = 0


def check(cond: bool, label: str) -> None:
    global FAILS
    print(("PASS  " if cond else "FAIL  ") + label)
    FAILS += not cond


def test_notation() -> None:
    s = load_sheet("speck1934")
    check(s.clean("hawapą''hǝre") == "hawapą''həre", "ǝ (U+01DD) folds to ə (U+0259)")
    check(s.clean("ka'tʿhere") == "ka'tʿhere", "clean keeps real marks")
    check(s.clean("i·'pa") == "i'·pa", "tick/dot order is normalized")
    check(s.letters("sənų'tcwi'·həre") == s.letters("sənu'tcwi'həre"), "letters() ignores marks")
    check(s.letters("ka'tʿhere") == s.letters("ka't'here"), "ʿ is a mark, not a letter")
    check(s.markclass("ya’p") == s.markclass("ya'p"), "apostrophe styles of the stress tick compare as one class")
    # Speck's key (p. xvi-xvii): ʾ is the glottal stop, never a second stress tick
    check(s.markclass("tuka'ʼehę'ʼ") != s.markclass("tuka''ehę''"), "glottal stop is not a second stress tick")
    check(s.clean("tuka'ʼehę'ʼ") == "tuka'ʾehę'ʾ", "ʼ folds to the glottal-stop sign ʾ")
    check(s.verbatim_in("nú·ne·ʔ", "C nú·ne·ʔ 'blanket'"), "verbatim_in finds an exact copy")
    check(not s.verbatim_in("nu ne ?", "C nú·ne·ʔ 'blanket'"), "verbatim_in rejects a retyped form")
    check(s.same_apart_from_apostrophe_style("wi’ya", "wi'ya"), "curly vs straight apostrophe is style only")
    p = build_reader_prompt(s)
    check("U+0259" in p and "[?]" in p and "1934 book of Catawba texts" in p, "reader prompt carries the sheet")


def _readings(pages: dict) -> Readings:
    r = Readings(load_sheet("speck1934"))
    for p, text in pages.items():
        r.add(p, text)
    return r


def test_match() -> None:
    r = _readings({
        10: "kus     wąsa'     ki'tʿhere     hinų'rəre\ncorn    he said   break         stole him\nitus  itu's\npot   pot",
        11: "yą'tci·we   tukase'   ba'ksęhę'' nu'yą\nwent        pot       big        it is",
    })
    m = Matcher(r)
    def status(form, page=10):
        return m.match_entry({"catawba": form, "english": "x", "source_page": page})
    check(status("kus")["status"] == "unchanged", "identical form -> unchanged")
    check(status("wasa'")["status"] == "marks_differ" and status("wasa'")["proposed"] == "wąsa'", "lost nasal hook -> reading's form")
    check(status("ki’t’here")["status"] == "marks_differ", "’ for ʿ -> marks_differ")
    check(status("hinu'rære")["status"] == "letters_differ" and status("hinu'rære")["proposed"] == "hinų'rəre",
          "legacy æ->ə error is found and fixed")
    check(status("ya'tci'we", 11)["proposed"] == "yą'tci·we", "neighbouring page is searched")
    check(status("zzzzqx")["status"] == "not_found", "absent word -> not_found")
    check(status("hinu'rare")["status"] in ("fuzzy", "marks_differ", "letters_differ"), "near word is not dropped")
    ph = status("ba'ksehe'' nu'ya", 11)
    check(ph["proposed"] == "ba'ksęhę'' nu'yą", "multi-word form matched as a phrase")
    v = status("itus")
    check(v["status"].endswith("+variants") and set(v["variants_on_page"]) == {"itus", "itu's"},
          "same letters with different marks on the page -> +variants")
    s = summarize(match_entries(r, [{"catawba": "kus", "english": "corn", "source_page": 10}]))
    check(s.get("unchanged") == 1, "summarize counts statuses")


def test_decide() -> None:
    base = {"stored": "wasa'", "proposed": "wąsa'", "found_page": 10, "variants_on_page": []}
    check(decide({**base, "status": "marks_differ"})[:2] == ("wąsa'", False), "confident -> applied, not queued")
    check(decide({**base, "status": "marks_differ+variants", "variants_on_page": ["a", "b"]})[1] is True, "variants -> queued")
    check(decide({**base, "status": "fuzzy"})[:2] == ("wasa'", True), "fuzzy -> form kept, queued")
    check(decide({**base, "status": "not_found", "proposed": None})[:2] == ("wasa'", True), "not_found -> form kept, queued")


def test_apply_swap_safe() -> None:
    """Two entries that swap spellings must not capture each other's panel rows."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from panel_api.db import Base, PendingCatawbaLexicon, SourceDocument

    with tempfile.TemporaryDirectory() as td:
        staging = Path(td) / "speck.json"
        entries = [{"catawba": "itu's", "english": "pot"}, {"catawba": "itus", "english": "pot"},
                   {"catawba": "wasa'", "english": "he said"}, {"catawba": "zzz", "english": "x"}]
        staging.write_text(json.dumps({"catawba_entries": entries}, indent=2), encoding="utf-8")
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        sess = sessionmaker(bind=engine)()
        doc = SourceDocument(title="t", source_type="pdf", staging_path=str(staging), status="ready")
        sess.add(doc)
        sess.flush()
        for e in entries:
            sess.add(PendingCatawbaLexicon(source_document_id=doc.id, catawba=e["catawba"], english=e["english"],
                                           pos="noun", status="approved"))
        sess.add(PendingCatawbaLexicon(source_document_id=doc.id, catawba="wasa'", english="he said", pos="noun",
                                       status="approved"))  # duplicate panel row
        sess.commit()
        matches = [
            {"index": 0, "stored": "itu's", "status": "unchanged+variants", "proposed": "itus", "found_page": 46, "variants_on_page": ["itu's", "itus"]},
            {"index": 1, "stored": "itus", "status": "unchanged+variants", "proposed": "itu's", "found_page": 46, "variants_on_page": ["itu's", "itus"]},
            {"index": 2, "stored": "wasa'", "status": "marks_differ", "proposed": "wąsa'", "found_page": 10, "variants_on_page": []},
            {"index": 3, "stored": "zzz", "status": "not_found", "proposed": None, "found_page": None, "variants_on_page": []},
        ]
        res = apply_matches(staging, matches, "test", session=sess)
        agree = check_staging_panel_agree(staging, sess)
        check(agree["equal"], f"staging and panel keys agree after a spelling swap ({agree})")
        rows = sess.query(PendingCatawbaLexicon).all()
        check(sorted(r.catawba for r in rows if r.english == "pot") == ["itu's", "itus"], "swapped pair keeps one row each")
        check(all(r.catawba == "wąsa'" and r.status == "approved" for r in rows if r.english == "he said"),
              "confident fix updates duplicate rows too and keeps status")
        zz = next(r for r in rows if r.english == "x")
        check(zz.status == "pending" and zz.reviewer_notes, "not_found row is queued with a note")
        data = json.loads(staging.read_text())["catawba_entries"]
        check(data[2]["catawba"] == "wąsa'" and data[2]["catawba_prev"] == "wasa'" and data[2]["verification"]["status"] == "verified",
              "staging keeps the previous form and a verification record")
        check(res["panel"].get("duplicate_rows_followed") == 1, "duplicate row counted")


def test_grade() -> None:
    r = _readings({13: "kaya'ʼra   mosa'pəde"})
    with tempfile.TemporaryDirectory() as td:
        kp = Path(td) / "key.json"
        kp.write_text(json.dumps([{"page": "PDF 13 / printed 13", "printed_catawba": "kaya''ra (note)"},
                                  {"page": 13, "printed": "mosa'pəde"}, {"page": 13, "printed": "absent"}]))
        key = load_key(kp)
        g = grade_key(r, key)
        # kaya''ra (key) vs kaya'ʼra (reading): a double tick is not stress + glottal stop
        check(len(key) == 3 and g["exact_markclass"] == 1 and g["letters"] == 2, f"key grading ({g['exact_markclass']}/{g['n']})")
    a = _readings({5: "yą'tci·we  ka'tʿhere"})
    b = _readings({5: "yą'tci·we  ka'there"})
    d = grade_double_read(a, b)
    check(d["agree"] == 1 and d["total"] == 2, "double read counts identical marked words")


def test_review_fields() -> None:
    """apply writes image locations + reviewer choices; a reviewer edit is written back to staging."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from panel_api.db import Base, PendingCatawbaLexicon, SourceDocument
    from panel_api.services.staging_sync import import_catawba_pending_rows, write_back_catawba_edit

    r = _readings({})
    r.add(10, "kus     wąsa'\ncorn    he said", strip=2)
    r.add(10, "itus  itu's\npot   pot", strip=4)
    with tempfile.TemporaryDirectory() as td:
        staging = Path(td) / "src.json"
        entries = [{"catawba": "wasa'", "english": "he said", "source_page": 10},
                   {"catawba": "itus", "english": "pot", "source_page": 10},
                   {"catawba": "kuz", "english": "corn", "source_page": 10}]
        staging.write_text(json.dumps({"catawba_entries": entries}, indent=2), encoding="utf-8")
        matches = match_entries(r, entries)
        check(matches[0]["source_image"]["strip"] == 2 and matches[0]["source_image"]["line"] == 0,
              "match records the strip and line a reading came from")
        check(abs(matches[0]["source_image"]["y0"] - (2 / 6 - 0.03)) < 1e-3, "strip geometry is page fractions")
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        sess = sessionmaker(bind=engine)()
        doc = SourceDocument(title="t", source_type="pdf", staging_path=str(staging), status="ready")
        sess.add(doc)
        sess.flush()
        for e in entries:
            sess.add(PendingCatawbaLexicon(source_document_id=doc.id, catawba=e["catawba"], english=e["english"], pos="noun", status="approved"))
        sess.commit()
        apply_matches(staging, matches, "test", session=sess)
        rows = {x.english: x for x in sess.query(PendingCatawbaLexicon)}
        img = json.loads(rows["pot"].source_image)
        check([v["form"] for v in img.get("variants", [])] == ["itu's", "itus"], "variant choices are stored with the image")
        check(rows["he said"].catawba_prev == "wasa'" and rows["he said"].verification_status == "verified", "row gets previous form and status")
        data = json.loads(staging.read_text())["catawba_entries"]
        check(data[0]["source_image"]["page"] == 10, "staging entry gets the image location")
        # reviewer edits the form: staging must follow, so the next sync neither deletes nor duplicates
        row = rows["pot"]
        old = row.catawba
        row.catawba = "itu's"
        sess.commit()
        check(write_back_catawba_edit(doc, old, "pot", "itu's", "pot", reviewer="r@x"), "edit is written back to staging")
        data = json.loads(staging.read_text())
        check(data["catawba_entries"][1]["catawba"] == "itu's" and data["catawba_entries"][1]["verification"]["status"] == "reviewed",
              "staging entry carries the reviewed form")
        import_catawba_pending_rows(sess, doc, data)
        sess.commit()
        pots = [x for x in sess.query(PendingCatawbaLexicon) if x.english == "pot"]
        check(len(pots) == 1 and pots[0].catawba == "itu's", "staging sync after an edit keeps one row with the edited form")


def test_image_endpoint() -> None:
    """When the local panel DB and the Speck PDF are present, the endpoint returns the strip."""
    import os
    import types
    db_path = ROOT / "data/woccon.db"
    if not db_path.is_file():
        print("SKIP  image endpoint (no local panel DB)")
        return
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from panel_api.db import PendingCatawbaLexicon, get_session_factory
    from panel_api.deps import get_current_user
    from panel_api.router import api_router

    row = get_session_factory()().query(PendingCatawbaLexicon).filter(PendingCatawbaLexicon.source_image.isnot(None)).first()
    if row is None:
        print("SKIP  image endpoint (no rows with image locations)")
        return
    app = FastAPI()
    app.include_router(api_router)
    app.dependency_overrides[get_current_user] = lambda: types.SimpleNamespace(id="t", email="t@local", role="admin", is_active=True)
    resp = TestClient(app).get(f"/api/pending/catawba/{row.id}/source-image")
    if resp.status_code == 404 and "not available" in resp.text:
        print("SKIP  image endpoint (source PDF not on this machine)")
        return
    check(resp.status_code == 200 and resp.headers["content-type"] == "image/png", "source-image endpoint returns a PNG strip")


def test_speck_regression() -> None:
    """When the Dec 2026 Speck run is on disk, the code must reproduce the applied staging file."""
    run = ROOT / "data/page_reread/speck1934_2026-12-20"
    before = ROOT / "data/backups/speck_staging_before_reread_20261220.json"
    applied = ROOT / "woccon_language/catawba_staging/Catawba Language_Speck-CatawbaTexts-1934.pdf.json"
    if not (run.is_dir() and before.is_file()):
        print("SKIP  Speck regression (run data not on this machine)")
        return
    from page_reread.notation import load_sheet_file
    from page_reread.readings import load_readings
    # The Dec 20 run used the sheet as it was then (before Speck's symbol key was read).
    sheet = load_sheet_file(ROOT / "page_reread/sheets/archive/speck1934_2026-12-20.json")
    matches = match_entries(load_readings(run, sheet), json.loads(before.read_text())["catawba_entries"])
    cur = json.loads(applied.read_text())["catawba_entries"]
    same = sum(cur[m["index"]]["catawba"] == decide(m)[0] and cur[m["index"]]["verification"]["status"] == decide(m)[3] for m in matches)
    check(same == len(matches) == 1557, f"Speck regression: {same}/{len(matches)} entries reproduced")


if __name__ == "__main__":
    for t in (test_notation, test_match, test_decide, test_apply_swap_safe, test_review_fields, test_grade, test_image_endpoint, test_speck_regression):
        print(f"-- {t.__name__}")
        t()
    print("\nAll page_reread checks passed." if not FAILS else f"\n{FAILS} check(s) FAILED")
    sys.exit(1 if FAILS else 0)
