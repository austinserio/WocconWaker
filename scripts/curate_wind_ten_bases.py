#!/usr/bin/env python3
"""Apply durable wind/ten base curation (same as post-sync hook)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from panel_api.db import get_session_factory, init_db
from panel_api.services.base_vocab_curation import apply_base_vocab_curation


def main() -> int:
    init_db()
    db = get_session_factory()()
    try:
        result = apply_base_vocab_curation(db)
        db.commit()
        print(result)
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
