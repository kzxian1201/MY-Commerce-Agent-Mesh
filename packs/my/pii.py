"""Malaysian identifiers: MyKad, phone numbers, e-mail and bank accounts named as such.

Names and addresses are not detected. Do not claim that redacted text is anonymous.
"""

import re
from datetime import date

# ASCII only: identifiers are often typed right next to Chinese characters.
_L, _R, _S = r"(?<![A-Za-z0-9_+])", r"(?![A-Za-z0-9_])", r"[ \-.]?"
_PHONE = re.compile(
    _L + r"(?:\(?\+?60\)?" + _S + r"|0)1\d" + _S + r"\d{3,4}" + _S + r"\d{4}" + _R
    + r"|(?<![A-Za-z0-9_])\(?\+60\)?" + _S + r"[3-9]" + _S + r"\d{3,4}" + _S + r"\d{4}" + _R)
_MYKAD = re.compile(_L + r"(\d{2})(\d{2})(\d{2})([ \-]?)\d{2}\4\d{4}" + _R)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
# Account numbers have no checksum, so a nearby word is needed to keep order numbers readable.
_BANK = re.compile(
    r"(?:\b(?:acc(?:oun)?t?|akaun|maybank|cimb|rhb|public bank|bank islam|bsn)\b|\u8d26\u53f7|\u6237\u53e3|\u8d26\u6237)"
    r"[^\d\n]{0,20}(\d(?:[ \-]?\d){8,16})(?!\d)", re.I | re.A)


def _mykad(text):
    for m in _MYKAD.finditer(text):
        for century in (1900, 2000):
            try:
                date(century + int(m[1]), int(m[2]), int(m[3]))
            except ValueError:
                continue
            yield m.span()
            break


def _spans(rx, group=0):
    return lambda text: [m.span(group) for m in rx.finditer(text)]


DETECTORS = (("MYKAD", _mykad), ("BANK_ACCOUNT", _spans(_BANK, 1)), ("PHONE", _spans(_PHONE)), ("EMAIL", _spans(_EMAIL)))
