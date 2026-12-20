"""Verified page re-reading for scanned linguistic sources.

OCR (Google Drive's, and the local vision models tested) drops the phonetic marks these sources
depend on, and the old extraction step retyped forms instead of copying them. This package holds
the workflow that replaced both (Dec 2026):

1. ``strips``   cut PDF pages into zoomed, overlapping strips, one isolated folder per reader;
2. readers      clean-context Claude agents (``.claude/agents/page-reader.md``) transcribe the strips;
3. ``grade``    calibration gate: page-checked answer key + double-read agreement;
4. ``match``    match stored entries to the verified readings (copy, never retype);
5. ``apply``    write corrections to staging JSON and the panel DB, uncertain rows to review.

See docs/PAGE_REREAD.md.
"""
