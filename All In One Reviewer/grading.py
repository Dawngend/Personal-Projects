"""Pure grading and legacy card-payload helpers shared by UI and future API code."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
import json
import math
import re
from typing import Any, Callable, Literal


ComparisonTier = Literal["exact", "numeric", "structured", "symbolic", "fail"]
Scalar = float | complex


class ProblemAnswerResult(int):
    """A truthy-compatible grading result that records the first matching tier."""

    tier: ComparisonTier

    def __new__(cls, tier: ComparisonTier) -> ProblemAnswerResult:
        result = super().__new__(cls, tier != "fail")
        result.tier = tier
        return result

    @property
    def matched(self) -> bool:
        return bool(self)


@dataclass(frozen=True)
class _StructuredValue:
    kind: Literal["sequence", "set"]
    items: tuple[Scalar | _StructuredValue, ...]


def decode_card_options(raw_options: str | None) -> Any:
    """Read legacy multiple-choice arrays and structured card payloads."""

    if not raw_options:
        return []
    try:
        return json.loads(raw_options)
    except json.JSONDecodeError:
        return []


@dataclass(frozen=True)
class EnumerationResult:
    caught: list[str]
    missed: list[str]
    unmatched_entries: list[str]
    # Enough items were found, so only an extra entry or the order can still be wrong.
    enough: bool
    correct: bool


# ", and mode" is one separator, but in "OR, AND, NOT" the word is an entry of its own.
_LIST_SEPARATOR = re.compile(r"[,;\n]\s*(?:and[ \t]+(?=[^\s,;]))?", re.IGNORECASE)
_LIST_OR_AND_SEPARATOR = re.compile(r"[,;\n]|\band\b", re.IGNORECASE)
_MAX_ENTRIES = 60
_NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def grade_enumeration(answer: str, expected_items: list[str]) -> tuple[list[str], list[str]]:
    """Return the caught and missed items in their stored spelling."""

    result = grade_enumeration_result(answer, expected_items)
    return result.caught, result.missed


def grade_enumeration_result(answer: str, items: list[str], question: str = "") -> EnumerationResult:
    """Compare each typed entry with the stored items, one entry per item."""

    by_comma = _grade_entries(answer, items, question, _LIST_SEPARATOR)
    if by_comma.correct or not re.search(r"\band\b", answer, re.IGNORECASE):
        return by_comma
    # "C and gamma" is two entries, while "Track and trace" may be one item.
    by_and = _grade_entries(answer, items, question, _LIST_OR_AND_SEPARATOR)
    return max(by_comma, by_and, key=lambda result: (result.correct, len(result.caught)))


def needed_item_count(items: list[str], question: str) -> int:
    """How many items the question asks for: `Name two ...` needs two."""

    number = re.search(rf"(?<!-)\b(?:{'|'.join(_NUMBER_WORDS)})\b(?!-)", question.casefold())
    return min(_NUMBER_WORDS[number.group()], len(items)) if number else len(items)


def _grade_entries(
    answer: str, items: list[str], question: str, separator: re.Pattern[str]
) -> EnumerationResult:
    forms = [_item_forms(item) for item in items]
    entries = _split_entries(answer, separator)
    one_word_items = all(len(item.split()) == 1 for item in items)
    if one_word_items and not separator.search(answer):
        entries = _drop_final_period(fold(answer)).split()
    if len(entries) > _MAX_ENTRIES:
        return EnumerationResult([], items, entries, enough=False, correct=False)
    entries = _rejoin_items(entries, forms, separator)

    matches = _match_entries(entries, forms)
    matched = [index for index in matches if index is not None]
    unmatched_entries = [entry for entry, index in zip(entries, matches) if index is None]
    asks_for_order = re.search(r"\bin (?:the )?order\b", " ".join(question.casefold().split()))
    enough = bool(items) and len(matched) >= needed_item_count(items, question)
    in_order = not asks_for_order or matched == sorted(matched)
    return EnumerationResult(
        caught=[item for index, item in enumerate(items) if index in matched],
        missed=[item for index, item in enumerate(items) if index not in matched],
        unmatched_entries=unmatched_entries,
        enough=enough,
        correct=enough and not unmatched_entries and in_order,
    )


_QUOTED_TEXT = re.compile(r"(?<!\w)'[^'\n]*'(?!\w)")


def _split_entries(text: str, separator: re.Pattern[str]) -> list[str]:
    """Split at separators outside brackets and quotes. The `'` in `learner's` is no quote."""

    text = _to_keyboard(text)
    entries: list[str] = []
    start = index = depth = 0
    while index < len(text):
        quoted = _QUOTED_TEXT.match(text, index)
        if quoted:
            index = quoted.end()
            continue
        if text[index] in "([{":
            depth += 1
        elif text[index] in ")]}":
            depth = max(0, depth - 1)
        found = separator.match(text, index) if depth == 0 else None
        if found:
            entries.append(text[start:index])
            start = index = found.end()
        else:
            index += 1
    entries.append(text[start:])
    return [entry for entry in map(_fold_entry, entries) if entry]


def _fold_entry(text: str) -> str:
    """Fold one entry and drop a list number such as `1.`, the final period and outer quotes."""

    return _strip_period_and_quotes(re.sub(r"^\d+[.)] ", "", fold(text)))


def _rejoin_items(
    entries: list[str], forms: list[set[str]], separator: re.Pattern[str]
) -> list[str]:
    """Put an item back together when its own commas cut it into several entries."""

    cut_forms = [(_split_entries(form, separator), form) for form in set().union(*forms)]
    for pieces, form in sorted(cut_forms, key=lambda cut: (-len(cut[0]), cut[1])):
        if len(pieces) < 2:
            break
        for start in range(len(entries) - len(pieces) + 1):
            if entries[start : start + len(pieces)] == pieces:
                entries[start : start + len(pieces)] = [form]
                break
    return entries


# A remark is a bracketed part standing on its own, as in "owner (user)" but not "print(x)".
_REMARK = re.compile(r"(?<!\S)\(([^()]*[a-z]{2}[^()]*)\)(?!\S)")


def _item_forms(item: str) -> set[str]:
    """List the ways an item may be typed, such as `owner (user)`, `owner` and `user`."""

    whole = _fold_entry(item)
    forms = {whole}
    # The rest must hold a word, so "R2 -> R2 - 3R1" is not shortened to "R2 -> R2".
    term = re.match(r"(.+?)(?: - |: )(?=.*[a-z]{2})", whole)
    if term:
        forms.add(term.group(1))
    for form in list(forms):
        remarks = _REMARK.findall(form)
        if remarks:
            forms.update(remarks)
            forms.add(" ".join(_REMARK.sub("", form).split()))
            forms.add(_REMARK.sub(r"\1", form))
    return forms | {form.replace("_", " ") for form in forms}


def _match_entries(entries: list[str], forms: list[set[str]]) -> list[int | None]:
    """Give each entry the index of its own item, exact matches first."""

    matches: list[int | None] = [None] * len(entries)
    used: set[int] = set()
    for is_match in (str.__eq__, _starts_with_form):
        for position, entry in enumerate(entries):
            if matches[position] is not None:
                continue
            for index, item_forms in enumerate(forms):
                if index not in used and any(is_match(entry, form) for form in item_forms):
                    matches[position] = index
                    used.add(index)
                    break
    return matches


def _starts_with_form(entry: str, form: str) -> bool:
    """Accept words added after a term. Numbers, sizes such as `3x2` and formulas must match in full."""

    is_term = re.search(r"[^\W\d_]{2}|^[^\W\d_]$", form) and not re.search(r"[=<>+*^]", form)
    if not is_term or not entry.startswith(form + " "):
        return False
    added = entry[len(form) + 1 :]
    return not re.match(r"(?:and|or|not)\b|[=<>+*/^]|- *(?:\d|\w$)", added)


def is_code_blank(question: str, key: str) -> bool:
    """Tell whether a card asks for one code name, where capital letters matter."""

    return question.startswith("Fill in the blank") and bool(
        re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", key)
    )


def grade_problem_answer(
    answer: str, expected_answer: str, tolerance: float = 1e-9, case_sensitive: bool = False
) -> ProblemAnswerResult:
    """Return the first answer-comparison tier that proves equivalence."""

    if answer.split() == expected_answer.split():
        return ProblemAnswerResult("exact")

    normalized_answer = _fold_problem_answer(answer, case_sensitive)
    normalized_expected = _fold_problem_answer(expected_answer, case_sensitive)
    if "()" not in normalized_expected:
        normalized_answer = normalized_answer.removesuffix("()")
    if case_sensitive:
        return ProblemAnswerResult("exact" if normalized_answer == normalized_expected else "fail")
    comparable_answer = _strip_answer_label(normalized_answer)
    comparable_expected = _strip_answer_label(normalized_expected)

    # Numbers are read before the folded texts are compared, so a number that only
    # matches once rewritten (such as "−4" or "$527.00") reports the numeric tier.
    numeric_answer = _parse_scalar(comparable_answer)
    numeric_expected = _parse_scalar(comparable_expected)
    if numeric_answer is not None and numeric_expected is not None:
        if _numbers_close(
            numeric_answer,
            numeric_expected,
            tolerance,
            comparable_answer,
            comparable_expected,
        ):
            return ProblemAnswerResult("numeric")
        return ProblemAnswerResult("fail")

    if normalized_answer == normalized_expected:
        return ProblemAnswerResult("exact")

    # Lists come first, because the whole of "Q3 = 1; Q3 = 2" also looks like one labelled answer.
    lists_equal = _number_lists_equal(normalized_answer, normalized_expected, tolerance)
    if lists_equal is not None:
        return ProblemAnswerResult("structured" if lists_equal else "fail")

    if comparable_answer == comparable_expected:
        return ProblemAnswerResult("exact")

    structured_answer = _parse_structured(comparable_answer)
    structured_expected = _parse_structured(comparable_expected)
    if structured_answer is not None and structured_expected is not None:
        if _structured_equal(structured_answer, structured_expected, tolerance):
            return ProblemAnswerResult("structured")
        return ProblemAnswerResult("fail")

    if _says_short_answer(normalized_answer, normalized_expected):
        return ProblemAnswerResult("exact")

    if _symbolic_equivalent(comparable_answer, comparable_expected):
        return ProblemAnswerResult("symbolic")
    return ProblemAnswerResult("fail")


def equivalent_form_note(matched_tier: str | None) -> str | None:
    """Explain a match that was accepted in a different written form.

    An "exact" match needs no explanation, so it returns None and callers show
    nothing, keeping the common case quiet. Pure and presentation-agnostic so
    the Streamlit and API surfaces cannot drift apart.
    """

    return {
        "numeric": "Your answer was read as a number, so a fraction, percent, or rounded decimal counts.",
        "structured": "Your answer was compared entry by entry, so spacing and bracket style do not matter.",
        "symbolic": "Your answer was checked algebraically, so an equivalent expression counts.",
    }.get(matched_tier or "")


def problem_payload(options: Any, correct_answer: str) -> tuple[str, list[str]]:
    """Support problem payloads while retaining the legacy correct-answer fallback."""

    if isinstance(options, dict):
        final_answer = str(options.get("final_answer") or correct_answer)
        steps = options.get("solution_steps", [])
        if isinstance(steps, list) and all(isinstance(step, str) for step in steps):
            return final_answer, steps
        return final_answer, []
    return correct_answer, []


def accepted_answers(options: Any) -> list[str]:
    """Read the optional extra answers stored beside a problem card's final answer."""

    answers = options.get("accepted_answers") if isinstance(options, dict) else None
    return [answer for answer in answers if isinstance(answer, str)] if isinstance(answers, list) else []


