#!/usr/bin/env python3
"""Unit tests for durable wind/ten base-vocab curation."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class TestBaseVocabCuration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self._tmpdir.name) / "test.db"
        import panel_api.config as cfg
        import panel_api.db as dbmod

        cfg.get_settings.cache_clear()
        self._prev_url = cfg.get_settings().database_url
        # Point at temp sqlite for isolation.
        object.__setattr__(cfg.get_settings(), "database_url", f"sqlite:///{db_path}")
        # Settings may be frozen — fall back to env override.
        import os

        os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
        cfg.get_settings.cache_clear()
        dbmod._engine = None  # type: ignore[attr-defined]
        dbmod._SessionLocal = None  # type: ignore[attr-defined]
        dbmod.init_db()
        self.db = dbmod.get_session_factory()()

    def tearDown(self) -> None:
        self.db.close()
        import os

        import panel_api.config as cfg
        import panel_api.db as dbmod

        if self._prev_url:
            os.environ["DATABASE_URL"] = self._prev_url
        cfg.get_settings.cache_clear()
        dbmod._engine = None  # type: ignore[attr-defined]
        dbmod._SessionLocal = None  # type: ignore[attr-defined]
        self._tmpdir.cleanup()

    def _add_base(self, woccon: str, english: str, *, pron: str | None = None):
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
        )
        self.db.add(row)
        self.db.flush()
        return row

    def test_swan_after_corrected_to_atter_and_stays_fixed(self) -> None:
        from panel_api.db import CanonicalLexicon
        from panel_api.services.base_vocab_curation import apply_base_vocab_curation
        from panel_api.services.vocab_match import normalize_woccon

        head = self._add_base("atter", "Swan", pron="aht-tayr")
        for form, eng in (("after", "swan"), ("After", "Swan")):
            v = self._add_base(form, eng)
            v.is_base_entry = False
            v.base_entry_id = head.id
        unrelated = self._add_base("after", "later")  # same spelling, different gloss: untouched
        self.db.commit()

        for _ in range(2):  # a re-sync must not bring "after" back
            result = apply_base_vocab_curation(self.db)
            self.db.commit()

        swan_forms = sorted(
            r.woccon for r in self.db.query(CanonicalLexicon).all()
            if (r.english or "").lower() == "swan"
        )
        self.assertEqual(swan_forms, ["atter"])
        self.assertEqual(self.db.get(CanonicalLexicon, unrelated.id).woccon, "after")
        self.assertIn("corrections", result)

    def test_wind_and_ten_policy_and_resync_idempotent(self) -> None:
        from panel_api.db import CanonicalLexicon
        from panel_api.services.base_vocab_curation import apply_base_vocab_curation
        from panel_api.services.vocab_match import normalize_woccon

        self._add_base("Yuncor", "wind", pron="yuh")
        self._add_base("Yuh-hor", "wind", pron="yoo-hor")
        self._add_base("pea", "ten")
        self._add_base("soone noponne", "ten", pron="SUE-nay no-po-nay")
        self._add_base("Sonne", "ten")
        self.db.commit()

        apply_base_vocab_curation(self.db)
        self.db.commit()

        yuh = (
            self.db.query(CanonicalLexicon)
            .filter(
                CanonicalLexicon.is_base_entry.is_(True),
                CanonicalLexicon.woccon_normalized == normalize_woccon("yuh"),
            )
            .one()
        )
        self.assertEqual(yuh.english, "wind")
        self.assertEqual((yuh.pronunciation or "").lower(), "yuh")

        yuncor = (
            self.db.query(CanonicalLexicon)
            .filter(CanonicalLexicon.woccon_normalized == normalize_woccon("Yuncor"))
            .one()
        )
        self.assertFalse(yuncor.is_base_entry)
        self.assertEqual(yuncor.base_entry_id, yuh.id)
        self.assertIsNone(yuncor.pronunciation)

        yuh_hor = (
            self.db.query(CanonicalLexicon)
            .filter(CanonicalLexicon.woccon_normalized == normalize_woccon("Yuh-hor"))
            .one()
        )
        self.assertTrue(yuh_hor.is_base_entry)
        self.assertEqual(yuh_hor.english, "wind blowing")

        # English-Woccon (Ten= soone noponne) is the teaching head; pea is a linked variant.
        soone = (
            self.db.query(CanonicalLexicon)
            .filter(
                CanonicalLexicon.is_base_entry.is_(True),
                CanonicalLexicon.woccon_normalized == normalize_woccon("soone noponne"),
                CanonicalLexicon.english == "ten",
            )
            .one()
        )
        self.assertEqual(soone.pronunciation, "SUE-nay no-po-nay")
        pea = (
            self.db.query(CanonicalLexicon)
            .filter(CanonicalLexicon.woccon_normalized == normalize_woccon("pea"))
            .one()
        )
        self.assertFalse(pea.is_base_entry)
        self.assertEqual(pea.base_entry_id, soone.id)
        self.assertIn("Rudes/Carter", pea.source_excerpt or "")
        sonne = (
            self.db.query(CanonicalLexicon)
            .filter(CanonicalLexicon.woccon_normalized == normalize_woccon("Sonne"))
            .one()
        )
        self.assertEqual(sonne.base_entry_id, soone.id)

        # Simulate Doc sync re-promoting protected forms as bases.
        yuncor.is_base_entry = True
        yuncor.base_entry_id = None
        pea.is_base_entry = True
        pea.base_entry_id = None
        yuh_hor.english = "wind"
        self.db.commit()

        apply_base_vocab_curation(self.db)
        self.db.commit()

        self.db.refresh(yuncor)
        self.db.refresh(pea)
        self.db.refresh(soone)
        self.db.refresh(yuh_hor)
        self.assertFalse(yuncor.is_base_entry)
        self.assertEqual(yuncor.base_entry_id, yuh.id)
        self.assertTrue(soone.is_base_entry)
        self.assertFalse(pea.is_base_entry)
        self.assertEqual(pea.base_entry_id, soone.id)
        self.assertEqual(yuh_hor.english, "wind blowing")


def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestBaseVocabCuration)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
