#!/usr/bin/env python3
"""Guard rails against invented Woccon words.

1. Word questions are answered from the lexicon; a missing word gets "not documented".
2. Replies from the model that present an undocumented form as Woccon are replaced.

No LLM or models are loaded. Run: python scripts/test_word_guard.py
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from woccon_llama_integration import (  # noqa: E402
    WocconAssistant,
    extract_claimed_forms,
    extract_word_request,
)

failures = 0


def check(ok, label):
    global failures
    failures += not ok
    print(("PASS" if ok else "FAIL"), label)


def assistant():
    d = json.loads((ROOT / "woccon_language/dictionary_unified.json").read_text())
    r = json.loads((ROOT / "woccon_language/rules_unified.json").read_text())
    a = SimpleNamespace(dictionary=d, rules=r)
    a.documented_words, a.chunks = WocconAssistant._build_rag_corpus(a)
    a._verify_classification = lambda t: t
    return a


A = assistant()


def answer(q):
    return WocconAssistant._answer_word_request(A, q)


def guard(reply):
    return WocconAssistant._verify_word_claims_only(A, reply)


# -- which messages count as word requests
for q, want in [
    ("what is the woccon word for fox", "fox"),
    ("What's the Woccon word for fox?", "fox"),
    ("how do you say fox in woccon", "fox"),
    ("what is fox in woccon", "fox"),
    ("translate water into woccon", "water"),
    ("is there a word for computer", "computer"),
    ("what are the suffixes in woccon", None),
    ("tell me about woccon grammar", None),
    ("what does hannatockore mean", None),
    ("hello", None),
]:
    got = extract_word_request(q)
    check(got == want, f"request {q!r} -> {got!r}")

# -- answers come from the lexicon
a = answer("what is the woccon word for fox") or ""
check("tauh-he" in a and "community" in a, f"fox answered from lexicon: {a!r}")
a = answer("how do you say three in woccon") or ""
check("nam" in a.lower(), f"three answered: {a!r}")
a = answer("what is the woccon word for computer") or ""
check("don't have a documented" in a and "computer" in a, f"missing word refused: {a!r}")
a = answer("what is the woccon word for skin") or ""
check("poss" in a or "teep" in a, f"skin answered: {a!r}")
a = answer("what is the woccon word for undressed") or ""
check("don't have a documented Woccon word" in a and "teep" in a, f"partial match listed: {a!r}")
check(answer("what are the suffixes in woccon") is None, "grammar question goes to the normal path")

# -- invented forms in model replies are caught, documented ones pass
bad = [
    "According to the documented Woccon vocabulary by John Lawson, the word for 'fox' is Yuh-weet.",
    "Lawson's word list gives the Woccon word \"zimbaloo\" for fox.",
    "Unfortunately the list is short, but the word for fox is **Yuh-weet**.",
    "'Fox' in Woccon is yuhweet.",
]
good = [
    "The documented Woccon word for 'fox' is tauh-he (community word list).",
    "The word for three is nam mee.",
    "The word for fox is not documented in Lawson's list.",
    "Woccon is Eastern Siouan (Coastal Catawban branch), most closely related to Catawba.",
]
for r in bad:
    out = guard(r)
    check(out != r and "don't have" in out, f"caught: {r[:60]!r} (claimed {extract_claimed_forms(r)})")
for r in good:
    check(guard(r) == r, f"kept: {r[:60]!r} (claimed {extract_claimed_forms(r)})")

print("all passed" if not failures else f"{failures} failed")
sys.exit(1 if failures else 0)