_KEYBOARD_CHARACTERS = str.maketrans(
    {
        "‑": "-",
        "‐": "-",
        "–": "-",
        "—": "-",
        "−": "-",
        "→": "->",
        "↔": "<->",
        "≠": "!=",
        "≈": "=",
        "×": "x",
        "·": "",
        "‘": "'",
        "’": "'",
        "“": "'",
        "”": "'",
        '"': "'",
        **{chr(ord("₀") + digit): str(digit) for digit in range(10)},
    }
)


def _to_keyboard(text: str) -> str:
    # Between digits the dot is a multiplication: "2·5" is 10, not 25.
    text = re.sub(r"(?<=\d)\s*·\s*(?=\d)", "*", text)
    # Digits from other keyboards, such as the full-width "０", become 0-9.
    text = re.sub(r"[^\D0-9]", lambda digit: str(int(digit.group())), text)
    return text.translate(_KEYBOARD_CHARACTERS)


def fold(text: str, case_sensitive: bool = False) -> str:
    """Tidy an answer or key into plain keyboard text before any comparison."""

    if not case_sensitive:
        text = text.casefold()
    text = " ".join(_to_keyboard(text).split())
    text = re.sub(r"\bcentre\b", "center", text)
    return text.replace(" && ", "; ")


_OUTER_QUOTES = {"'": "'", '"': '"', "‘": "’", "“": "”"}


