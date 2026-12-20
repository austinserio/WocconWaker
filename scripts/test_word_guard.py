#!/usr/bin/env python3
"""Guard rails against invented Woccon words.

1. Word questions ("word for X", "what does X mean") get an exact lexicon lookup at the top of
   the model's context, including "NOT documented" when there is no entry.
2. The model's reply must agree with the lookup; otherwise it is replaced with the documented
   answer.
3. Replies that present an undocumented form as Woccon are replaced.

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
    extract_meaning_request,
    strip_internal_markers,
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


def lookup(q):
    return WocconAssistant._lexicon_lookup(A, q)


def enforce(reply, q):
    return WocconAssistant._enforce_lookup(A, reply, lookup(q))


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

# -- meaning questions
for q, want in [
    ("what does hannatockore mean", "hannatockore"),
    ("What does 'tauh-he' mean?", "tauh-he"),
    ("meaning of ejau", "ejau"),
    ("what is the word for fox", None),
]:
    got = extract_meaning_request(q)
    check(got == want, f"meaning request {q!r} -> {got!r}")

# -- the lookup the model sees
L = lookup("what is the woccon word for fox")
check(L and any("tauh-he" in c for c in L["context"]), f"fox lookup in context: {L and L['context']}")
L = lookup("what is the woccon word for computer")
check(L and not L["entries"] and "NO documented" in L["context"][0], "computer lookup says not documented")
L = lookup("what is the woccon word for undressed")
check(L and not L["entries"] and any("teep" in c for c in L["context"]), "partial lookup lists teep")
L = lookup("what does hannatockore mean")
check(L and L["entries"] and "fox-skin" in L["entries"][0]["english"].lower(), "hannatockore -> fox-skin")
L = lookup("what does zimbaloo mean")
check(L and not L["entries"] and "NOT a documented" in L["context"][0], "unknown form flagged")
check(lookup("tell me about woccon grammar") is None, "non-word question has no lookup")

# -- the model's reply must agree with the lookup
q = "what is the woccon word for fox"
r = "Great question! The Woccon word for fox is tauh-he, from the community word list."
check(enforce(r, q) == r, "model reply with the documented form is kept")
r = "Foxes were important in coastal Carolina culture, but I'm not sure of the word."
out = enforce(r, q)
check("tauh-he" in out and out != r, f"reply missing the form is replaced: {out!r}")
q = "what does hannatockore mean"
r = "Hannatockore means fox-skin; it appears in the community list."
check(enforce(r, q) == r, "meaning reply with the gloss is kept")
r = "Hannatockore is a Woccon word related to animals."
out = enforce(r, q)
check("fox-skin" in out.lower() and out != r, f"meaning reply missing the gloss is replaced: {out!r}")
q = "what is the woccon word for computer"
r = "There's no documented Woccon word for computer; it's a modern concept."
check(enforce(r, q) == r and guard(r) == r, "honest 'not documented' reply is kept")
r = "The Woccon word for computer is tekko-wah."
check(guard(r) != r, "invented word for an undocumented concept is caught")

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

# -- refusals may name the asked form; vocabulary lists lose invented items
q = "what does zimbaloo mean"
r = "\u201czimbaloo\u201d is not a documented Woccon word, so I can't give a meaning for it."
check(WocconAssistant._verify_word_claims_only(A, r, question=q) == r, "refusal naming the asked form is kept")
r = 'The Woccon word "zimbaloo" means fox.'
check(WocconAssistant._verify_word_claims_only(A, r, question=q) != r, "claim about the asked form is still caught")
q = "what words are there for animals?"
r = ("Here are some Woccon words for animals:\n\n1. **Tauh-he** - Fox\n2. **D\u00e1pa** - (Wild) animal\n"
     "3. **Hannatockore** - Fox-skin\n4. **Tocco** - possibly bear\n\nAsk me about any of them.")
out = WocconAssistant._verify_word_claims_only(A, r, question=q)
check("Tauh-he" in out and "Hannatockore" in out, "documented list items kept")
check("D\u00e1pa" not in out and "Tocco" not in out and "left out 2 items" in out, f"invented list items dropped: {out!r}")
r = "Woccon grammar has:\n1. **Suffixes** - added to roots\n2. **Prefixes** - mark person"
check(WocconAssistant._verify_word_claims_only(A, r, question="tell me about woccon grammar") == r,
      "lists in non-vocabulary answers are left alone")

# -- internal markers never reach users
r = 'LEXICON LOOKUP: there is NO documented Woccon word for "mother".\n\n1. **Fox**: tauh-he [Community]'
out = strip_internal_markers(r)
check("LEXICON" not in out and "[Community]" not in out and "tauh-he" in out, f"markers stripped: {out!r}")

r = ('LEXICON LOOKUP\nWoccon: tauh-he | English: fox | POS: noun | Topic: animals\n\n'
     'English "swan" = Woccon "atter" | source: Lawson 1709\nThe Woccon word for "fox" is "tauh-he".')
out = strip_internal_markers(r)
check(out == 'The Woccon word for "fox" is "tauh-he".', f"copied context lines stripped: {out!r}")

print("all passed" if not failures else f"{failures} failed")
sys.exit(1 if failures else 0)
