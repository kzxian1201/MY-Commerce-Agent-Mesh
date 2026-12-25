"""Triage patterns for Malaysian buyer messages. A routing aid, not a safety control."""

import re

from packs.my.zh import both

_F = re.I | re.A  # re.A: a Latin word or number next to a Chinese character still has a word boundary
_COD = "(?:\\bcod\\b|cash on delivery|bayar (?:masa|semasa) terima|\u8d27\u5230\u4ed8\u6b3e)"
_REFUSE = r"\b(?:reject(?:ed)?|refused?|ditolak|tolak|tak (?:nak )?(?:ambil|terima)|returned)\b"

RULES = {
    "high": {
        "COD_REJECTED": [
            re.compile(_REFUSE + r"[^.!?]{0,40}" + _COD, _F),
            re.compile(_COD + r"[^.!?]{0,40}" + _REFUSE, _F),
            re.compile(both("\u62d2\u6536")),
        ],
    },
    "review": {
        "CHARGEBACK_OR_LEGAL": [
            re.compile(r"\b(?:charge ?back|caj balik|bank dispute|lawyer|peguam|saman|sue|tribunal|mahkamah|kpdn|police report|report polis)\b", _F),
            re.compile(both("\u5f8b\u5e08|\u8d77\u8bc9|\u6cd5\u9662|\u62a5\u8b66|\u62d2\u4ed8")),
        ],
    },
    "amount": [
        re.compile(r"\b(?:RM|MYR)\s?(\d[\d,]*(?:\.\d+)?)", _F),
        re.compile(both("(\\d[\\d,]*(?:\\.\\d+)?)\\s?(?:ringgit|\u4ee4\u5409|\u9a6c\u5e01)"), _F),
    ],
}