def _fold_problem_answer(text: str, case_sensitive: bool) -> str:
    """Fold a problem answer and drop wrappers that do not change its meaning."""

    text = fold(_strip_period_and_quotes(text), case_sensitive)
    # Only drop a currency mark in front of a number, so a bare "php" answer survives.
    text = re.sub(r"^(?:₱|\$|php) ?(?=[-+]?\.?\d)", "", text)
    return text.removeprefix("sudo ")


def _strip_period_and_quotes(text: str) -> str:
    """Drop one final period and one pair of matching outer quotes, in either order."""

    text = text.strip()
    without_period = _drop_final_period(text)
    if without_period != text:
        return _strip_outer_quotes(without_period)
    return _drop_final_period(_strip_outer_quotes(text))


def _drop_final_period(text: str) -> str:
    """Drop the period that ends a sentence, but not the one in `cd ..` or `git add .`."""

    return re.sub(r"(?<=[^\s.])\.$", "", text)


def _strip_outer_quotes(text: str) -> str:
    """Drop quotes around the whole text, but leave a list such as `'a', 'b'` alone."""

    if len(text) < 2 or _OUTER_QUOTES.get(text[0]) != text[-1]:
        return text
    inner = text[1:-1]
    return text if text[0] in inner or text[-1] in inner else inner.strip()


