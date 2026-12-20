"""Reader prompt, built from a notation sheet. Proven on Rudes 2000 and Speck 1934 (Dec 2026)."""
from __future__ import annotations

from .notation import Sheet

TEMPLATE = """These images are horizontal strips cut from {source_description}.
{layout_note}
Transcribe ALL visible text in the strip exactly as printed, line by line. Never correct,
normalize, modernize or complete a word, and never fill in text from memory or from another strip.

Reproduce every mark on the non-English words. Use exactly these characters:
{mark_table}
Look under every vowel for a nasal hook and after every syllable for raised marks; they are small.
If a mark or letter is genuinely unreadable, write [?] in its place rather than guessing.
A line cut off at the top or bottom edge of the strip: transcribe only what is legible and end it with [cut].

Output only the transcribed text.
"""


def build_reader_prompt(sheet: Sheet) -> str:
    layout = (sheet.layout_note.strip() + "\n") if sheet.layout_note.strip() else ""
    return TEMPLATE.format(
        source_description=sheet.source_description.strip(),
        layout_note=layout,
        mark_table=sheet.mark_table(),
    )


# Instructions handed to each clean-context reader agent (see .claude/agents/page-reader.md).
READER_TASK = """Blind transcription job. Work ONLY inside {folder}/. Do not open, list, search or read any
other file or directory on this machine — other files hold reference answers and reading them would
invalidate the job. No web access. Do not run OCR software or any script that extracts text; read the
images yourself (enlarging a crop with an image tool is fine).

1. Read PROMPT.txt in your folder and follow it exactly for every image.
2. strips/ holds PNG strips named p<page>_<n>.png (n counts top to bottom; neighbouring strips overlap
   slightly). For each strip write its transcription to out/<same name>.txt containing only the text.
   Transcribe each strip independently.
3. When all are written, reply with one line: number of files written and any strips you could not read.
"""
