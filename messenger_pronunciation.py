"""Detect pronunciation-intent Messenger queries and resolve lexicon + audio clips."""
from __future__ import annotations

import re
from typing import Any

from panel_api.services.pronunciation import (
    normalize_pronunciation,
    primary_pronunciation_guide,
)
from panel_api.services.pronunciation_audio import (
    is_speakable_pronunciation,
    manifest_guides_for_labels,
    public_pronunciation_audio_url,
    resolve_pronunciation_with_audio,
)

# Capture the word/phrase after common pronunciation questions.
_PRONUNCIATION_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.I)
    for p in (
        r"how\s+(?:do\s+(?:i|you|we)\s+)?pronounce\s+(.+?)[\?\.!]*$",
        r"how\s+is\s+(.+?)\s+pronounced[\?\.!]*$",
        r"how\s+to\s+pronounce\s+(.+?)[\?\.!]*$",
        r"pronunciation\s+of\s+(.+?)[\?\.!]*$",
        r"(?:what(?:'s|\s+is)\s+)?(?:the\s+)?pronunciation\s+(?:for|of)\s+(.+?)[\?\.!]*$",
        r"^pronounce\s+(.+?)[\?\.!]*$",
    )
)

_VARIANT_FOLLOWUP = re.compile(
    r"^\s*(?:variants|other\s+spellings?|show\s+variants|alt(?:ernate)?\s+spellings?|"
    r"PRON_VARIANTS)\s*[\?\.!]*\s*$",
    re.I,
)

PRON_VARIANTS_PAYLOAD = "PRON_VARIANTS"


def _clean_target(raw: str) -> str:
    s = (raw or "").strip().strip("\"'“”‘’")
    s = re.sub(r"\s+", " ", s)
    # Drop trailing "in woccon" / "in Woccon"
    s = re.sub(r"\s+in\s+woccon\s*$", "", s, flags=re.I).strip()
    return s


def _norm_woccon(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().casefold())


def parse_pronunciation_query(text: str) -> str | None:
    """Return the target word/phrase when text asks how to pronounce something."""
    t = (text or "").strip()
    if not t:
        return None
    for pattern in _PRONUNCIATION_PATTERNS:
        match = pattern.search(t)
        if match:
            target = _clean_target(match.group(1))
            if target and len(target) <= 80:
                return target
    return None


def parse_variant_followup(text: str) -> bool:
    """True when the user asks for spelling variants of the last pronunciation lookup."""
    return bool(_VARIANT_FOLLOWUP.match((text or "").strip()))


def _pronunciation_quality(entry: dict[str, Any]) -> int:
    """Lower is better: prefer clean hyphenated community guides on duplicate rows."""
    pron = (entry.get("pronunciation") or "").strip()
    if not pron:
        return 3
    if re.search(r"\s+or\s+", pron, re.I):
        return 2
    clean = normalize_pronunciation(pron) or pron
    if re.fullmatch(r"[a-z][a-z-]*", clean, re.I):
        return 0
    return 1