_LABEL_WORD = r"[a-z][a-z0-9_]*"
_LABELLED = re.compile(
    rf"({_LABEL_WORD}\([^()]*\)|{_LABEL_WORD}(?:\^[a-z0-9]+|[ᵀᵗ])?|{_LABEL_WORD}(?: [a-z0-9_]+){{1,3}})"
    r"\s*=\s*(.+)",
    re.IGNORECASE,
)


def _split_answer_label(value: str) -> tuple[str | None, str]:
    match = _LABELLED.fullmatch(value)
    return (match.group(1), match.group(2)) if match else (None, value)


def _strip_answer_label(value: str) -> str:
    return _split_answer_label(value)[1]


SYNONYMS = {
    "infinitely many solutions": ["infinitely many", "infinite solutions"],
    "no solution": ["inconsistent", "no solutions"],
}


def _says_short_answer(answer: str, key: str) -> bool:
    """Accept a short sentence that gives a short text key, such as `The class is unfit`."""

    is_words = re.fullmatch(r"(?:[^\W\d_]|[ '-])+", key)
    if not is_words or len(key.split()) > 4:
        return False
    # A key like "ab" may be a product, so only real words are searched for in a sentence.
    if key not in ("yes", "no") and not re.search(r"[^\W\d_]{3}", key):
        return False
    # "x + y - z" holds the key "x + y", and "A > B" holds "B", but neither gives the answer.
    if re.search(r"[+*^<>]", answer):
        return False
    other_answers = [
        phrase for name, wordings in SYNONYMS.items() if name != key for phrase in [name, *wordings]
    ]
    if any(phrase in answer for phrase in other_answers):
        return False
    return any(_contains_answer(answer, phrase) for phrase in [key, *SYNONYMS.get(key, [])])


_DENIAL = re.compile(r"\b(?:not|never|cannot|wrong|incorrect|false)\b|n't\b")


def _contains_answer(answer: str, phrase: str) -> bool:
    # The hyphen keeps "invertible" out of "non-invertible".
    found = re.search(rf"(?<![\w-]){re.escape(phrase)}(?![\w-])", answer)
    if found is None:
        return False
    before, after = answer[: found.start()], answer[found.end() :]
    extra_words = re.findall(r"[\w']+", f"{before} {after}")
    if len(extra_words) > 6 or "or" in extra_words:
        return False
    # "No solution is not correct" denies the key; "Unfit, not fit" explains it.
    if _DENIAL.search(before) or _DENIAL.search(re.split(r"[,;]", after)[0]):
        return False
    if phrase in ("yes", "no"):
        # "It has no zero row" does not answer "No", and "yes and no" answers nothing.
        return not before.strip() and not {"yes", "no"} & set(extra_words)
    # In "unique solution, no solution" the key comes second, after another answer.
    return not re.search(r"[,;]|\bno\b", before)


_THOUSANDS_COMMA = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")


@dataclass(frozen=True)
class _NumberList:
    labels: list[str | None]
    numbers: list[str]


def _number_lists_equal(answer: str, expected: str, tolerance: float) -> bool | None:
    """Compare lists such as `5, 92.4`, `y = 2, x = 1` and `(1, 2)` number by number.

    Returns None when one side is not such a list.
    """

    right = _read_number_list(expected)
    if right is None:
        return None
    left = _read_number_list(answer)
    if left is None or len(left.numbers) != len(right.numbers):
        # The commas may belong to the numbers, as in "308,750, 649,000".
        left = _read_number_list(_THOUSANDS_COMMA.sub("", answer))
    if left is None:
        return None
    if len(left.numbers) != len(right.numbers):
        return False

    if None not in left.labels:
        if sorted(left.labels) == sorted(right.labels, key=str):
            left, right = _sort_by_label(left), _sort_by_label(right)
        elif len(set(left.labels)) < len(left.labels):
            return False
        elif None in right.labels and all(re.fullmatch(r"[a-z]\d{0,3}", label) for label in left.labels):
            left = _sort_by_label(left)
        elif any(typed != stored and typed in right.labels for typed, stored in zip(left.labels, right.labels)):
            return False
    return all(
        _numbers_close(_parse_scalar(typed), _parse_scalar(stored), tolerance, typed, stored)
        for typed, stored in zip(left.numbers, right.numbers)
    )


def _read_number_list(value: str) -> _NumberList | None:
    bracketed = re.fullmatch(r"\((.+)\)|\[(.+)\]|<(.+)>", _strip_answer_label(value))
    text = next(filter(None, bracketed.groups())) if bracketed else value
    parts = _split_top_level(text, separators="," if bracketed else ",;")
    if bracketed and parts is not None and len(parts) == 1:
        parts = _split_top_level_whitespace(text)
    if parts is None or len(parts) < 2:
        return None
    labels, numbers = zip(*map(_split_answer_label, parts))
    if any(_parse_scalar(number) is None for number in numbers):
        return None
    # A list with only some of its labels is ambiguous.
    if None in labels and any(labels):
        return None
    return _NumberList(list(labels), list(numbers))


