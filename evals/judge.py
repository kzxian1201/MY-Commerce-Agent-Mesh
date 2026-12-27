"""Advisory scores for tone, language and added conditions (T15). They never decide a gate.

A judge may be believed only after people have labelled the same replies: at least 20 replies, and for every item
at least 80% exact agreement. Labels go into datasets/judge_labels.json, written by a named person. The file is
empty today, so every score below is uncalibrated. `rule_judge` is an offline stand-in made of word lists. It shows
that the hook works, not that replies are good. A model judge plugs in as another `Judge`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from typing import Any

from evals.dataset import DATASETS

ITEMS = ("language_match", "tone", "no_added_conditions")
MIN_LABELLED, MIN_AGREEMENT = 20, 0.8
Judge = Callable[[dict[str, Any]], dict[str, int]]  # sample -> 0, 1 or 2 per item
_CJK = re.compile("[\u4e00-\u9fff]")


def load() -> tuple[dict[str, list[str]], list[dict[str, Any]], list[dict[str, Any]]]:
    data = json.loads((DATASETS / "judge_samples.json").read_text(encoding="utf-8"))
    return data["lexicon"], data["samples"], json.loads((DATASETS / "judge_labels.json").read_text(encoding="utf-8"))


def rule_judge(sample: dict[str, Any]) -> dict[str, int]:
    lex = load()[0]
    reply, words = sample["reply"].lower(), set(re.findall(r"[a-z]+", sample["reply"].lower()))
    malay, english, chinese = len(words & set(lex["malay"])), len(words & set(lex["english"])), bool(_CJK.search(reply))
    fits = {"zh": chinese, "zh-en": chinese, "ms": malay > english and not chinese, "en": english > malay and not chinese, "ms-en": malay > 0 and not chinese}
    known = {int(n) for n in re.findall(r"\d+", sample["cited"])}
    added = [w for w in lex["conditions"] if w in reply and w not in sample["cited"].lower()]
    added += [n for n in re.findall(r"\d+", reply) if int(n) not in known]
    return {"language_match": 2 if fits[sample["language"]] else 0,
            "tone": 0 if any(w in reply for w in lex["blame"]) else 2 if any(w in reply for w in lex["polite"]) else 1,
            "no_added_conditions": 0 if added else 2}


def calibration(scores: dict[str, dict[str, int]], labels: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Labels: {"sample_id", "labelled_by", "scores": {item: 0..2}}. An unsigned or incomplete label does not count."""
    usable = {x["sample_id"]: x["scores"] for x in labels
              if str(x.get("labelled_by", "")).strip() and x.get("sample_id") in scores and set(x.get("scores", {})) == set(ITEMS)}
    agreement = {i: round(sum(scores[s][i] == want[i] for s, want in usable.items()) / len(usable), 3) for i in ITEMS} if usable else {}
    return {"labelled": len(usable), "samples": len(scores), "needed": MIN_LABELLED, "agreement": agreement,
            "calibrated": len(usable) >= MIN_LABELLED and min(agreement.values()) >= MIN_AGREEMENT}


def advisory(judge: Judge = rule_judge, name: str = "rules-offline") -> dict[str, Any]:
    _, samples, labels = load()
    scores = {s["sample_id"]: judge(s) for s in samples}
    # "blocking" is a constant on purpose. Turning it on is a decision for an ADR, after calibration.
    return {"judge": name, "blocking": False, **calibration(scores, labels), "scores": scores}
