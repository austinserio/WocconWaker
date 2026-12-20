#!/usr/bin/env python3
"""English-Woccon is the authoritative base vocabulary (community + linguists).

Covers the dog/fox case: the doc lists Dog = tauh-he (tah-oo-hay) and Fox = tauh-he, while
Documentation of Woccon Words has dog as tauhhe / Taus-se / tauntsee and fox as tauh-he.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

EW_ROWS = [
    {"woccon": "tauh-he", "english": "Dog", "pronunciation": "tah-oo-hay", "source_section": "main"},
    {"woccon": "tauh-he", "english": "Fox", "pronunciation": None, "source_section": "main"},
    {"woccon": "wittapare", "english": "Sun", "pronunciation": "weet-tah-pah-ray", "source_section": "main"},
    {"woccon": "wittapare", "english": "Moon", "pronunciation": "weet-tah-pah-ray", "source_section": "main"},
    {"woccon": "hauk", "english": "Grass", "pronunciation": "ha-ook", "source_section": "main"},
    {"woccon": "hu", "english": "Come", "pronunciation": "Koontz", "source_section": "main"},
    {"woccon": "ejau", "english": "Water", "pronunciation": "ay-jah-oo", "source_section": "main"},
    # A no-hyphen multi-word guide that is phonetic, not English (House = suuke (soo kay)).
    {"woccon": "suuke", "english": "House", "pronunciation": "soo kay", "source_section": "main"},
    {"woccon": "taus-se ejau", "english": "Seal", "pronunciation": "water dog", "source_section": "main"},
    {"woccon": "Roa", "english": "leader?", "pronunciation": None, "source_section": "possible_words"},
]


class TestEnglishWocconGold(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        import panel_api.config as cfg
        import panel_api.db as dbmod

        self._prev_url = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = f"sqlite:///{Path(self._tmpdir.name) / 'test.db'}"
        cfg.get_settings.cache_clear()
        dbmod._engine = None  # type: ignore[attr-defined]
        dbmod._SessionLocal = None  # type: ignore[attr-defined]
        dbmod.init_db()
        self.db = dbmod.get_session_factory()()

    def tearDown(self) -> None:
        import panel_api.config as cfg
        import panel_api.db as dbmod

        self.db.close()
        if self._prev_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = self._prev_url
        cfg.get_settings.cache_clear()
        dbmod._engine = None  # type: ignore[attr-defined]
        dbmod._SessionLocal = None  # type: ignore[attr-defined]
        self._tmpdir.cleanup()

    def _base(self, woccon: str, english: str, pron: str | None = None, order: int = 0):
        from panel_api.db import CanonicalLexicon
        from panel_api.services.vocab_match import normalize_woccon

        row = CanonicalLexicon(
            woccon=woccon,
            english=english,
            pos="noun",
            pronunciation=pron,
            source="vocab_base",
            woccon_normalized=normalize_woccon(woccon),
            is_base_entry=True,
            sort_order=order,
        )
        self.db.add(row)
        self.db.commit()
        return row

    def _gold(self):
        from panel_api.services import base_vocab

        with patch.object(base_vocab, "fetch_english_woccon_entries", return_value=(list(EW_ROWS), "drive")):
            return base_vocab.apply_english_woccon_gold(self.db, file_id="test-doc")

    def _heads(self):
        from panel_api.db import CanonicalLexicon

        return {
            (r.woccon, r.english.lower()): r
            for r in self.db.query(CanonicalLexicon).filter(CanonicalLexicon.is_base_entry.is_(True))
        }

    def test_dog_and_fox_stay_separate_heads(self):
        self._base("tauhhe", "dog", order=1)
        self._base("Taus-se", "dog", "tah-oo-say", order=2)
        self._base("tauntsee", "dog", order=3)
        fox = self._base("tauh-he", "fox", order=4)
        self._gold()

        heads = self._heads()
        dog = heads[("tauh-he", "dog")]
        self.assertEqual(dog.pronunciation, "tah-oo-hay")
        # Fox keeps its own head and never receives the dog guide by spelling match.
        self.assertEqual(heads[("tauh-he", "fox")].id, fox.id)
        self.assertIsNone(heads[("tauh-he", "fox")].pronunciation)
        # Other dog forms become variants of the English-Woccon form.
        from panel_api.db import CanonicalLexicon

        for form in ("Taus-se", "tauntsee"):
            row = self.db.query(CanonicalLexicon).filter(CanonicalLexicon.woccon == form).one()
            self.assertFalse(row.is_base_entry, form)
            self.assertEqual(row.base_entry_id, dog.id, form)
        # Demotion must not copy Taus-se's sound onto the gold head.
        taus = self.db.query(CanonicalLexicon).filter(CanonicalLexicon.woccon == "Taus-se").one()
        self.assertEqual(taus.pronunciation, "tah-oo-say")

    def test_coarse_old_gloss_folds_under_split_heads(self):
        old = self._base("wittapare", "sun/moon", order=1)
        plus = self._base("hauk", "plus", order=2)
        self._gold()
        heads = self._heads()
        self.assertIn(("wittapare", "sun"), heads)
        self.assertIn(("wittapare", "moon"), heads)
        self.db.refresh(old)
        self.assertFalse(old.is_base_entry)
        # Unrelated gloss with the same spelling is a homograph, not a duplicate.
        self.db.refresh(plus)
        self.assertTrue(plus.is_base_entry)
        self.assertIn(("hauk", "grass"), heads)

    def test_non_phonetic_cells_and_possible_words(self):
        stats = self._gold()
        heads = self._heads()
        self.assertIsNone(heads[("hu", "come")].pronunciation)  # citation, not a guide
        self.assertIsNone(heads[("taus-se ejau", "seal")].pronunciation)  # English gloss
        self.assertEqual(heads[("suuke", "house")].pronunciation, "soo kay")
        self.assertNotIn(("Roa", "leader?"), heads)  # Possible Words stay in staging
        self.assertEqual(stats["source"], "drive")

    def test_rerun_is_stable(self):
        self._base("tauhhe", "dog", order=1)
        self._gold()
        first = {k: (r.id, r.pronunciation) for k, r in self._heads().items()}
        self._gold()
        second = {k: (r.id, r.pronunciation) for k, r in self._heads().items()}
        self.assertEqual(first, second)


    def test_full_sync_twice_is_stable(self):
        """Woccon Words import + English-Woccon gold + curation, run twice: no new rows,
        English-Woccon spellings stay, Woccon Words spellings survive as variants."""
        from panel_api.db import CanonicalLexicon
        from panel_api.services import base_vocab

        ww = [
            {"woccon": "tauhhe", "english": "dog", "pos": "noun"},
            {"woccon": "reheshiwan", "english": "afraid", "pos": "adjective"},
            {"woccon": "pea", "english": "ten", "pos": "numeral"},
            {"woccon": "soone noponne", "english": "ten", "pos": "numeral"},
        ]
        ew = list(EW_ROWS) + [
            {"woccon": "reheshiwau", "english": "Afraid", "pronunciation": "ray-hay-she-wa-oo", "source_section": "main"},
            {"woccon": "soone noponne", "english": "Ten", "pronunciation": "SUE-nay no-po-nay", "source_section": "main"},
        ]

        def run():
            with patch.object(base_vocab, "fetch_vocab_entries", return_value=[dict(r) for r in ww]), patch.object(
                base_vocab, "fetch_english_woccon_entries", return_value=([dict(r) for r in ew], "drive")
            ):
                base_vocab.import_base_vocab(self.db, file_id="ww-doc")
            return {
                r.id: (r.woccon, r.english, r.is_base_entry, r.base_entry_id, r.pronunciation)
                for r in self.db.query(CanonicalLexicon).all()
            }

        first = run()
        second = run()
        self.assertEqual(first, second)
        heads = self._heads()
        self.assertIn(("reheshiwau", "afraid"), heads)
        self.assertIn(("soone noponne", "ten"), heads)
        self.assertEqual(heads[("tauh-he", "dog")].pronunciation, "tah-oo-hay")
        for form, head in (("reheshiwan", "reheshiwau"), ("tauhhe", "tauh-he"), ("pea", "soone noponne")):
            row = self.db.query(CanonicalLexicon).filter(CanonicalLexicon.woccon == form).one()
            self.assertFalse(row.is_base_entry, form)
            parent = self.db.get(CanonicalLexicon, row.base_entry_id)
            self.assertEqual(parent.woccon, head, form)


class TestLookupDoesNotBorrowClips(unittest.TestCase):
    def test_dog_uses_its_own_guide_not_another_forms_clip(self):
        from messenger_pronunciation import resolve_pronunciation_response

        os.environ["PUBLIC_WEBHOOK_BASE_URL"] = "https://example.test"
        lexicon = [
            {"id": "d", "woccon": "Tauh-he", "english": "dog", "pronunciation": "tah-oo-hay", "is_base_entry": True},
            {"id": "t", "woccon": "Taus-se", "english": "dog", "pronunciation": "tah-oo-say", "base_entry_id": "d"},
        ]

        def clips(*, woccon=None, english=None):
            # Manifest has only the old Dog clip, recorded for Taus-se.
            if english and english.lower() == "dog":
                return ["tah-oo-say"]
            if woccon and woccon.lower() == "taus-se":
                return ["tah-oo-say"]
            return []

        with patch("messenger_pronunciation.manifest_guides_for_labels", side_effect=clips):
            result = resolve_pronunciation_response(lexicon, "dog")
        self.assertEqual(result["woccon"], "Tauh-he")
        self.assertEqual(result["pronunciation"], "tah-oo-hay")


if __name__ == "__main__":
    unittest.main(verbosity=1)
