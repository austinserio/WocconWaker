# Local page reader: training plan

Status: **plan, not started** (written Dec 20, 2026). Companion to
[PAGE_REREAD.md](PAGE_REREAD.md), which describes the reading workflow that exists today.

## Goal

A page reader that runs on hardware we control (UIC, or a Mac) and reads scanned linguistic
sources, phonetic marks included, well enough to pass the same calibration gate the Opus
readers pass. Three reasons:

1. **Other languages.** The work is meant to extend past Woccon and Catawba. A reader that
   has to be rented per page does not scale to many communities' archives.
2. **Less demand on hyperscale data centres.** A small local model reading pages on an
   always-on server uses a fraction of the energy and none of the capacity build-out.
3. **Data sovereignty.** Community-held records can be read without leaving the community's
   or project's machines.

Cloud models (Opus readers today) stay in the loop only as **teachers and graders** while the
local reader is being built, and are phased out in favour of human review once it passes.

## The principle: the data and the gate are the asset, the engine is swappable

What makes this sovereign is not one OCR program. It is:

- **verified line images paired with their exact text**, our own training set;
- **a held-out answer key and the calibration gate** (`page_reread/grade.py`), which grade any
  engine (Opus, GPT, a fine-tuned local model, Kraken) against the same standard;
- **notation sheets per source** (`page_reread/sheets/`), which encode each author's conventions.

Any engine that passes the gate on a source can read that source. None that fails can.

## Why the reusable unit is the notation, not the language

