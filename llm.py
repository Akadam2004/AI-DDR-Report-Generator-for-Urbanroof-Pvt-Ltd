"""Shim for imports like ``from llm import call_llm``. Prefer ``app.utils.llm``."""

from app.utils.llm import call_llm

__all__ = ["call_llm"]
