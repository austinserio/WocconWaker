#!/usr/bin/env python3
"""Retrieval regression: word questions must retrieve the entry for the word asked about.

Builds the real RAG chunks from the unified dictionary and rules (no LLM, no models) and checks
that the expected entry ranks first for natural phrasings. Run: python scripts/test_rag_retrieval.py
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from woccon_llama_integration import WocconAssistant, rank_chunks  # noqa: E402


def build_chunks():
    ns = SimpleNamespace(
        dictionary=json.loads((ROOT / "woccon_language/dictionary_unified.json").read_text()),
        rules=json.loads((ROOT / "woccon_language/rules_unified.json").read_text()),
    )
    _, chunks = WocconAssistant._build_rag_corpus(ns)
    return chunks


CASES = [
    # (question, text the top chunk must contain)
    ("what is the woccon word for fox", "Woccon: tauh-he | English: fox"),
    ("What's the Woccon word for fox?", "Woccon: tauh-he | English: fox"),
    ("fox", "Woccon: tauh-he | English: fox"),
    ("how do you say fox in woccon", "Woccon: tauh-he | English: fox"),
    ("what is the word for foxes", "Woccon: tauh-he | English: fox"),
    ("what is the woccon word for fox skin", "English: fox-skin"),
    ("what does hannatockore mean", "hannatockore"),
    ("what is the woccon word for water", "English: water"),
]


def main() -> int:
    chunks = build_chunks()
    failures = 0
    for question, expected in CASES:
        top = rank_chunks(question, chunks)[:3]
        ok = expected.lower() in top[0][1].lower()
        failures += not ok
        print(("PASS" if ok else "FAIL"), repr(question), "->", top[0][1][:80], f"({top[0][0]:.1f})")
        if not ok:
            for s, c in top[1:]:
                print("      next:", c[:80], f"({s:.1f})")
    # Topic questions retrieve entries tagged with that topic
    top = [c for s, c in rank_chunks("what words are there for animals", chunks)[:12] if s > 0]
    n = sum("Topic: animals" in c for c in top)
    ok = n >= 8
    failures += not ok
    print(("PASS" if ok else "FAIL"), f"'words for animals' retrieves {n}/12 animal entries")
    # A question with no content words still retrieves something (classification etc.)
    general = [c for s, c in rank_chunks("tell me about woccon", chunks)[:12] if s > 0]
    ok = bool(general)
    failures += not ok
    print(("PASS" if ok else "FAIL"), "'tell me about woccon' retrieves", len(general), "chunks")
    print("all passed" if not failures else f"{failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