def _sort_by_label(values: _NumberList) -> _NumberList:
    """Put `y = 2, x = 1` in the order x, y, and `x10` after `x2`."""

    def order(pair: tuple[str, str]) -> tuple[str, int]:
        name, digits = re.fullmatch(r"(.*?)(\d{0,3})", pair[0]).groups()
        return name, int(digits or 0)

    labels, numbers = zip(*sorted(zip(values.labels, values.numbers), key=order))
    return _NumberList(list(labels), list(numbers))


def _parse_scalar(value: str) -> Scalar | None:
    normalized = _THOUSANDS_COMMA.sub("", value).strip()
    # Longer numbers and bigger exponents are not real answers and would overflow or recurse.
    if not normalized or len(normalized) > 100:
        return None
    if re.search(r"_|e[+-]?\d{3}", re.sub(r"\s", "", normalized)):
        return None
    number = _parse_complex(normalized)
    if number is None:
        number = _parse_real_scalar(normalized)
    if number is None or not max(abs(number.real), abs(number.imag)) < 1e150:
        return None
    return number


def _parse_real_scalar(normalized: str) -> float | None:
    if normalized.endswith("%"):
        percentage = _parse_real_scalar(normalized[:-1])
        return percentage / 100 if percentage is not None else None
    # The first part is greedy, so 6/3/2 is read from the left as (6/3)/2.
    fraction = re.fullmatch(r"(.+)\s*/\s*(.+)", normalized)
    if fraction:
        numerator = _parse_real_scalar(fraction.group(1))
        denominator = _parse_real_scalar(fraction.group(2))
        if numerator is None or denominator in (None, 0):
            return None
        return numerator / denominator
    radical_product = re.fullmatch(r"(.+?)\s*sqrt\s*\(\s*(.+)\s*\)", normalized)
    if radical_product:
        coefficient = _parse_real_scalar(radical_product.group(1))
        radicand = _parse_real_scalar(radical_product.group(2))
        if coefficient is None or radicand is None or radicand < 0:
            return None
        return coefficient * math.sqrt(radicand)
    square_root = re.fullmatch(r"sqrt\s*\(\s*(.+)\s*\)", normalized)
    if square_root:
        radicand = _parse_real_scalar(square_root.group(1))
        return math.sqrt(radicand) if radicand is not None and radicand >= 0 else None
    try:
        result = float(normalized)
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def _parse_complex(value: str) -> complex | None:
    compact = re.sub(r"\s+", "", value)
    if compact in {"i", "+i"}:
        return complex(0, 1)
    if compact == "-i":
        return complex(0, -1)

    suffix = re.fullmatch(r"(.+?)([+-])(.*)i", compact)
    if suffix:
        real = _parse_real_scalar(suffix.group(1))
        imaginary_text = suffix.group(3) or "1"
        imaginary = _parse_real_scalar(imaginary_text)
        if real is None or imaginary is None:
            return None
        return complex(real, imaginary if suffix.group(2) == "+" else -imaginary)

    prefix = re.fullmatch(r"(.+?)([+-])i(.+)", compact)
    if prefix:
        real = _parse_real_scalar(prefix.group(1))
        imaginary = _parse_real_scalar(prefix.group(3))
        if real is None or imaginary is None:
            return None
        return complex(real, imaginary if prefix.group(2) == "+" else -imaginary)
    return None


def _numbers_close(
    left: Scalar,
    right: Scalar,
    tolerance: float,
    left_text: str,
    right_text: str,
) -> bool:
    # A whole number is exact, so 4 leaves no rounding room for 22/5.
    resolutions = [
        resolution
        for resolution in (_display_resolution(left_text), _display_resolution(right_text))
        if 0 < resolution < 1
    ]
    rounding_tolerance = min(resolutions) / 2 if resolutions else 0.0
    if abs(left - right) <= max(tolerance, rounding_tolerance):
        return True
    if isinstance(left, complex) or isinstance(right, complex):
        return False
    return _rounds_to_key(left, right, left_text, right_text)


def _rounds_to_key(answer: float, key: float, answer_text: str, key_text: str) -> bool:
    """Accept `13.33%` for `13.3%`, and `42.9` for `42.875`."""

    if max(abs(answer), abs(key)) >= 1e12:
        return False
    exact_answer, exact_key = _exact_decimal(answer, answer_text), _exact_decimal(key, key_text)
    key_step = _decimal_step(key_text)
    if key_step and "." in key_text and _round_half_up(exact_answer, key_step) == exact_key:
        return True
    answer_step = _decimal_step(answer_text)
    significant_digits = len(re.sub(r"\D", "", answer_text).lstrip("0"))
    return (
        answer_step is not None
        and significant_digits >= 3
        and _round_half_up(exact_key, answer_step) == exact_answer
    )


