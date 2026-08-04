# Catawba comparative grammar — automation bands

Comparative evidence only. Never Woccon Commit or bot RAG.

## Phase 3 automation policy

| Band | Condition | Linker / panel behavior |
|------|-----------|-------------------------|
| Auto-suggest high | Same POS, form sim ≥ 0.75, no prefix clash, scholar agree or empty Rudes slot | `recommended_action: approve`; Same word? high |
| Soft-demote | POS clash or gloss_only | `recommended_action: reject`; confidence demoted |
| Prefix-aware | Same stem after morpheme strip | `recommended_action: alias`; prefix_warning |
| Always human | Scholar conflict, App.4 gloss-only, unapproved LLM drafts | `recommended_action: review` |

Nothing auto-writes the cognate seed without panel Approve/Alias.

## Files

- `morphemes.json` — approved prefix/suffix inventory
- `compounds.json` — surface form → components
- `senses.json` — (english, pos, form) sense IDs for homographs
- Pending drafts: `data/catawba_grammar_pending.json`

## Scripts

```bash
python scripts/bootstrap_catawba_grammar.py
python scripts/extract_catawba_grammar.py
python scripts/extract_catawba_grammar.py --clear-pending   # refresh unreviewed only
python scripts/link_catawba_lexicon.py
```

### `--clear-pending` safety

- Drops only rows with `status: pending` in `data/catawba_grammar_pending.json`.
- **Keeps** `approved` / `rejected` history in that file.
- Writes a timestamped copy to `data/backups/catawba_grammar_pending_pre_clear_*.json` before clearing.
- Re-extract then applies junk/affix filters and skips forms already in `morphemes.json`, so the queue can shrink (e.g. ~53 weak `llm_inferred` scraps → ~15 rich `note_extracted` cards). That drop is intentional quality filtering, not a wipe of Approve/Reject decisions.
- Pending file is under gitignored `data/`; do not rely on git to restore it — use the backup.
