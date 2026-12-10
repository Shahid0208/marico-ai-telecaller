"""Marico AI telecalling agent - prototype."""
from __future__ import annotations

import os


def llm_available() -> bool:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return os.path.isdir(os.path.expanduser("~/.config/anthropic"))  # `ant auth login` profile


def make_agent(session, mode: str = "auto"):
    """mode: 'rule' (offline), 'llm' (Claude), or 'auto' (Claude if credentials exist)."""
    from .rule_agent import RuleAgent
    if mode == "llm" or (mode == "auto" and llm_available()):
        from .llm_agent import LLMAgent
        session.record.mode = "llm"
        return LLMAgent(session)
    session.record.mode = "rule"
    return RuleAgent(session)