def _decimal_step(text: str) -> Decimal | None:
    """Return the last written place of a plain decimal: 0.01 for `42.88`, 0.001 for `13.3%`."""

    written = re.fullmatch(r"[+-]?\d*(?:\.(\d{0,12}))?(%?)", text.replace(",", ""))
    if written is None:
        return None
    places = len(written.group(1) or "") + (2 if written.group(2) else 0)
    return Decimal(1).scaleb(-places)


def _exact_decimal(value: float, text: str) -> Decimal:
    """Read the typed digits, so a half such as 42.875 is not blurred by a float."""

    if _decimal_step(text) is None:
        return Decimal(repr(value))
    number = Decimal(text.replace(",", "").rstrip("%"))
    return number / 100 if text.endswith("%") else number


def _round_half_up(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).quantize(Decimal(1), ROUND_HALF_UP) * step


def _display_resolution(value: str) -> float:
    normalized = value.replace(",", "").strip()
    if normalized.endswith("%"):
        return _display_resolution(normalized[:-1]) / 100
    match = re.fullmatch(r"[+-]?(\d+)(?:\.(\d*))?(?:e([+-]?\d+))?", normalized)
    if match is not None:
        decimal_places = len(match.group(2) or "")
        exponent = int(match.group(3) or "0")
        return 10.0 ** (exponent - decimal_places)
    if "i" not in normalized:
        return 0.0
    numeric_tokens = re.findall(r"(?:\d+\.\d*|\.\d+)(?:e[+-]?\d+)?", normalized)
    resolutions: list[float] = []
    for token in numeric_tokens:
        match = re.fullmatch(r"(?:\d+)?\.(\d*)(?:e([+-]?\d+))?", token)
        if match is None:
            continue
        decimal_places = len(match.group(1) or "")
        exponent = int(match.group(2) or "0")
        resolutions.append(10.0 ** (exponent - decimal_places))
    return min(resolutions, default=0.0)


_MAX_BRACKET_DEPTH = 10


def _parse_structured(value: str, depth: int = 0) -> _StructuredValue | None:
    stripped = value.strip()
    if len(stripped) < 2 or depth > _MAX_BRACKET_DEPTH:
        return None
    delimiters = {"[": "]", "(": ")", "<": ">", "{": "}"}
    opening = stripped[0]
    closing = delimiters.get(opening)
    if closing is None or stripped[-1] != closing:
        return None
    inner = stripped[1:-1].strip()
    rows = _split_top_level(inner, separators=";")
    if rows is None:
        return None
    if opening == "[" and len(rows) > 1:
        parsed_rows = tuple(_parse_sequence(row, depth) for row in rows)
        if any(row is None for row in parsed_rows):
            return None
        return _StructuredValue("sequence", parsed_rows)
    is_set = opening == "{"
    sequence = _parse_sequence(inner, depth, is_set)
    if sequence is None:
        return None
    return _StructuredValue("set" if is_set else "sequence", sequence.items)


def _parse_sequence(value: str, depth: int, is_set: bool = False) -> _StructuredValue | None:
    parts = _split_top_level(value, separators=",|")
    if parts is None:
        return None
    if len(parts) == 1:
        spaced_parts = _split_top_level_whitespace(value)
        if spaced_parts is not None and len(spaced_parts) > 1:
            parts = spaced_parts
    items: list[Scalar | _StructuredValue] = []
    for part in parts:
        # Order matters in a sequence, so its labels are compared in _number_lists_equal.
        if is_set:
            part = _strip_answer_label(part)
        nested = _parse_structured(part, depth + 1)
        if nested is not None:
            items.append(nested)
            continue
        scalar = _parse_scalar(part)
        if scalar is None:
            return None
        items.append(scalar)
    return _StructuredValue("sequence", tuple(items))


def _split_top_level(value: str, *, separators: str = ",") -> list[str] | None:
    if not value:
        return []
    opening = {"[", "(", "<", "{"}
    closing = {"]": "[", ")": "(", ">": "<", "}": "{"}
    stack: list[str] = []
    parts: list[str] = []
    start = 0
    for index, character in enumerate(value):
        if character in opening:
            stack.append(character)
        elif character in closing:
            if not stack or stack.pop() != closing[character]:
                return None
        elif character in separators and not stack:
            part = value[start:index].strip()
            if not part:
                return None
            parts.append(part)
            start = index + 1
    if stack:
        return None
    final_part = value[start:].strip()
    return parts + [final_part] if final_part else None


