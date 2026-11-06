"""Folletto Lettore (news -> returns study). Design: docs/reader/READER_DESIGN.md.

This package is independent of the Elfo / Sniper decision code: it never
imports from ``agent/``. Slice R1 (``reader.archiver``) only collects news
losslessly; there is no trading code and no order API anywhere in here.
"""
