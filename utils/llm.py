"""Shim: use ``from app.utils.llm import call_llm`` in new code."""

from app.utils.llm import call_llm

__all__ = ["call_llm"]