def _split_top_level_whitespace(value: str) -> list[str] | None:
    opening = {"[", "(", "<", "{"}
    closing = {"]": "[", ")": "(", ">": "<", "}": "{"}
    stack: list[str] = []
    parts: list[str] = []
    start = 0
    for index, character in enumerate(value):
        if character in opening:
            stack.append(character)
        elif character in closing:
            if not stack or stack.pop() != closing[character]:
                return None
        elif character.isspace() and not stack:
            part = value[start:index].strip()
            if part:
                parts.append(part)
            start = index + 1
    if stack:
        return None
    final_part = value[start:].strip()
    if final_part:
        parts.append(final_part)
    return parts or None


def _structured_equal(
    left: Scalar | _StructuredValue, right: Scalar | _StructuredValue, tolerance: float
) -> bool:
    if isinstance(left, (float, complex)) and isinstance(right, (float, complex)):
        return abs(left - right) <= tolerance
    if not isinstance(left, _StructuredValue) or not isinstance(right, _StructuredValue):
        return False
    if left.kind != right.kind or len(left.items) != len(right.items):
        return False
    if left.kind == "sequence":
        return all(_structured_equal(item, other, tolerance) for item, other in zip(left.items, right.items))
    unmatched = list(right.items)
    for item in left.items:
        for index, other in enumerate(unmatched):
            if _structured_equal(item, other, tolerance):
                unmatched.pop(index)
                break
        else:
            return False
    return True


_MAX_SYMBOLIC_NODES = 64
_SYMBOLIC_POWER = re.compile(r"\*\*|\^")
_SYMBOLIC_EXPONENT = re.compile(r" *(?:[a-z]|[0-9]{1,2})(?![a-z0-9.]| *(?:\*\*|\^))")
_SIGNED_OR_DECIMAL = r"(?:[+-] *[0-9]{1,2}(?:\.[0-9]{1,4})?|[0-9]{1,2}\.[0-9]{1,4})"
_NUMBER_EXPONENT = re.compile(
    rf" *(?:{_SIGNED_OR_DECIMAL}|\( *{_SIGNED_OR_DECIMAL} *\))(?![a-z0-9.]| *(?:\*\*|\^))"
)
_CONSTANT_BASE = re.compile(r"(?<![a-z0-9.])(?:e|[0-9]+(?:\.[0-9]+)?) *$")


def _is_safe_symbolic_input(value: str) -> bool:
    if len(value) > 200 or not re.fullmatch(r"[a-z0-9 +*/^()\[\]{},.\-]+", value):
        return False
    # "2 2" is two answers, not 2 times 2. Writing out a number such as 1e999999999 would never finish.
    if re.search(r"\. *[a-z]|\d +\d|\de[+-]?\d{3}", value):
        return False
    return all(_is_safe_exponent(value, power) for power in _SYMBOLIC_POWER.finditer(value))


def _is_safe_exponent(value: str, power: re.Match[str]) -> bool:
    """Allow small exponents, and signed or decimal ones only on `e` or a number."""

    if _SYMBOLIC_EXPONENT.match(value, power.end()):
        return True
    has_constant_base = _CONSTANT_BASE.search(value[: power.start()])
    return bool(has_constant_base and _NUMBER_EXPONENT.match(value, power.end()))


_MATH_WORDS = set("sqrt sin cos tan log exp alpha beta gamma delta theta lambda sigma omega".split())


def _unknown_words(value: str) -> list[str]:
    return sorted(word for word in re.findall(r"[a-z]{3,}", value) if word not in _MATH_WORDS)


def _symbolic_size(expr: Any) -> int:
    from sympy import Basic, Function, exp

    if not isinstance(expr, Basic):
        raise ValueError("Expected a symbolic expression")
    # Working out exp(exp(exp(99))) or sin(exp(9^99)) would never finish.
    if isinstance(expr, (Function, exp)) and any(arg.has(exp) for arg in expr.args):
        raise ValueError("Nested exponentials are too large")

    # Count a compound power as repeated factors without expanding it.
    if expr.is_Pow and expr.exp.is_Integer and not expr.base.is_Atom:
        return 2 + max(1, abs(int(expr.exp))) * _symbolic_size(expr.base)
    return 1 + sum(_symbolic_size(arg) for arg in expr.args)


