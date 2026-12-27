"""How buyers and models name Samsung articles in Malaysia. Used to tie a claim to the article it is about."""

import re

from mesh_runtime.subjects import ProductTerms

_F = re.I | re.A
_MODEL = re.compile(
    r"(?<![a-z0-9-])(?:galaxy\s*)?(?:(?:z\s*)?(?:flip|fold)\s*\d+|[sa]\d{2}(?!\d)|tab\s*[sa]\d+|watch\s*ultra\s*\d*|watch\s*\d+|buds\s*\d+|buds(?=\s*core)"
    r"|odyssey\s*(?:oled\s*)?g\d+|smart\s*monitor\s*m\d+|wa\d{2}f)"
    r"(?:\s*(?:ultra|plus|\+|fe|pro|core|lite|classic|edge|5g|lte|wi-?fi)(?![a-z0-9]))*(?![a-z0-9])", _F)
_CODE = re.compile(r"(?<![a-z0-9-])(?:sm-[a-z0-9]{4,12}|ls\d{2}[a-z0-9]{4,12}|wa\d{2}[a-z0-9]{4,12})(?![a-z0-9])", _F)


def _key(name: str) -> str:
    k = re.sub(r"galaxy|5g|lte|wi-?fi|\s", "", name.lower()).replace("plus", "+")
    return re.sub(r"^z(?=flip|fold)", "", k)


_COLOURS = {
    "black": "black|hitam|\u9ed1\u8272", "white": "white|putih|\u767d\u8272", "gray": "gr[ae]y|kelabu|\u7070\u8272", "silver": "silver|warna perak|\u94f6\u8272",
    "blue": "(?:sky |light |icy)?blue|biru|\u84dd\u8272", "navy": "navy|\u6df1\u84dd", "graphite": "graphite|\u77f3\u58a8", "violet": "violet|purple|lavender|ungu|\u7d2b\u8272",
    "pink": "pink|merah jambu|\u7c89\u8272", "green": "green|mint|pistachio|hijau|\u7eff\u8272", "cream": "cream|krim|\u5976\u6cb9\u8272", "red": "red|merah(?! jambu)|\u7ea2\u8272", "gold": "gold|warna emas|\u91d1\u8272"}
_COLOUR_RX = {k: re.compile(rf"(?<![a-z])(?:{v})(?![a-z])", _F) for k, v in _COLOURS.items()}


def _colour(text: str) -> set[str]:
    return {k for k, rx in _COLOUR_RX.items() if rx.search(text)}


def _storage(text: str) -> set[str]:
    return {f"{n}{unit.upper()}" for n, unit in re.findall(r"(?<![a-z0-9])(\d{1,4})\s?(gb|tb)(?![a-z0-9])", text, _F)}


TERMS = ProductTerms(
    model=_MODEL, model_key=_key, code=_CODE, options={"storage": _storage, "colour": _colour},
    plural=re.compile("\\b(?:both|all|each|semua|kedua|dua-dua|keduanya|kedua-dua)\\b|\u90fd|\u4e24\u6b3e|\u5168\u90e8", _F),
    contrast=re.compile("\\b(?:but|however|while|whereas|tapi|tetapi|manakala|cuma)\\b|\u4f46\u662f|\u4e0d\u8fc7|\u4f46", _F))
