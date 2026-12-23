# Verified page re-reading

How to get word forms out of a scanned source **with every phonetic mark intact**, and prove it.
Built Dec 2026 after audits showed the earlier pipeline had corrupted most stored forms.
Verified readings from this workflow are also meant to train a local reader; see
[LOCAL_READER_PLAN.md](LOCAL_READER_PLAN.md).

## Why this exists

| What we found (Dec 19–20, 2026) | Evidence |
|---|---|
| The Rudes 2000 cognate seed was built from Google Drive's PDF→Doc OCR: 46 of 153 printed forms right. | Page-image audit, `woccon_language/cognate_sets/rudes2000_page_audit.json` |
| Local vision models read letters but not nasal hooks: Qwen3.6-27B kept 6/37, Gemma 4 31B 18/35, at best. Prompting moved Qwen from 3 to 6. | Benchmark in `data/review/qwen_ocr_test_2026-12-19/` |
| The second step (a model retyping words from OCR text into JSON) added its own errors: ə→æ, ǫ→q, n→m, words from the neighbouring column, glosses of the neighbouring word. | Catawba spot-check, `data/review/catawba_spotcheck_2026-12-19/` |
| Only ~37% of the 3,890 Catawba entries were exactly right; ~24% had a wrong letter. | same |
| A clean-context Claude Opus reader on zoomed strips matched a careful page reading on 150/153 Rudes forms and 38/38 nasal hooks; on Speck 1934 it matched 20/20 page-checked entries, and two blind readers agreed on 93% of marked words. | `data/page_reread/speck1934_2026-12-20/calibration.json` |

What made the difference, in order: **model** (Opus vs local models), **framing** (zoomed strips,
not whole pages), **copy-don't-retype** (forms are taken verbatim from the reading), **independence**
(clean-context readers that never see answers), and **a calibration gate** before trusting a source.
Prompt wording mattered least; it is still pinned per source so readers use the same characters.

## The workflow

Code: [`page_reread/`](../page_reread). CLI: [`scripts/page_reread.py`](../scripts/page_reread.py).
Reader agent: [`.claude/agents/page-reader.md`](../.claude/agents/page-reader.md). Tests:
`python scripts/test_page_reread.py`.

1. **Notation sheet** — `page_reread/sheets/<id>.json`: which character to write for each printed
   mark, look-alike code points to fold (ǝ→ə, ɑ→a, ·'→'·), known legacy extraction errors (used only to
   *find* corrupted stored words), and calibration thresholds. Copy `default.json` for a new source;
   look at one page first and list every mark it prints. `python scripts/page_reread.py prompt --sheet <id>`
   shows the reader prompt the sheet produces.
2. **Prepare** — cut pages into strips, one isolated folder per reader, plus a double-read folder:
   ```bash
   python scripts/page_reread.py prepare --pdf "<source>.pdf" --sheet <id> \
       --run data/page_reread/<id>_<date> --double-read 10-13,55-58
   ```
   Defaults: 6 strips per page, 300 dpi, 12 pages per reader. Two-page spreads (e.g. Rudes) need the
   page split into columns first (`page_reread.strips.page_strips(x_range=…)`); the CLI cuts full width.
3. **Read** — in Claude Code, run one **page-reader** agent (model opus, fresh context) per reader
   folder, giving it that folder's `TASK.txt`. Run them in parallel; check with
   `python scripts/page_reread.py status --run …`. This uses the Claude plan, not the API. Readers
   must not see the staging file, the panel, or any answer key.
4. **Calibrate** — build an answer key: ≥15 forms a person (or a prior page-image check) read off the
   page, as `[{"page": <pdf page>, "printed": "<form>"}]`. Then:
   ```bash
   python scripts/page_reread.py grade --run … --sheet <id> --key key.json
   ```
   Passes when the key is ≥95% exact (raised marks compared as one class) and the double read agrees
   on ≥90% of marked words. Read the misses: Speck's two "misses" were a look-alike code point (ǝ vs ə),
   which became a fold in the sheet.