def _symbolic_equivalent(answer: str, expected_answer: str) -> bool:
    if not _is_safe_symbolic_input(answer) or not _is_safe_symbolic_input(expected_answer):
        return False
    # Letters multiply in any order, so "unift" would equal "unfit". "2zyx" is a real product.
    is_product = re.search(r"[\d+*/^]", answer) and re.search(r"[\d+*/^]", expected_answer)
    typed_words, key_words = _unknown_words(answer), _unknown_words(expected_answer)
    if not is_product and typed_words and key_words and typed_words != key_words:
        return False

    try:
        import sympy
        from sympy.parsing.sympy_parser import (
            convert_xor,
            implicit_multiplication_application,
            parse_expr,
            standard_transformations,
        )
        transformations = standard_transformations + (convert_xor, implicit_multiplication_application)
        names = "Symbol Integer Float Rational Function Add Mul Pow sqrt sin cos tan log ln exp pi E I Abs oo"
        allowed_names = {name: getattr(sympy, name) for name in names.split()}
        allowed_names["e"] = sympy.E
        remaining_nodes = _MAX_SYMBOLIC_NODES

        def parse(value: str) -> Any:
            nonlocal remaining_nodes
            expr = parse_expr(
                value,
                local_dict={},
                global_dict={"__builtins__": {}, **allowed_names},
                transformations=transformations,
                evaluate=False,
            )
            remaining_nodes -= _symbolic_size(expr)
            if remaining_nodes < 0:
                raise ValueError("Symbolic comparison is too large")
            return expr

        def equal(actual: Any, expected: Any) -> bool:
            difference = actual - expected
            symbols = sorted(difference.free_symbols, key=str)
            if symbols:
                # Unequal expressions differ at a sample point. Checking that first avoids a slow simplify.
                point = {symbol: 1.3 + 0.2 * index for index, symbol in enumerate(symbols)}
                size = 1 + abs(complex(expected.evalf(subs=point)))
                if abs(complex(difference.evalf(subs=point))) > 1e-6 * size:
                    return False
                return bool(sympy.simplify(difference) == 0)
            return abs(complex(difference.evalf())) <= 1e-9

        actual_vector = _parse_symbolic_vector(answer, parse)
        expected_vector = _parse_symbolic_vector(expected_answer, parse)
        if actual_vector is not None or expected_vector is not None:
            if actual_vector is None or expected_vector is None:
                return False
            if len(actual_vector) != len(expected_vector):
                return False
            return all(
                equal(actual, expected)
                for actual, expected in zip(actual_vector, expected_vector)
            )

        actual = parse(answer)
        expected = parse(expected_answer)
        if equal(actual, expected):
            return True
        if actual.free_symbols or expected.free_symbols:
            return False
        return _rounds_to_key(float(actual.evalf()), float(expected.evalf()), answer, expected_answer)
    except Exception:
        return False


def _parse_symbolic_vector(value: str, parse: Callable[[str], Any]) -> tuple[Any, ...] | None:
    """Parse vector literals and linear combinations of scalar-vector terms."""

    literal = _symbolic_vector_literal(value, parse)
    if literal is not None:
        return literal

    terms = _split_top_level_addition(value)
    if terms is None:
        return None
    total: list[Any] | None = None
    for sign, term in terms:
        scaled = _symbolic_scaled_vector(term, parse)
        if scaled is None:
            return None
        coefficient, vector = scaled
        if total is None:
            total = [0] * len(vector)
        if len(total) != len(vector):
            return None
        for index, component in enumerate(vector):
            total[index] += sign * coefficient * component
    return tuple(total) if total is not None else None


def _symbolic_vector_literal(value: str, parse: Callable[[str], Any]) -> tuple[Any, ...] | None:
    stripped = value.strip()
    delimiters = {"[": "]", "(": ")", "<": ">"}
    if len(stripped) < 2 or delimiters.get(stripped[0]) != stripped[-1]:
        return None
    parts = _split_top_level(stripped[1:-1])
    if parts is None or len(parts) < 2:
        return None
    return tuple(parse(part) for part in parts)


def _symbolic_scaled_vector(
    value: str, parse: Callable[[str], Any]
) -> tuple[Any, tuple[Any, ...]] | None:
    stripped = value.strip()
    opening_index = _first_top_level_opening(stripped)
    if opening_index is None:
        return None
    vector = _symbolic_vector_literal(stripped[opening_index:], parse)
    if vector is None:
        return None
    coefficient_text = stripped[:opening_index].strip()
    if coefficient_text.endswith("*"):
        coefficient_text = coefficient_text[:-1].rstrip()
    if not coefficient_text:
        return None
    coefficient = parse(coefficient_text)
    return coefficient, vector


def _first_top_level_opening(value: str) -> int | None:
    for index, character in enumerate(value):
        if character in "([<":
            return index
    return None


def _split_top_level_addition(value: str) -> list[tuple[int, str]] | None:
    """Split a symbolic linear combination without splitting vector components."""

    stack: list[str] = []
    closing = {")": "(", "]": "[", ">": "<"}
    terms: list[tuple[int, str]] = []
    sign = 1
    start = 0
    for index, character in enumerate(value):
        if character in "([<":
            stack.append(character)
        elif character in closing:
            if not stack or stack.pop() != closing[character]:
                return None
        elif character in "+-" and not stack:
            prefix = value[start:index].strip()
            if prefix:
                terms.append((sign, prefix))
            elif index != 0:
                return None
            sign = 1 if character == "+" else -1
            start = index + 1
    if stack:
        return None
    final = value[start:].strip()
    if not final:
        return None
    terms.append((sign, final))
    return terms
