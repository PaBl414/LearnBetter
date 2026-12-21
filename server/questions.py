"""Build exercise questions from a frozen scope, keeping grading keys private."""

from collections import defaultdict
from functools import lru_cache
from itertools import chain, islice
import random
import re

from server.grading import text


LABELS = {
    "choice": "Wybierz odpowiedź.", "truth": "Czy ta para jest poprawna?", "match": "Połącz pary.",
    "written": "Wpisz odpowiedź.", "cloze": "Uzupełnij luki.", "number": "Podaj liczbę i jednostkę.",
    "formula": "Wpisz wzór.", "image": "Podaj nazwę ze zdjęcia.", "image-choice": "Wybierz obraz.",
    "diagram": "Wskaż obszar diagramu.", "dictation": "Zapisz usłyszany tekst.", "open": "Rozwiń odpowiedź.",
}
FALLBACKS = {
    "choice": "Zamień na pisemne, poszerz zakres albo dodaj wiarygodne warianty.", "truth": "Pisemne albo dodaj różne pary.",
    "match": "Pisemne albo wybierz zestaw z różnymi parami.", "cloze": "Oznacz luki i ich odpowiedzi w edytorze.",
    "number": "Dodaj liczbę i regułę jednostki w edytorze.", "formula": "Oznacz odpowiedź jako wzór w edytorze.",
    "image": "Dodaj obraz do strony pytania.", "image-choice": "Dodaj różne obrazy do stron odpowiedzi.",
    "diagram": "Dodaj obraz z opisanymi obszarami.", "dictation": "Dodaj nagranie na stronie ćwiczonej.",
    "open": "Dodaj wzorzec odpowiedzi i kryteria punktacji.",
}


def plain(value):
    # Formatting markers around prose should not become required keystrokes.
    value = re.sub(r"(\*\*|__|\+\+|==)([^\n]+?)\1", r"\2", value)
    value = re.sub(r"(?<!\w)(\*|_)([^\n*_]+?)\1(?!\w)", r"\2", value)
    value = re.sub(r"(?m)^\s*(?:[-*+] |[0-9]+\. )", "", value)
    return value.strip()


def candidate(card, direction):
    answer_side = direction
    prompt_side = "front" if direction == "back" else "back"
    options = card["options"]
    author = options.get("assessment", {}).get(answer_side, {})
    media = options.get("media", {})
    aliases = author.get("aliases", []) + (options.get("aliases", []) if answer_side == "back" else [])
    return {
        "card": card, "direction": direction, "prompt": card[prompt_side], "answer": plain(card[answer_side]),
        "aliases": [plain(item) for item in aliases if plain(item)], "language": card.get(answer_side + "_language") or card.get("language") or "pl",
        "author": author, "prompt_media": media.get(prompt_side, {}), "answer_media": media.get(answer_side, {}),
    }


def orientations(cards, direction, language):
    all_candidates = [candidate(card, side) for card in cards for side in ("back", "front")]
    if direction == "alternating":
        chosen = [all_candidates[2 * index + index % 2] for index in range(len(cards))]
    elif direction == "language":
        chosen = []
        for index in range(len(cards)):
            available = [item for item in all_candidates[2 * index:2 * index + 2] if item["language"] == language]
            if available:
                chosen.append(available[index % len(available)])
    else:
        chosen = [item for item in all_candidates if item["direction"] == direction]
    return all_candidates, chosen


def choices(values, rng):
    labels = list(values)
    rng.shuffle(labels)
    return [{"id": str(number), **item} for number, item in enumerate(labels, 1)]


def unique(values, normalize):
    distinct = {}
    for value in values:
        key = normalize(value)
        if key:
            distinct.setdefault(key, value)
    return list(distinct.values())