5. **Match** — `python scripts/page_reread.py match --run … --sheet <id> --staging <staging.json>`
   writes `<run>/matches.json` and changes nothing. Statuses: `unchanged`, `apostrophe_style`,
   `marks_differ`, `letters_differ` (legacy error undone) — confident; `+variants` (same letters with
   different marks on the page), `fuzzy`, `not_found` — need a person.
6. **Apply** — `python scripts/page_reread.py apply --run … --staging … --method opus_page_reread_<date>`.
   Refuses unless calibration passed. Backs up the staging file to `data/backups/`, replaces confident
   forms (keeping `catawba_prev` and a `verification` record on each entry), and updates the panel's
   Catawba rows: confident ones keep their status; variants, fuzzy and not-found go to **pending** with
   a reviewer note. Back up `data/woccon.db` first. Rows are resolved before any is changed, so
   entries that swap spellings cannot capture each other's rows.

## Reviewing against the page image

Every re-read entry records where it was read: `source_image` on the staging entry and the panel
row (page, strip, line, and the strip's position as fractions of the page), plus `catawba_prev`
(the old OCR form) and `verification_status`. In the panel's **Pending → Catawba** tab each card shows:

- the printed strip, cut from the source PDF on demand (`GET /api/pending/catawba/{id}/source-image?context=0–3`;
  3 = whole page; cached in `data/strip_cache/`). If the PDF is not on the server it is fetched once
  from Drive by the document's `drive_file_id` (needs Drive credentials);
- the page reading next to the old OCR form, and the reviewer note;
- one-click choices when the page prints the word with different marks (`variant_review`) or has a
  close but different word (`needs_review_close_match`), and a box to type the form as printed.

Saving a form also updates the staging entry (`verification.status = reviewed`, old form kept), so the
next staging sync does not delete the edit or re-add the old form as a duplicate. Entries without a
page number (`needs_review_not_found` with no page) have no image; 23 Speck entries are in that state.

Check the gloss as well as the form: a close match can point at the right letters in the wrong place
(Speck "naci·a'tcere 'I am frightened'" was matched to p.30 "naci·ani'tcere 'I am afraid made'";
the printed strip shows the gloss mismatch at once).

## Extraction copy-check

`drive_extract.extract_from_chunk` now marks every Catawba entry with `verbatim_in_source` (is the
form, character for character, in the text the model was given?) and counts `catawba_not_verbatim`
in the file audit. The Catawba prompt says forms must be copied and glosses must be the word's own.
This catches retyping; it cannot catch marks the OCR itself dropped — that is what re-reading is for.

## Status by source (Dec 20, 2026)

| Source | Entries | Re-read | Notes |
|---|---|---|---|
| Rudes 2000 appendices (cognate seed) | 81 sets | by hand + blind Opus check | applied; 12 faint/disputed readings in `data/review/rudes2000_unsure/` |
| Speck 1934 | 1,557 | yes, **calibration superseded (Dec 23)** | applied: 835 verified, 722 pending review. Speck's own symbol key (pp. xvi-xviii) shows two systematic reader errors: `''` is stress + glottal stop (`'ʾ`, 195 staged entries, 146 "verified"), and the tick-over-dot "!" is a long accented vowel (`'·`, mostly read as a plain tick). The sheet is fixed; corrections not yet applied. See docs/LOCAL_READER_PLAN.md. |
| Gatschet 1900, Lieber 1858, Matthews 1967, Gallatin 1836, Siebert 1945, Grimm 1987, Mills 1826, Aubin 2004 | 2,333 | not yet | spot-check error patterns in `data/review/catawba_spotcheck_2026-12-19/`; Dutta & Kaufman 2020 has a text layer — use it instead of re-reading |

Not yet done anywhere: checking English glosses against the gloss lines in the readings.
