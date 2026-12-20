#!/usr/bin/env python3
"""Unit tests for Messenger pronunciation intent detection and lookup."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from messenger_pronunciation import (  # noqa: E402
    find_lexicon_entry,
    format_pronunciation_text,
    parse_pronunciation_query,
    resolve_pronunciation_response,
)


SAMPLE_LEXICON = [
    {
        "woccon": "roosome",
        "english": "Acorns",
        "pronunciation": "rue-sa-may",
        "is_base_entry": True,
    },
    {
        "woccon": "week",
        "english": "Shot",
        "pronunciation": "way ayk",
        "is_base_entry": True,
    },
    {
        "woccon": "hay",
        "english": "Something",
        "pronunciation": None,
        "is_base_entry": True,
    },
]


def test_parse_pronunciation_query():
    assert parse_pronunciation_query("How do I pronounce roosome?") == "roosome"
    assert parse_pronunciation_query("how is roosome pronounced") == "roosome"
    assert parse_pronunciation_query("pronunciation of Acorns") == "Acorns"
    assert parse_pronunciation_query("How to pronounce week") == "week"
    assert parse_pronunciation_query("What is the pronunciation of week?") == "week"
    assert parse_pronunciation_query("pronounce roosome") == "roosome"
    assert parse_pronunciation_query("What does roosome mean?") is None
    assert parse_pronunciation_query("Hello") is None


def test_find_lexicon_entry():
    assert find_lexicon_entry(SAMPLE_LEXICON, "roosome")["english"] == "Acorns"
    assert find_lexicon_entry(SAMPLE_LEXICON, "Acorns")["woccon"] == "roosome"
    assert find_lexicon_entry(SAMPLE_LEXICON, "acorns")["woccon"] == "roosome"
    assert find_lexicon_entry(SAMPLE_LEXICON, "missing") is None


def test_resolve_without_audio():
    result = resolve_pronunciation_response(SAMPLE_LEXICON, "roosome")
    assert result is not None
    assert result["woccon"] == "roosome"
    assert result["pronunciation"] == "rue-sa-may"
    assert result["has_audio"] is False
    assert result["audio_url"] is None


def test_format_text_fallback():
    text = format_pronunciation_text(
        {
            "woccon": "roosome",
            "english": "Acorns",
            "pronunciation": "rue-sa-may",
            "has_audio": False,
        }
    )
    assert "roosome" in text
    assert "rue-sa-may" in text
    assert "pre-recorded clip" in text

    no_guide = format_pronunciation_text(
        {
            "woccon": "hay",
            "english": "Something",
            "pronunciation": None,
            "has_audio": False,
        }
    )
    assert "pronunciation guide" in no_guide.lower()


def test_normalize_multi_alternative():
    from panel_api.services.pronunciation import (
        normalize_pronunciation,
        primary_pronunciation_guide,
        pronunciation_guide_candidates,
    )

    assert normalize_pronunciation("(AY-JAH-OH) or (YAH)") == "(AY-JAH-OH) or (YAH)"
    assert primary_pronunciation_guide("(AY-JAH-OH) or (YAH)") == "AY-JAH-OH"
    assert primary_pronunciation_guide("AY-JAH-OH) or (YAH") == "AY-JAH-OH"
    assert pronunciation_guide_candidates("(AY-JAH-OH) or (YAH)")[0] == "AY-JAH-OH"


def test_resolve_ejau_mangled_only():
    import os

    os.environ["PUBLIC_WEBHOOK_BASE_URL"] = "https://example.test"
    lexicon = [
        {
            "woccon": "ejau",
            "english": "water",
            "pronunciation": "AY-JAH-OH) or (YAH",
        },
    ]
    result = resolve_pronunciation_response(lexicon, "ejau")
    assert result is not None
    # Prefer the clip-backed community guide for this english gloss over a
    # mangled alternative that has no matching audio.
    assert result["pronunciation"] == "ay-jah-oo"
    assert result["has_audio"] is True


def test_resolve_ejau_mangled_guide_without_english_clip_match():
    """When no english/woccon clip matches, still surface the primary mangled guide."""
    import os
    from unittest.mock import patch

    os.environ["PUBLIC_WEBHOOK_BASE_URL"] = "https://example.test"
    lexicon = [
        {
            "woccon": "ejau-unique",
            "english": "not-a-real-gloss-xyz",
            "pronunciation": "AY-JAH-OH) or (YAH",
        },
    ]
    with patch(
        "messenger_pronunciation.manifest_guides_for_labels",
        return_value=[],
    ):
        result = resolve_pronunciation_response(lexicon, "ejau-unique")
    assert result is not None
    assert result["pronunciation"] == "AY-JAH-OH"
    assert result["has_audio"] is False


def test_resolve_water_prefers_ejau_over_eau():
    import json
    from pathlib import Path

    lexicon = json.loads(
        Path("woccon_language/dictionary_unified.json").read_text(encoding="utf-8")
    )["lexicon"]
    result = resolve_pronunciation_response(lexicon, "water")
    assert result is not None
    assert result["woccon"] == "ejau"
    assert result["pronunciation"] == "ay-jah-oo"


def test_resolve_ejau_water_audio():
    import os
    from pathlib import Path

    lexicon = [
        {
            "woccon": "ejau (ay-jah-oo) -or- Ya- (yah) (ay-ja-oo) or (ya)",
            "english": "Water",
            "pronunciation": "(AY-JAH-OH) or (YAH)",
        },
        {
            "woccon": "ejau",
            "english": "water",
            "pronunciation": "ay-jah-oo",
            "is_base_entry": True,
        },
    ]
    os.environ["PUBLIC_WEBHOOK_BASE_URL"] = "https://example.test"
    result = resolve_pronunciation_response(lexicon, "water")
    assert result is not None
    assert result["woccon"] == "ejau"
    assert result["pronunciation"] == "ay-jah-oo"
    assert result["has_audio"] is True
    assert result["audio_url"].startswith("https://example.test/api/pronunciation-audio/h/")
    assert result["audio_url"].endswith(".mp3")
    assert "68e905ba6ac1fa508b6814f81e4e4a16140d82f4" in result["audio_url"]


def test_resolve_soft_from_manifest_when_lexicon_guide_missing():
    """soft/roosomme may lack a guide on the article row; Soft clip still exists."""
    import os

    os.environ["PUBLIC_WEBHOOK_BASE_URL"] = "https://example.test"
    lexicon = [
        {
            "woccon": "roosomme",
            "english": "soft",
            "pronunciation": None,
        },
        {
            "woccon": "roosomme",
            "english": "acorns",
            "pronunciation": "RUE-so-may",
            "is_base_entry": True,
        },
        {
            "woccon": "roosome",
            "english": "Acorns",
            "pronunciation": "rue-sa-may",
            "is_base_entry": True,
        },
    ]
    result = resolve_pronunciation_response(lexicon, "soft")
    assert result is not None
    assert result["woccon"] == "roosomme"
    assert result["english"] == "soft"
    assert result["pronunciation"] == "RUE-so-may"
    assert result["has_audio"] is True
    assert "9fcdea808042beadbd850c1ffbafb30451bb6882" in (result["audio_url"] or "")
    # Same form / other gloss is not a spelling variant.
    assert result.get("variants") == []

    # Unified dictionary row should also resolve after data + fallback fixes.
    import json
    from pathlib import Path

    unified = json.loads(
        Path("woccon_language/dictionary_unified.json").read_text(encoding="utf-8")
    )["lexicon"]
    soft = resolve_pronunciation_response(unified, "soft")
    assert soft is not None
    assert soft["woccon"] == "roosomme"
    assert soft["pronunciation"]
    assert soft["has_audio"] is True
    text = format_pronunciation_text(soft)
    assert "Pronunciation:" in text
    assert "community pronunciation guide recorded" not in text.lower()


def test_spelling_variants_and_followup():
    from messenger_pronunciation import (
        format_variants_followup,
        parse_variant_followup,
        pronunciation_variant_quick_replies,
    )

    assert parse_variant_followup("variants")
    assert parse_variant_followup("Other spellings")
    assert parse_variant_followup("PRON_VARIANTS")
    assert not parse_variant_followup("how do I pronounce water")

    lexicon = [
        {
            "id": "base-water",
            "woccon": "ejau",
            "english": "water",
            "pronunciation": "ay-jah-oo",
            "is_base_entry": True,
        },
        {
            "id": "var-eau",
            "woccon": "eau",
            "english": "water",
            "pronunciation": None,
            "is_base_entry": False,
            "base_entry_id": "base-water",
            "source_excerpt": "Lawson form (Documentation of Woccon Words).",
        },
        {
            "id": "var-ewau",
            "woccon": "ewau",
            "english": "water",
            "pronunciation": None,
            "is_base_entry": False,
            "base_entry_id": "base-water",
        },
    ]
    result = resolve_pronunciation_response(lexicon, "water")
    assert result is not None
    assert result["woccon"] == "ejau"
    forms = {v["woccon"] for v in result["variants"]}
    assert forms == {"eau", "ewau"}

    text = format_pronunciation_text(result)
    assert "Other spelling variants include" in text
    assert "eau" in text and "ewau" in text
    assert 'reply "variants"' in text

    follow = format_variants_followup(result)
    assert "eau" in follow and "ewau" in follow
    assert "Lawson form" in follow
    assert "ejau" in follow

    qrs = pronunciation_variant_quick_replies()
    assert qrs[0]["payload"] == "PRON_VARIANTS"
    assert len(qrs[0]["title"]) <= 20


def main() -> int:
    test_parse_pronunciation_query()
    test_find_lexicon_entry()
    test_resolve_without_audio()
    test_format_text_fallback()
    test_normalize_multi_alternative()
    test_resolve_ejau_mangled_only()
    test_resolve_ejau_mangled_guide_without_english_clip_match()
    test_resolve_water_prefers_ejau_over_eau()
    test_resolve_ejau_water_audio()
    test_resolve_soft_from_manifest_when_lexicon_guide_missing()
    test_spelling_variants_and_followup()
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