Most North American language records from about 1880–1970 (BAE bulletins, IJAL, field
typescripts) use the same Americanist conventions: nasal hook (ą ǫ į ų), raised length dot (·),
glottal stop (ʔ or '), c for "sh", tc for "ch", stress ticks. A reader trained to *see those
marks* on Catawba pages should carry over to Siouan, Muskogean, Algonquian or Iroquoian sources
of the same era. Onboarding a new language should then need a notation sheet, a small answer
key and a short top-up training run, not a new model.

## What we know already (Dec 2026)

| Reader | Nasal hooks kept | Source |
| --- | --- | --- |
| Commercial OCR (Adobe Paper Capture; Internet Archive's engine) | effectively none; Speck's text layer has 0 phonetic characters in 92 pages | Corpus PDFs' embedded text |
| Qwen3.6-27B (UIC, local) | 6/37 | `data/review/qwen_ocr_test_2026-12-19/` |
| Gemma 4 31B (UIC, local) | 18/35 | same |
| Claude Haiku 5.5 | 16/37 | same |
| Claude Sonnet 5.5 | 35/37 | same |
| Claude Opus 5.5, blind, zoomed strips | 38/38 | same; calibration in `data/page_reread/speck1934_2026-12-20/` |

The local models fail mainly by **dropping marks**, not by misreading layout or letters. That is
a narrow, learnable gap, which is why fine-tuning is promising.

## API pilot (Dec 20, 2026)

The API runner (`page_reread/api_reader.py`, `scripts/page_reread_api.py`) ran on UIC with a
dedicated key (`/opt/wocconwaker/secrets/anthropic-reader.env`). Every strip was read twice by
independent calls. Total spent: **$4.16** of a $5 cap.

| Run | Cost / double-read page | Readers agree (marked words) | Lines identical | Answer key (Speck) |
| --- | --- | --- | --- | --- |
| Speck 10 pp, Opus 5.5 medium effort | $0.108 | 643/697 (92%) | 382/471 (81%) | 9/11 and 8/11 |
| Speck 10 pp, high effort | $0.162 | 624/699 (89%) | 403/487 (83%) | 9/11 and 9/11 |
| Gatschet 1900 10 pp (pp. 4-13), medium | $0.118 | 578/665 (87%) | 396/530 (75%) | no key yet |
| Speck pp. 66, 69 at 2x zoom, half-width strips | $0.28 for 24 reads | | | 1 of the 2 misses fixed |

For comparison, this session's clean-context Opus readers scored 20/20 on the Speck key.

What it shows:
- **Cost is not the constraint:** about $0.11 per double-read page, so $100 covers ~900 pages.
- **The misses are systematic.** Both readers wrote a plain tick for Speck's stress tick stacked
  over a length dot (`'·`) in `kərį'·hawe` and `sənų'tcwi'·həre`; high effort did not help, 2x
  zoom fixed one. The scan's native resolution is the limit (the mark is a few pixels).
- **Double-read agreement cannot catch an error both readers share**, so agreement alone must not
  admit training data. Admission needs the answer-key gate per source, plus a targeted check of
  the marks a source is known to blur.

Follow-up test ($0.07): a zoomed single-word crop of the 11 key words, located with the PDF text
layer. 5/11 right. The text layer's word boxes often point at the wrong word, and the one crop that
was certainly the right word (`sənų'tcwi'·həre`, p. 69) still came back with a plain tick. Word
crops do not fix the stacked mark, and judging that mark at the scan's resolution needs a person
(crop in `data/review/speck_stacked_mark_2026-12-20/`). Pilot total: $4.23.

**Local mark detector (prototype, free, Dec 20, 2026):** `page_reread/marks.py`,
`scripts/mark_detector_proto.py`. Classical image processing at the scan's native 600 dpi (the
pilot strips were cut at 300 dpi, throwing away half the detail): split strips into lines, find
the small raised shapes above the letters, group a tick with its dot, measure them.

- Across 92 Speck pages it pairs 2,195 marks with the verified readings; plain ticks, double ticks
  and length dots separate cleanly by shape.
- The stacked tick-over-dot (`'·`) is a tall raised mark whose dot sits ~0.4 x-height into the
  letters, where length dots sit (i-dots sit ~0.2 *above* the letters). 97% of length dots follow
  an i, so the stacked mark is mostly on long i, but it also follows a (`wasa'·pʿ`, `ya'·s`).
- **This session's verified readings miss it too:** of 225 stacked-shape marks in cleanly paired
  lines, the readings wrote 193 as plain ticks. The 20-entry answer key held few of them.
- A shape rule (`is_stacked`) flags 24 stacked marks on the API pilot pages; the API readers wrote
  20 as plain ticks. On a review sheet 19/20 are clearly "!"
  (`data/review/speck_stacked_mark_2026-12-20/flagged_stacked_marks_api_pilot.png`).
- Open question for someone who knows Speck's notation: after i, the i itself looks dotless, so
  the dot could be the length dot (its height says so) or the i's own dot set under the tick.

**All mark types, checked against shape (Dec 20, 2026, free).** Six readings of the 10 pilot pages
(session readers + four API readers) compared word by word, and each mark's shape compared with
what readers wrote:

| Mark | Verdict |
| --- | --- |
| plain tick, double tick, length dot | reliable: readers match the shape 92-100% (session and API high effort) |
| nasal hook | readers agree with each other (2-6% of words differ); not yet checked against shape (it sits below the line) |
| stress on a long vowel: tick over a dot (`'·`, "!") or dot then tick side by side (`·'`) | **the systematic error**: on the pilot pages the API readers wrote a plain tick for ~88%, session readers for ~27% |
| raised commas ʾ / ʿ | readers tell the two apart correctly when they write one (231/237 by bulge direction); whether commas get *dropped or written as ticks* is unsettled: readers disagree with each other on 17-57% of ʾ words, and the detector's comma rule is not good enough yet to judge |

Two of my own intermediate claims were wrong and are retracted: that the "!" dot might be the i's
dot (it sits at length-dot height, and the mark also follows a), and that readers' double ticks
were tick + comma (a measurement bug: overlapping piece boxes; measured on each piece's own
pixels, 93% are two leaning ticks).

Grading gap: the Speck sheet's `apostrophe_class` includes ʾ, so `ʾ` against `'` never counts as an
error. Grade ʾ separately for sources where it is a distinct mark.

**Comma and nasal-hook checks (Dec 22, 2026, free).** `scripts/mark_audit.py` scores readings
against shape and writes review sheets (`data/review/mark_audit_session/`); marks are now judged
piece by piece and English gloss lines are skipped.

- **Stress on a long vowel is confirmed by direct measurement**, not inference: on one line, every i
  keeps its own dot above the letters (-0.6 to -0.15 x-height), and the "!" in `pa'kpi'` has a second
  dot at +0.1 to +0.35, the height of the length dot in `ki·`. The readers' plain tick drops it.
- **Raised commas:** when readers write a comma they pick the right one (ʾ 90%, ʿ 97% agree with
  shape). A few ʾ are written as plain ticks (12 of 117).
- **The double tick `''` is probably a tick plus a raised comma.** Its left piece is a plain tick;
  its right piece is curved (bulge +0.20 vs +0.03 for ticks), thicker and squatter, though it leans
  like a tick. The answer key writes these as `'ʼ` (`kaya'ʼra`, `tuka'ʼehę'ʼ`), i.e. stress plus
  (most likely) a glottal stop; every reader writes `''`. Which symbol Speck meant is in his key to
  symbols (the book's front matter, not in our PDF). Settle that before correcting ~790 of these.
- **Nasal hooks: readers are reliable.** Readers disagree on 2-6% of hooked words, and on review
  sheets the remaining count mismatches are the detector's own errors (bracket bottoms, g/p
  descenders). A hook classifier from 2,951 dips labelled by letter order scores 95% on held-out
  pages, not yet enough to audit hooks automatically.
- **Encoding error found and fixed:** API readers sometimes write the nasal hook as a combining
  cedilla (U+0327), which looks identical. The Speck and default sheets now fold vowel + cedilla into
  the ogonek.

**Speck's key to symbols (Dec 23, 2026)** — front matter pp. xvi-xviii, from the HathiTrust copy
(mdp.39015030696150; local copy `data/review/speck_front_matter/`), now in the sheet's
`symbol_key`:

- `'` stress accent; `ʾ` glottal stop ("So frequent is the sound that I may have overlooked it");
  `ʿ` breath release / aspiration; `·` closed or long vowel; ą ę į ǫ ų nasal vowels.
- "The symbol ['·] indicates a long, accented vowel": the "!" is one symbol, confirmed.
- There is **no doubled stress mark**. The examples `-səre'ʾ = -sre'ʾ`, `senu'ʾ = snu'ʾ` show the
  "double tick" is stress + glottal stop. Every `''` in the Speck readings is wrong: 788 in the
  session readings, 195 staged entries (146 marked verified). Glottal stops are consonants, so this
  matters for correspondences more than the length marks.
- The Speck sheet now describes these marks correctly, folds `ʼ` into `ʾ`, and no longer grades the
  glottal stop as an apostrophe style. The old sheet is archived
  (`page_reread/sheets/archive/speck1934_2026-12-20.json`) so the Dec 20 run still reproduces.
  The Dec 20 calibration (20/20) is superseded.

Next: run the detector over all Speck readings as a correction pass (reader wrote `'`, shape says
`'·`), human-check a sample, then re-match the staged Speck entries.

Superseded idea: a verification pass that crops every word carrying a raised mark at high zoom and asks only
"plain tick, or tick over a dot?" (small images, cheap), then re-grade; a 15+ entry answer key for
Gatschet; no training export until a source passes the gate.

## Phases

### Phase 0: save training pairs as we read (do first)

The re-read pipeline currently keeps one transcription per strip with line numbers, and does
not keep the strip images (they can be re-cut exactly from the PDF and manifest).

- Add a line-detection step per strip (Kraken's `blla` segmenter, or a horizontal projection
  profile for clean typescript) and align detected lines to the reader's lines in order.
  Reject strips where the counts disagree rather than guessing.
- Export `data/training/lines/<source>/` with line PNGs and a `pairs.jsonl`: image path,
  text, source, page, strip, line, notation sheet, verification status, reader agreement.
- **Only trusted lines go in:** lines from a gate-passed run where two blind readers agree, or
  that a human reviewed in the panel. Opus's own errors must not become the model's.
- **Split by page, not by line**, and lock the test pages with a checksum (as
  `data/lawson_holdout_split.json` does), so nothing leaks from test into training.
- Backfill Speck 1934 first (92 pages, one typewriter face, ~3,700 lines).

### Phase 1: finish reading the Catawba sources

Lieber 1858, Gatschet 1900, Matthews 1967, Siebert I and II, Grimm 1987, Aubin 2004, the 1982
Siouan conference proceedings, and the vocabulary pages in Barton, Gallatin and Mills: about
150 pages. Dutta & Kaufman 2020 is typeset in LaTeX and needs no OCR. Expected yield with Speck:
roughly 6,000–8,000 trusted lines across about ten typefaces. See "Teacher options" for who reads.

### Phase 2: baselines on the locked test pages

Grade each candidate with the existing gate (mark-class accuracy ≥ 95% on the answer key, and
nasal-hook recall reported separately):

1. Qwen-VL and Gemma as they are (baseline, already roughly known).
2. **LoRA on a small vision-language model** (e.g. Qwen2.5-VL-7B) trained on the line or strip
   pairs. It already handles layout, interlinear text and tables; it only has to learn the marks.
3. **Kraken** fine-tuned per typeface family. Models are a few megabytes and run on a CPU: the
   lowest-energy option, best for long runs of one typeface.

### Phase 3: synthetic lines if marks are still missed

Render verified forms in period typewriter and letterpress fonts, then degrade them (blur, noise,
uneven ink, skew). This is the standard way to teach rare characters cheaply, and it produces as
many nasal hooks and length dots as we need without more reading.

### Phase 4: promote the local reader

When a candidate passes the gate on a source, it reads that source. Lines it is unsure of
(low token confidence, or disagreement between two sampled readings) go to human review in the
panel, which already shows the page strip next to each reading. Cloud readers are no longer
needed for that source.

### Phase 5: a new language

1. Write a notation sheet for the source.
2. Hand-key an answer key of at least 15 marked entries.
3. Run the local reader; grade it.
4. If it fails, read a few pages with humans (or a teacher), add them to training, top up.

## Hardware

- **UIC** (RTX PRO 5000, 48 GB) is the natural home. A 7B LoRA run takes hours, not days. The
  GPU also serves Policy Tracker's Qwen (`qwen36-llama-server.service`), so training must be
  scheduled around it or pause it with the owner's OK.
- **Mac M1 Pro (32 GB)** can run a 7B vision model for inference (MLX or llama.cpp), and Kraken
  on CPU.
- **Azure GPU VMs are not needed and not available:** the Waccamaw subscription's quota for
  current GPU families (A10, A100, H100) in East US 2 is 0 vCPUs as of Dec 20, 2026.

## Teacher options while the local reader is built

Checked Dec 20, 2026, on the **Waccamaw** Azure subscription (`2fef1120…`, Pay-As-You-Go under
a Microsoft Customer Agreement; Foundry resource `woccon-foundry` in East US 2). Not the
ShockTalk subscription, which is the CLI's default: always pass `--subscription`.

The credits are an **Azure non-profit sponsorship grant** on the Waccamaw billing profile
(`3SNI-LEFM-BG7-PGB`, its own billing account in the Waccamaw tenant). The Dec 2025 grant
($2,000) expired Dec 16, 2026; as of Dec 20 the renewal had not yet posted, so the balance read
$0. Check it again before relying on credits. (The ShockTalk subscription has a separate billing
account and grant; the CLI's default sign-in reads that one, so pass a Waccamaw-scoped token,
e.g. `az account get-access-token --subscription 2fef1120-…`, to the billing API.)
Microsoft's terms say sponsorship credit applies only to first-party Azure
services and not to third-party Marketplace offers. That is why the two models below differ:
Azure OpenAI models are a Microsoft service billed on Azure meters, while Claude on Foundry is
Anthropic's Marketplace offer even when it runs on Azure hardware. Whether the grant covers
Azure OpenAI specifically is not stated anywhere we found; confirm in Cost analysis after a
small run.

| Option | Cost for ~150 pages | Notes |
| --- | --- | --- |
| Opus readers through Claude Code (current) | none beyond the Claude plan | Proven: passes the gate. Limited by session usage; not unattended. |
| Opus 5.5 on Azure Foundry | ~$40 at list price ($4 / $20 per M tokens) | In the East US 2 catalog with quota on this subscription (10,000 for `claude-opus-5-5`, Hosted on Azure and Hosted on Anthropic). **Billed through Azure Marketplace in Claude Consumption Units**, so Azure credits very likely do not cover it and the card on file is charged. No Batches API on Foundry, so no 50% discount. Microsoft lists credit-based, free-trial and student subscriptions as unsupported. |
| Opus 5.5 on the Anthropic API | ~$40, or ~$20 with Batches | Simplest unattended route; not credits. |
| GPT-6.3 Astra on Azure OpenAI | unknown until measured | Microsoft-sold model in the same catalog, so the grant should cover it; not confirmed. **Untested on this notation**: it must pass the gate on the Speck answer key before it teaches anything. |

Commercial OCR services (Azure Document Intelligence, Mistral OCR, Adobe) are not teacher
candidates: they map unknown marks to the nearest Latin letter.

## Risks and open questions

- **Licensing.** Many sources are copyrighted journal scans (JSTOR). Training data stays local
  and git-ignored (`data/` already is). Whether model weights trained on them can be shared with
  other projects needs an answer before release.
- **Typeface spread.** Some sources have only 6–30 pages. Kraken may need synthetic data for
  them; the VLM route may generalise better. Phase 2 decides.
- **Handwriting.** Field notebooks are a different problem; models trained on one writer's hand
  are the standard approach and would be a separate track.
- **Line alignment errors** silently corrupt training data. Phase 0 must reject, not guess.