def _prefer_lexicon_entry(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Prefer curated base rows, then clean pronunciation guides, for the same gloss."""

    def sort_key(entry: dict[str, Any]) -> tuple[int, int, int, int, str]:
        woccon = (entry.get("woccon") or "").strip()
        simple_woccon = 0 if re.fullmatch(r"[\w-]+", woccon) else 1
        return (
            0 if entry.get("is_base_entry") else 1,
            _pronunciation_quality(entry),
            simple_woccon,
            -len(woccon),
            woccon.lower(),
        )

    return sorted(entries, key=sort_key)[0]


def find_lexicon_entry(lexicon: list[dict[str, Any]], target: str) -> dict[str, Any] | None:
    """Match a lexicon row by Woccon form or English gloss."""
    target = _clean_target(target)
    if not target:
        return None
    tl = target.lower()

    woc_matches = [e for e in lexicon if (e.get("woccon") or "").lower() == tl]
    if woc_matches:
        return _prefer_lexicon_entry(woc_matches)

    eng_matches: list[dict[str, Any]] = []
    for entry in lexicon:
        eng = (entry.get("english") or "").lower()
        if not eng:
            continue
        if eng == tl:
            eng_matches.append(entry)
            continue
        for part in re.split(r"[,;/]", eng):
            if part.strip() == tl:
                eng_matches.append(entry)
                break
    if eng_matches:
        return _prefer_lexicon_entry(eng_matches)

    eng_matches = [e for e in lexicon if tl in (e.get("english") or "").lower()]
    if len(eng_matches) == 1:
        return eng_matches[0]

    woc_matches = [e for e in lexicon if tl in (e.get("woccon") or "").lower()]
    if len(woc_matches) == 1:
        return woc_matches[0]

    return None


def _pronunciation_for_entry(
    lexicon: list[dict[str, Any]], entry: dict[str, Any]
) -> str | None:
    """Guide for this word only, in order:

    1. a clip recorded for this exact word (same Woccon form and English gloss);
    2. the entry's own guide, even before its clip is generated;
    3. guides on other rows with the same Woccon form (soft vs acorns share "roosomme").

    Never a guide from a different form that shares the English gloss: after the
    English-Woccon gold sync, "dog" is Tauh-he and must not borrow Taus-se's clip.
    """
    eng = (entry.get("english") or "").strip()
    woccon = (entry.get("woccon") or "").strip()
    woc_l = woccon.lower()

    def guides(raws: list[str | None]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in raws:
            guide = primary_pronunciation_guide(str(raw).strip()) if raw and str(raw).strip() else None
            if guide and guide.casefold() not in seen:
                seen.add(guide.casefold())
                out.append(guide)
        return out

    raw_own = str(entry.get("pronunciation") or "").strip()
    own = guides([raw_own])

    # 1. A mangled legacy guide ("AY-JAH-OH) or (YAH") yields to the clip recorded for
    #    this exact lexeme. A clean guide is never replaced by a clip for a different guide:
    #    the manifest keeps clips from older data (e.g. a gloss spoken as "there are steps").
    mangled = bool(raw_own) and bool(re.search(r"[()]|\s+or\s+", raw_own, re.I))
    if woccon and eng and (mangled or not own):
        eng_clips = {g.casefold() for g in manifest_guides_for_labels(english=eng)}
        exact = [
            g
            for g in guides(manifest_guides_for_labels(woccon=woccon))
            if g.casefold() in eng_clips and resolve_pronunciation_with_audio(g)
        ]
        if exact and mangled:
            return exact[0]

    # 2. The entry's own guide, with or without a clip yet.
    if own:
        return own[0]

    # 3. Guides on other rows with the same Woccon form, preferring one with a clip.
    candidates = guides(
        [
            row.get("pronunciation")
            for row in lexicon
            if row is not entry and woc_l and (row.get("woccon") or "").strip().lower() == woc_l
        ]
    )
    for guide in candidates:
        if resolve_pronunciation_with_audio(guide):
            return guide
    return candidates[0] if candidates else None


def _variant_note(row: dict[str, Any]) -> str | None:
    excerpt = (row.get("source_excerpt") or "").strip()
    if excerpt:
        one_line = re.sub(r"\s+", " ", excerpt)
        if len(one_line) > 140:
            one_line = one_line[:137].rstrip() + "…"
        return one_line
    short = (row.get("citation_short") or "").strip()
    return short or None


def collect_spelling_variants(
    lexicon: list[dict[str, Any]], entry: dict[str, Any]
) -> list[dict[str, Any]]:
    """Other Woccon spellings for the same teaching gloss (linked variants + peers)."""
    primary_w = _norm_woccon(entry.get("woccon"))
    eng = (entry.get("english") or "").strip().lower()
    entry_id = entry.get("id")
    base_id = entry.get("base_entry_id")
    cluster_id = entry_id if entry.get("is_base_entry") else base_id

    candidates: list[dict[str, Any]] = []
    seen: set[str] = {primary_w} if primary_w else set()

    def consider(row: dict[str, Any]) -> None:
        w = _norm_woccon(row.get("woccon"))
        if not w or w in seen:
            return
        row_eng = (row.get("english") or "").strip().lower()
        linked = bool(
            cluster_id
            and (row.get("id") == cluster_id or row.get("base_entry_id") == cluster_id)
        )
        # Same-form different gloss (soft/acorns) is not a spelling variant.
        if eng and row_eng and row_eng != eng and not linked:
            return
        if w == primary_w:
            return
        seen.add(w)
        candidates.append(row)

    if cluster_id:
        for row in lexicon:
            if row.get("id") == cluster_id or row.get("base_entry_id") == cluster_id:
                if _norm_woccon(row.get("woccon")) == primary_w:
                    continue
                consider(row)

    if eng:
        for row in lexicon:
            if (row.get("english") or "").strip().lower() != eng:
                continue
            if _norm_woccon(row.get("woccon")) == primary_w:
                continue
            consider(row)

    out: list[dict[str, Any]] = []
    for row in candidates:
        woccon = (row.get("woccon") or "").strip()
        if not woccon:
            continue
        guide = None
        raw = (row.get("pronunciation") or "").strip()
        if raw:
            guide = primary_pronunciation_guide(raw) or raw
        audio_url = None
        if guide and is_speakable_pronunciation(guide):
            audio_url = public_pronunciation_audio_url(guide, messenger=True)
        out.append(
            {
                "woccon": woccon,
                "english": (row.get("english") or "").strip() or None,
                "pronunciation": guide,
                "has_audio": bool(audio_url),
                "audio_url": audio_url,
                "note": _variant_note(row),
            }
        )
    out.sort(key=lambda v: (v["woccon"] or "").casefold())
    return out


def resolve_pronunciation_response(
    lexicon: list[dict[str, Any]], target: str
) -> dict[str, Any] | None:
    """
    Resolve pronunciation intent for a target word/phrase.

    Returns None when the target is not in the lexicon (caller may fall back to LLM).
    Otherwise returns keys: woccon, english, pronunciation, audio_url, has_audio,
    and variants (alternate spellings) when present.
    """
    entry = find_lexicon_entry(lexicon, target)
    if not entry:
        return None

    pronunciation = _pronunciation_for_entry(lexicon, entry)
    woccon = (entry.get("woccon") or "").strip()
    english = (entry.get("english") or "").strip()

    audio_url = None
    if pronunciation and is_speakable_pronunciation(pronunciation):
        audio_url = public_pronunciation_audio_url(pronunciation, messenger=True)

    variants = collect_spelling_variants(lexicon, entry)

    return {
        "woccon": woccon,
        "english": english,
        "pronunciation": pronunciation,
        "audio_url": audio_url,
        "has_audio": bool(audio_url),
        "variants": variants,
    }


def pronunciation_variant_quick_replies() -> list[dict[str, str]]:
    """Facebook quick replies for spelling-variant follow-up (title ≤20 chars)."""
    return [
        {
            "content_type": "text",
            "title": "Other spellings",
            "payload": PRON_VARIANTS_PAYLOAD,
        }
    ]


def format_pronunciation_text(result: dict[str, Any]) -> str:
    """Build a Messenger text reply for a resolved pronunciation lookup."""
    woccon = result.get("woccon") or "that word"
    english = result.get("english") or ""
    pronunciation = result.get("pronunciation")
    variants = result.get("variants") or []

    if pronunciation:
        guide = primary_pronunciation_guide(pronunciation) or pronunciation
        lines = [
            f"🔊 **{woccon}**",
        ]
        if english:
            lines.append(f"English: {english}")
        lines.append(f"Pronunciation: {guide}")
        if result.get("has_audio"):
            lines.append("\nHere's a recording you can play.")
        else:
            lines.append(
                "\nI don't have a pre-recorded clip for this guide yet, but you can read the syllables above."
            )
    elif english:
        lines = [
            f"I know **{woccon}** ({english}) in the Woccon vocabulary, "
            "but there isn't a community pronunciation guide recorded for it yet."
        ]
    else:
        lines = [
            f"I know **{woccon}** in the Woccon vocabulary, "
            "but there isn't a pronunciation guide recorded for it yet."
        ]

    if variants:
        names = ", ".join(v["woccon"] for v in variants if v.get("woccon"))
        lines.append(
            f"\nOther spelling variants include {names}. "
            'Tap **Other spellings** or reply "variants" for more.'
        )

    return "\n".join(lines)


def format_variants_followup(result: dict[str, Any]) -> str:
    """Detail alternate spellings from a prior pronunciation resolve."""
    woccon = result.get("woccon") or "that word"
    english = result.get("english") or ""
    variants = result.get("variants") or []
    if not variants:
        label = f"**{woccon}**" + (f" ({english})" if english else "")
        return f"I don't have other spelling variants recorded for {label}."

    head = "Other recorded spellings"
    if english:
        head += f" for **{english}**"
    head += f" (primary form **{woccon}**):"
    lines = [head, ""]
    for v in variants:
        form = v.get("woccon") or "?"
        line = f"• **{form}**"
        guide = v.get("pronunciation")
        if guide:
            line += f" — {guide}"
            if v.get("has_audio"):
                line += " (has audio)"
        note = v.get("note")
        if note:
            line += f"\n  _{note}_"
        lines.append(line)
    lines.append("")
    lines.append(f"Default teaching form remains **{woccon}**.")
    return "\n".join(lines)
