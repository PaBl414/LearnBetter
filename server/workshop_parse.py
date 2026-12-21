"""Lossless offsets for a bounded, local note parser."""
import csv
from hashlib import sha256
from itertools import chain
import re
from server.assessment import Cloze
from server.library import encode

def fingerprint(value):
    return sha256(encode(value).encode("utf-8")).hexdigest()

def parse_notes(text, mode="auto", cursor=None):
    if len(text) > 100_000 or len(text.encode("utf-8")) > 524288:
        raise ValueError("Note too long")
    if mode not in {"auto", "colon", "tab", "pipe", "dash"}:
        raise ValueError("Invalid mode")
    signature = fingerprint([text, mode])
    start_at = 0
    if cursor:
        try:
            sig, value = cursor.split(":")
            start_at = int(value)
            if sig != signature or start_at < 0:
                raise ValueError
        except ValueError:
            raise ValueError("Invalid cursor") from None
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    result, section, i, fenced, count = [], "", 0, False, 0
    while i < len(lines):
        start = i
        raw = lines[i].strip()
        i += 1
        if not raw:
            continue
        if raw.startswith(("```", "~~~", "$$")):
            fenced = not fenced
            continue
        if not fenced and re.match(r"^#{1,6}\s+", raw):
            section = raw.lstrip("#").strip()
            continue
        content = re.sub(r"^\s*(?:\d+[.)]|[-*])\s+", "", raw)
        pair, status, reason = None, "unparsed", "manual"
        if not fenced and not re.search(r"https?://|[=<>]|^`", content):
            delimiters = ("\t", "|") if mode == "auto" else {"tab": ("\t",), "pipe": ("|",)}.get(mode, ())
            present = [d for d in delimiters if d in content]
            if len(present) == 1:
                delimiter = present[0]
                try:
                    first = re.sub(r"^\s*(?:\d+[.)]|[-*])\s+", "", lines[start])
                    reader = csv.reader(chain([first], iter(lines[start+1:])), delimiter=delimiter, strict=True, skipinitialspace=True)
                    row = next(reader)
                    if len(row) == 2 and all(x.strip() for x in row):
                        pair = tuple(x.strip() for x in row)
                        i = start + reader.line_num
                    else:
                        status, reason = "review", "ambiguous"
                except (csv.Error, StopIteration):
                    status, reason = "review", "ambiguous"
            elif present:
                status, reason = "review", "ambiguous"
            elif mode in {"auto", "dash", "colon"}:
                pattern = r"\s+[-–—]\s+" if mode != "colon" else r":\s+"
                parts = re.split(pattern, content)
                if len(parts) == 2 and all(p.strip() for p in parts) and (mode != "colon" or
                    1 <= len(parts[0].strip()) <= 80 and not parts[0].strip().isdigit() and ":" not in parts[1]):
                    pair = tuple(p.strip() for p in parts)
                elif len(parts) > 1:
                    status, reason = "review", "ambiguous"
                elif mode == "auto" and content.endswith("?") and i < len(lines):
                    answer = lines[i].strip()
                    if answer and not answer.startswith("#") and not answer.endswith("?"):
                        pair = (content, answer)
                        i += 1
        a, b = offsets[start], offsets[i]
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b-1].isspace():
            b -= 1
        if count >= start_at:
            if len(result) == 50:
                return {"items": result, "cursor": f"{signature}:{count}"}
            if pair and any(len(p)>4000 for p in pair):
                pair, status, reason = None, "review", "too_long"
            result.append({"start": a, "end": b, "line": start+1, "section": section,
                           "status": "pair" if pair else status, "reason": None if pair else reason,
                           "front": pair[0] if pair else content[:4000], "back": pair[1] if pair else "",
                           "excerpt": text[a:b]})
        count += 1
    if start_at > count:
        raise ValueError("Invalid cursor")
    return {"items": result, "cursor": None}

def build_cloze(text, ranges):
    if not 1 <= len(ranges) <= 12 or len(text) > 4000:
        raise ValueError("Invalid cloze selection")
    front, prompt, answers = [], [], []
    end = 0
    for index, (a, b) in enumerate(sorted(ranges), 1):
        if not end <= a < b <= len(text) or not text[a:b].strip() or b-a>512:
            raise ValueError("Invalid cloze range")
        front.extend((text[end:a], "…"))
        prompt.extend((text[end:a], "{{" + str(index) + "}}"))
        answers.append(text[a:b])
        end = b
    front.append(text[end:])
    prompt.append(text[end:])
    visible, back = "".join(front), " | ".join(answers)
    if len(back)>4000:
        raise ValueError("Answer too long")
    cloze = Cloze(prompt="".join(prompt), answers=[[a] for a in answers])
    return {"front": visible, "back": back, "options": {"assessment":{"back":{"cloze":cloze.model_dump(mode="json")}}},
            "warnings": [a for a in answers if a.casefold() in visible.casefold()]}

