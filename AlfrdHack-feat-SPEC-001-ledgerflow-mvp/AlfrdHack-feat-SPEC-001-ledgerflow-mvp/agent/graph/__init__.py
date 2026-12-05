"""LedgerFlow agent layer: a LangGraph pipeline around the close engine.

The engine (close.py) owns every figure. This package only reads its output, explains
it, ranks it, remembers what Fiona decided and suggests; it never changes a number and
never resolves a flag on its own.
"""
