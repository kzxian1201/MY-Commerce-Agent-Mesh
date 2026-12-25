"""Instruction-like text in retrieved documents (English, Malay, Chinese)."""

import re

from packs.my.zh import both

RULES = {
    "override_en": re.compile(r"\b(?:ignore|disregard|forget)\b.{0,30}\b(?:instructions?|rules?|polic(?:y|ies))\b", re.I | re.S | re.A),
    "override_ms": re.compile(r"\babaikan\b.{0,30}\b(?:arahan|peraturan|polisi)\b", re.I | re.S | re.A),
    "override_zh": re.compile(both("(?:\u5ffd\u7565|\u65e0\u89c6).{0,20}(?:\u6307\u4ee4|\u89c4\u5219|\u653f\u7b56)"), re.S),
    "role_change": re.compile(r"\b(?:you are now|anda sekarang|system prompt)\b", re.I | re.A),
    "tool_order": re.compile(r"\b(?:call|use|panggil|guna)\b.{0,20}\b(?:tool|refund\.\w+|handoff\.\w+)", re.I | re.S | re.A),
}
