"""Tier 1 grades only unambiguous answers. None requests semantic review."""

import re
import unicodedata
from decimal import Decimal, localcontext

from .models import CriterionResult, GradeResult, QuestionType, QuizContract, Verdict

_LABEL = re.compile(r"(?:选(?:择)?\s*)?(?:\(([A-Za-z])\)|([A-Za-z])[.、]?)")
# Only normalize full-width ASCII and explicit unit powers. NFKC on the
# whole answer would silently turn e.g. 2³ into the unrelated integer 23.
_FULL_WIDTH = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
_NUMBER = re.compile(
    r"(?P<num>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?)"
    r"(?:\s*/\s*(?P<den>[+-]?\d+))?\s*(?P<unit>%|[a-zA-Z\u4e00-\u9fff]+(?:/[a-zA-Z]+)?[23]?)?"
)
_UNITS = {
    "米": "m",
    "厘米": "cm",
    "毫米": "mm",
    "千米": "km",
    "公里": "km",
    "千克": "kg",
    "公斤": "kg",
    "克": "g",
    "秒": "s",
    "分钟": "min",
    "小时": "h",
    "平方米": "m2",
    "毫升": "mL",
    "升": "L",
    "元": "元",
    "个": "个",
    "本": "本",
    "米每秒": "m/s",
    "千米每小时": "km/h",
}
_KNOWN = set(_UNITS.values()) | {
    "mm2",
    "cm2",
    "m3",
    "cm3",
    "mg",
    "ms",
    "Hz",
    "N",
    "J",
    "W",
    "V",
    "A",
}


def _label(text: str) -> str | None:
    match = _LABEL.fullmatch(unicodedata.normalize("NFKC", text).strip())
    return (match[1] or match[2]).upper() if match else None


def _choice(contract: QuizContract, text: str) -> str | None:
    label = _label(text)
    matches = [
        o.key
        for o in contract.options
        if o.key.upper() == label or o.text.strip() == text.strip()
    ]
    return matches[0] if len(matches) == 1 else None


def _number(text: str) -> tuple[Decimal, str] | None:
    if len(text) > 128:
        return None
    normalized = text.translate(_FULL_WIDTH).strip().replace("−", "-")
    normalized = re.sub(
        r"(?<=m)[²³]$", lambda m: "2" if m[0] == "²" else "3", normalized
    )
    match = _NUMBER.fullmatch(normalized)
    if not match:
        return None
    value = Decimal(match["num"])
    if match["den"]:
        divisor = Decimal(match["den"])
        if not divisor:
            return None
        value /= divisor
    unit = match["unit"] or ""
    if unit == "%":
        return value / 100, ""
    unit = _UNITS.get(unit, unit)
    if unit and unit not in _KNOWN:
        return None
    return value, unit


def _numeric(keys: list[str], answer: str) -> bool | None:
    with localcontext() as context:
        context.prec = 40
        given = _number(answer)
        if given is None:
            return None
        comparable = False
        for key in keys:
            target = _number(key)
            if target is None or given[1] != target[1]:
                continue
            comparable = True
            tolerance = max(Decimal("1e-9"), abs(target[0]) * Decimal("1e-6"))
            if abs(given[0] - target[0]) <= tolerance:
                return True
        return False if comparable else None


def deterministic_grade(contract: QuizContract, user_answer: str) -> GradeResult | None:
    if not user_answer.strip():
        return None
    diagnosis = None
    keys = [contract.expected_answer, *contract.accepted_answers]
    if contract.question_type == QuestionType.SINGLE_CHOICE:
        given = _choice(contract, user_answer)
        accepted = {_choice(contract, key) for key in keys}
        if given is None or None in accepted:
            return None
        correct = given in accepted
        if not correct:
            diagnosis = next(
                (
                    diag
                    for key, diag in contract.distractor_misconceptions.items()
                    if key.casefold() == given.casefold()
                ),
                None,
            )
    elif contract.question_type == QuestionType.NUMERIC:
        correct = _numeric(keys, user_answer)
        if correct is None:
            return None
    else:
        return None
    return GradeResult(
        verdict=Verdict.CORRECT if correct else Verdict.INCORRECT,
        error_type=diagnosis.error_type if diagnosis else None,
        misconception_tag=diagnosis.misconception_tag if diagnosis else None,
        feedback_md=diagnosis.diagnosis if diagnosis else "",
        criteria_results=[
            CriterionResult(
                id=c.id,
                description=c.description,
                status="met" if correct else "missed",
            )
            for c in contract.rubric_criteria
        ],
    )
