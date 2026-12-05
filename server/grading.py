"""Deterministic, versioned assessment rules."""

from decimal import Decimal, InvalidOperation, localcontext
from difflib import SequenceMatcher
import re
import unicodedata


VERSION = "assessment-1"
NUMBER = re.compile(r"([+\-−]?(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)(?:[eE][+\-]?[0-9]{1,3})?)(?:\s*([^\s].*))?", re.ASCII)
NEGATIONS = {"nie", "nigdy", "bez", "brak", "not", "no", "never", "without", "cannot", "can't", "don't"}
UNITS = {"meters", "metres", "meter", "grams", "kilogram", "kelvin", "joules", "volts", "seconds",
         "minuty", "sekund", "godzin", "metrów", "gramów", "stopni", "procent", "liters", "litres"}
GUARDED = re.compile(r"[\d+−=<>±°/%^×÷*²³]", re.UNICODE)


def text(value, mode="strict", diacritics=True):
    value = unicodedata.normalize("NFC", value.strip())
    if mode != "literal":
        value = value.lower().rstrip(".!?").rstrip()
    if not diacritics:
        value = "".join(c for c in unicodedata.normalize("NFD", value.replace("ł", "l").replace("Ł", "L"))
                        if not unicodedata.combining(c))
    return value


def difference(left, right):
    return [{"kind": operation, "given": left[a:b], "expected": right[c:d]}
            for operation, a, b, c, d in SequenceMatcher(None, left, right, autojunk=False).get_opcodes()]


def one_edit(left, right):
    if left == right or abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        changes = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
        return len(changes) == 1 or (len(changes) == 2 and changes[1] == changes[0] + 1
                                     and left[changes[0]:changes[1] + 1] == right[changes[0]:changes[1] + 1][::-1])
    shorter, longer = sorted((left, right), key=len)
    index = next((i for i, (a, b) in enumerate(zip(shorter, longer)) if a != b), len(shorter))
    return shorter[index:] == longer[index + 1:]


def protected(given, expected):
    return bool(GUARDED.search(given) or GUARDED.search(expected)) or (
        set(re.findall(r"[\w']+", given)) & NEGATIONS != set(re.findall(r"[\w']+", expected)) & NEGATIONS
    )


def compare(given, correct, mode, diacritics):
    literal = text(given, mode, diacritics)
    target = text(correct, mode, diacritics)
    if literal == target and target:
        return "match"
    if mode == "literal" or not literal or protected(literal, target):
        return "no"
    if not diacritics or text(given, mode, False) != text(correct, mode, False):
        words, keys = literal.split(), target.split()
        if mode == "tolerant" and len(words) == len(keys):
            differing = [(word, key) for word, key in zip(words, keys) if word != key]
            if len(differing) == 1:
                word, key = differing[0]
                if (len(key) >= 6 and word.isalpha() and key.isalpha()
                        and word not in NEGATIONS | UNITS and key not in NEGATIONS | UNITS
                        and (not diacritics or accents(word) == accents(key))
                        and one_edit(word, key)):
                    return "typo"
        if mode == "meaning":
            return "review"
    return "no"


def accents(value):
    return sorted(c for c in unicodedata.normalize("NFD", value.replace("ł", "l\u0335")) if unicodedata.combining(c))


def number(value, language):
    match = NUMBER.fullmatch(unicodedata.normalize("NFC", value.strip()))
    if match is None or ("," in match[1] and language != "pl"):
        return None
    try:
        return Decimal(match[1].replace(",", ".").replace("−", "-")), match[2] or ""
    except InvalidOperation:
        return None


def result(points, maximum, rule, *, pending=False, **fields):
    return {"points": points, "maximum": maximum, "rule": rule, "pending": pending,
            "correct": points == maximum and not pending, **fields}


def evaluate(question, given):
    kind, key = question["type"], question["key"]
    maximum = question["maximum"]
    empty = given is None or given == [] or given == {} or (isinstance(given, str) and not given.strip())
    if empty:
        return result(0, maximum, "empty")
    if kind in {"choice", "truth", "image-choice", "diagram"}:
        correct = isinstance(given, list) and all(isinstance(item, str) for item in given) and (
            set(given) == set(key) and len(given) == len(set(given)))
        return result(maximum if correct else 0, maximum, "selection")
    if kind == "match":
        if not isinstance(given, dict):
            return result(0, maximum, "pairs")
        equivalents = question.get("equivalent", {})
        values = list(given.values())
        matches = [ident for ident, expected in key.items() if given.get(ident) in equivalents.get(ident, [expected])
                   and values.count(given.get(ident)) == 1]
        return result(len(matches), maximum, "pairs", matched=matches)
    if kind == "number":
        parsed = number(given, question["language"]) if isinstance(given, str) else None
        with localcontext() as context:
            context.prec = 100
            expected, tolerance = Decimal(key["value"]), Decimal(key["tolerance"])
            if key["relative"]:
                tolerance *= abs(expected)
            correct = parsed is not None and parsed[1] == key["unit"] and (
                parsed[0] == expected if tolerance == 0 else abs(parsed[0] - expected) <= tolerance
            )
        return result(int(correct), maximum, "relative" if key["relative"] else "absolute")
    if kind == "formula":
        correct = isinstance(given, str) and text(given, "literal") == text(key, "literal")
        return result(int(correct), maximum, "formula", diff=difference(given if isinstance(given, str) else "", key))
    if kind == "open":
        return result(0, maximum, "rubric", pending=isinstance(given, str) and bool(given.strip()))

    groups = key["answers"]
    mode = question["mode"]
    marks = question["diacritics"]
    if kind == "cloze":
        answers = given if isinstance(given, list) else []
        if len(answers) != len(groups):
            return result(0, maximum, mode)
    elif key.get("all"):
        answers = given if isinstance(given, list) else [given] if len(groups) == 1 else []
        if len(answers) != len(groups):
            return result(0, maximum, mode)
    else:
        answers = [given]

    if not all(isinstance(answer, str) and answer.strip() for answer in answers):
        return result(0, maximum, "empty")
    if kind != "cloze" and key.get("all") and not key.get("ordered"):
        states = [[{compare(answer, target, mode, marks) for target in group} for group in groups] for answer in answers]
        def exact_assignment(allowed):
            assignment = {}
            def place(index, seen):
                for dest, cell in enumerate(states[index]):
                    if dest in seen or not cell & allowed:
                        continue
                    seen.add(dest)
                    if dest not in assignment or place(assignment[dest], seen):
                        assignment[dest] = index
                        return True
                return False
            return all(place(index, set()) for index in range(len(answers)))
        correct = exact_assignment({"match", "typo"})
        pending = mode == "meaning" and not correct and exact_assignment({"match", "typo", "review"})
        return result(maximum if correct else 0, maximum, mode, pending=pending)

    states = []
    for answer, group in zip(answers, groups):
        alternatives = [compare(answer, target, mode, marks) for target in group]
        states.append(next((state for state in ("match", "typo", "review") if state in alternatives), "no"))
    pending = "review" in states and "no" not in states
    correct = all(state in {"match", "typo"} for state in states)
    rule = "tolerant-typo" if correct and "typo" in states else mode
    return result(maximum if correct else 0, maximum, rule, pending=pending,
                  diff=difference(answers[0], groups[0][0]))