def build(cards, kind, direction, language, mode, diacritics, count, seed, available, *,
          spoken_languages=None, truth_pool_limit=None, match_limit=6, diagnostics=None, targets=None):
    rng = random.Random(seed)
    candidates, chosen = orientations(cards, direction, language)
    @lru_cache(maxsize=8192)
    def normalize(value):
        return text(plain(value), "strict", diacritics)

    relations = defaultdict(list)
    side_groups = defaultdict(list)
    material_groups = defaultdict(list)
    for item in candidates:
        side = (item["direction"], item["language"])
        relations[(*side, normalize(item["prompt"]))].append(item)
        side_groups[side].append(item)
        material_groups[(*side, item["card"]["material_id"])].append(item)

    @lru_cache(maxsize=2048)
    def answer_text(scope, material=None):
        pool = side_groups[scope] if material is None else material_groups[(*scope, material)]
        return unique((item["answer"] for item in pool), normalize)

    @lru_cache(maxsize=2048)
    def correct_answers(scope):
        return unique((value for other in relations[scope] for value in
                       [other["answer"], *other["aliases"], *other["author"].get("required", []),
                        *(alias for group in other["author"].get("required_aliases", []) for alias in group)]), normalize)

    def distractors(scope, card, excluded):
        custom = card["options"].get("distractors", []) if scope[0] == "back" else []
        seen = set(excluded)
        for value in chain(custom, answer_text(scope, card["material_id"]), answer_text(scope)):
            normalized = normalize(value)
            if normalized and normalized not in seen:
                seen.add(normalized)
                yield value

    created = []
    used_matching = set()
    truth_count = 0

    for item in chosen:
        if len(created) >= count:
            break
        card, author = item["card"], item["author"]
        if targets is not None and card["id"] not in targets:
            continue
        scope = (item["direction"], item["language"], normalize(item["prompt"]))
        related = relations[scope]
        corrects = correct_answers(scope)
        excluded = {normalize(value) for value in corrects}
        if diagnostics is not None:
            def warn(code):
                diagnostics.add((card["id"], card["material_id"], item["direction"], code))
            if len({normalize(other["answer"]) for other in related}) > 1:
                warn("equivalent")
            authored = [*(author.get("required") or [item["answer"]]),
                        *(card["options"].get("distractors", []) if item["direction"] == "back" else ())]
            if len({normalize(value) for value in authored}) < len(authored):
                warn("duplicate_options")
            if kind in {"choice", "truth"} and len(list(islice(distractors(scope[:2], card, excluded), 3))) < 3:
                warn("few_distractors")
            if kind == "dictation" and (item["answer_media"].get("audio") or {}).get("digest") not in available:
                warn("missing_audio")
        question = {
            "id": f"q{len(created) + 1}", "type": kind, "direction": item["direction"], "prompt": item["prompt"],
            "language": item["language"], "maximum": 1, "mode": mode, "diacritics": diacritics,
            "refs": [[card["id"], card["knowledge_revision"], item["direction"]]],
            "hint": card["options"].get("hint", ""), "explanation": card["options"].get("explanation", ""),
            "model": item["answer"],
        }
        stimulus = item["prompt_media"]
        if stimulus.get("image") in available:
            question["image"] = {key: stimulus[key] for key in ("image", "alt", "crop") if key in stimulus}
        required = author.get("required", [])
        required_aliases = author.get("required_aliases") or [[] for _ in required]
        written = {"answers": [[value, *aliases] for value, aliases in zip(required, required_aliases)] if required else [corrects],
                   "all": bool(required), "ordered": author.get("ordered", False)}
        if kind == "choice":
            wrongs = list(islice(distractors(scope[:2], card, excluded), 3))
            if not wrongs:
                continue
            valid = unique(required, normalize) if author.get("choice_all") else [item["answer"]]
            options = choices([{"label": label} for label in [*valid, *wrongs]], rng)
            question.update(choices=options, multiple=len(valid) > 1, key=[option["id"] for option in options if option["label"] in valid])
            question["model"] = " · ".join(valid)
        elif kind == "truth":
            wrongs = distractors(scope[:2], card, excluded)
            first = next(wrongs, None)
            if first is None:
                continue
            is_true = truth_count % 2 == (seed % 2)
            truth_count += 1
            prompt_side = "front" if item["direction"] == "back" else "back"
            related_prompts = {normalize(item["prompt"]), *(normalize(alias) for other in related
                                for alias in candidate(other["card"], prompt_side)["aliases"])}
            additional_valid = {normalize(other["answer"]) for prompt in related_prompts
                                for other in relations[(*scope[:2], prompt)]}
            valid_wrong = (label for label in chain((first,), wrongs) if normalize(label) not in additional_valid)
            false_options = list(islice(valid_wrong, truth_pool_limit))
            if not false_options:
                continue
            displayed = item["answer"] if is_true else rng.choice(false_options)
            question.update(proposed=displayed, key=["yes" if is_true else "no"])
        elif kind == "match":
            if card["id"] in used_matching:
                continue
            pairs, right = [], set()
            for other in chain((item,), side_groups[scope[:2]]):
                ref = other["card"]["id"]
                pair_left = normalize(other["prompt"])
                pair_right = normalize(other["answer"])
                if ref in used_matching or pair_right in right or not pair_left or not pair_right:
                    continue
                right.add(pair_right)
                pairs.append(other)
                if len(pairs) == match_limit:
                    break
            if len(pairs) < 2:
                continue
            used_matching.update(other["card"]["id"] for other in pairs)
            labels = choices([{"label": other["answer"]} for other in pairs], rng)
            keys = {label["label"]: label["id"] for label in labels}
            prompts = [{"id": str(index), "label": other["prompt"]} for index, other in enumerate(pairs, 1)]
            equivalents = {prompt["id"]: [keys[other["answer"]] for other in pairs
                           if normalize(other["prompt"]) == normalize(item["prompt"])]
                           for prompt, item in zip(prompts, pairs)}
            question.update(prompt="", left=prompts, choices=labels, maximum=len(pairs),
                key={left_item["id"]: keys[other["answer"]] for left_item, other in zip(prompts, pairs)},
                equivalent=equivalents,
                refs=[[other["card"]["id"], other["card"]["knowledge_revision"], other["direction"]] for other in pairs],
                model=" · ".join(f"{other['prompt']} → {other['answer']}" for other in pairs))
            question.pop("image", None)
        elif kind == "cloze":
            cloze = author.get("cloze")
            if not cloze:
                continue
            question.update(prompt=cloze["prompt"], fields=len(cloze["answers"]), key={"answers": cloze["answers"]},
                            model=" · ".join(group[0] for group in cloze["answers"]))
        elif kind == "number":
            numeric = author.get("numeric")
            if not numeric:
                continue
            question.update(key=numeric, model=(str(numeric["value"]) + " " + numeric["unit"]).strip())
        elif kind == "formula":
            if not author.get("formula"):
                continue
            value = item["answer"].removeprefix("$").removesuffix("$")
            question.update(key=value, model=value)
        elif kind == "open":
            rubric = author.get("rubric")
            if not rubric:
                continue
            question.update(key=rubric, criteria=rubric["criteria"], model=rubric["sample"],
                            maximum=sum(criterion["points"] for criterion in rubric["criteria"]))
        elif kind == "image-choice":
            answer = item["answer_media"].get("image")
            if answer not in available:
                continue
            valid = {other["answer_media"].get("image") for other in related}
            pool = chain(material_groups[(*scope[:2], card["material_id"])], side_groups[scope[:2]])
            distractors = list(dict.fromkeys(other["answer_media"].get("image") for other in pool
                if other["answer_media"].get("image") in available and other["answer_media"]["image"] not in valid
                and normalize(other["answer"]) not in excluded))[:3]
            if not distractors:
                continue
            picture_options = choices([{"image": digest} for digest in [answer, *distractors]], rng)
            question.update(choices=picture_options, key=[option["id"] for option in picture_options if option["image"] == answer])
        elif kind == "diagram":
            diagram = next((media for media in (stimulus, item["answer_media"])
                            if media.get("image") in available and any(region["label"] for region in media.get("regions", []))), None)
            if diagram is None:
                continue
            regions = [region for region in diagram["regions"] if region["label"]]
            active = next((region for region in regions if normalize(region["label"]) == normalize(item["answer"])),
                          rng.choice(regions))
            masked = [{"id": region["id"], "shape": region["shape"], "points": region["points"], "mask": True}
                      for region in regions]
            question.update(prompt=active["label"], image={"image": diagram["image"], "regions": masked},
                            key=[active["id"]], model=f"Obszar {regions.index(active) + 1}")
        else:
            if not item["answer"] and not required:
                continue
            if not corrects and not required:
                written["answers"] = [[item["answer"]]]
                question["mode"] = "literal"
            if kind == "image":
                if "image" not in question:
                    continue
                question["prompt"] = ""
                question["image"].pop("alt", None)
            if kind == "dictation":
                clip = item["answer_media"].get("audio") or {}
                recorded = clip.get("digest") in available
                if not recorded and item["language"] not in (spoken_languages or ()):
                    continue
                question.pop("image", None)
                question["prompt"] = ""
                if recorded:
                    question["audio"] = clip
                if spoken_languages is not None:
                    if not item["answer"]:
                        continue
                    context = plain(item["prompt"])
                    if context and normalize(item["answer"]) and normalize(item["answer"]) not in normalize(context):
                        question["listening_context"] = context
                    if not normalize(item["answer"]):
                        question["mode"] = "literal"
                    if not recorded:
                        question["speech_text"] = item["answer"]
                    question.update(key={"answers": [[item["answer"]]]}, fields=1, model=item["answer"])
                    created.append(question)
                    continue
            question.update(key=written, fields=len(written["answers"]) if written["all"] else 1,
                            model=" · ".join(required) if required else " / ".join(
                                unique([other["answer"] for other in related], normalize)) or item["answer"])
        created.append(question)
    return created


def public(question, *, graded=False):
    redacted = {"key", "refs", "model", "explanation", "equivalent", "speech_text", "listening_context", "citations"}
    if graded:
        redacted |= {"hint", "criteria"} if question["type"] != "open" else {"hint"}
    data = {field: value for field, value in question.items() if field not in redacted}
    if "image" in data and question["type"] in {"diagram", "image"}:
        data["image"] = {key: item for key, item in data["image"].items() if key != "alt"}
    return data
