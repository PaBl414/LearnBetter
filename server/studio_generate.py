"""Generate source-linked material drafts and render approved podcast scripts."""

import re
import wave

from imageio_ffmpeg import get_ffmpeg_exe

from server.ai_runtime import AIError, ensure_running
from server.document_media import local_command
from server.studio_content import request, validated

SECTION = ('{"heading":"tytuł sekcji","summary":"streszczenie",'
           '"terms":[["pojęcie","definicja"]],"qa":[["pytanie","odpowiedź"]],"refs":["ID"]}')
QUESTION = ('{"prompt":"zadanie","answer":"wzorzec",'
            '"explanation":"uzasadnienie","criteria":[{"label":"kryterium","points":1}],'
            '"options":[],"refs":["ID"]}')
DIALOGUE = '{"chapter":"nazwa rozdziału","turns":[["A","kwestia"],["B","kwestia"]],"refs":["ID"]}'
SOLUTION = ('{"problem":"treść zadania","hints":["podpowiedź"],"solution":"kolejne kroki i wynik",'
            '"similar":"nowe zadanie do treningu","refs":["ID"]}')
WORDS_PER_MINUTE = 140


def section(call, records, topic, previous=None):
    rules = ("Przygotuj streszczenie do trzech zdań oraz co najwyżej dwie pary pojęcie-definicja i pytanie-odpowiedź. "
             "Zachowaj krótki format JSON i podaj źródła.")
    draft = request(call, rules, SECTION, records, maximum=340, temat=topic, poprzednia_wersja=previous)
    refs = draft.get("refs")
    tables = [draft.get("terms"), draft.get("qa")]
    if any(not isinstance(table, list) or not table or any(not isinstance(pair, list) or len(pair) != 2 for pair in table)
           for table in tables):
        raise AIError("Model nie podał par pojęć i pytań dla sekcji.")
    terms, questions = ([{"front": front, "back": back, "refs": refs} for front, back in table[:2]] for table in tables)
    return {"heading": draft.get("heading"), "summary": draft.get("summary"), "glossary": terms,
            "questions": questions, "cards": terms + questions, "refs": refs}


def generate(call, kind, body, records, active):
    topic = body["prompt"] or records[0]["title"]
    if kind == "guide":
        if len(records) > 120:
            raise AIError("Podziel materiał na mniejsze części. Jedno opracowanie może objąć 120 fragmentów źródłowych.")
        sections = []
        for start in range(0, len(records), 3):
            ensure_running(active)
            sections.append(section(call, records[start:start + 3], topic))
        value = {"sections": sections}
    elif kind == "bank":
        questions = []
        requested = body["question_types"]
        for offset in range(body["count"]):
            ensure_running(active)
            question_kind = requested[offset % len(requested)]
            start = offset % len(records)
            excerpt = (records[start:] + records[:start])[:2]
            instructions = {
                "choice": "Podaj trzy różne warianty. Pole answer musi być dokładną treścią jedynej poprawnej opcji.",
                "written": "Zadaj pytanie na krótką odpowiedź. Ustaw options na pustą listę.",
                "open": "Poproś o krótkie uzasadnienie lub rozwiązanie. Ustaw options na pustą listę.",
            }[question_kind]
            result = request(call, "Utwórz jedno krótkie zadanie zastosowania wiedzy z uzasadnieniem i jednym kryterium. "
                             "Nie powtarzaj poprzednich. " + instructions, QUESTION, excerpt, maximum=380,
                             temat=topic, poziom=body["difficulty"], użyte=[item["prompt"][:140] for item in questions[-6:]])
            questions.append(result | {"kind": question_kind})
        value = {"minutes": body["minutes"], "difficulty": body["difficulty"], "topic": topic[:160],
                 "hidden": body["hidden"], "questions": questions}
    elif kind == "podcast":
        lines = []
        chapters = []
        words = 0
        target = body["minutes"] * WORDS_PER_MINUTE
        for position in range(60):
            if words >= target:
                break
            ensure_running(active)
            start = position * 2 % len(records)
            excerpt = (records[start:] + records[:start])[:3]
            generated = request(call, "Napisz nowy rozdział rozmowy A i B. Użyj 4–7 pełnych kwestii po 25–40 słów "
                                "każda i maksymalnie 500 znaków. Zwróć pary mówca-kwestia. "
                                "Rozwiń wątek z podanego materiału bez powtarzania poprzednich rozdziałów.",
                                DIALOGUE, excerpt, maximum=680, cel=topic, rozdział=position + 1,
                                łączna_długość_min=body["minutes"], przygotowano_słów=words, docelowa_liczba_słów=target,
                                poprzednie_rozdziały=chapters[-5:])
            turns = generated.get("turns")
            if not isinstance(turns, list) or any(not isinstance(pair, list) or len(pair) != 2 for pair in turns):
                raise AIError("Model nie zwrócił kwestii dwóch głosów.")
            chapter = generated.get("chapter")
            refs = generated.get("refs")
            segment = [{"speaker": speaker, "chapter": chapter, "text": value, "refs": refs} for speaker, value in turns]
            clean = validated("podcast", {"minutes": body["minutes"], "goal": topic[:160],
                                          "lines": segment})["lines"]
            if lines and [line["text"] for line in clean] == [line["text"] for line in lines[-len(clean):]]:
                continue
            chapter_words = sum(len(re.findall(r"\b\w+\b", line["text"])) for line in clean)
            if chapter_words < 20:
                continue
            words += chapter_words
            lines.extend(clean)
            chapters.append(chapter)
        if words < target:
            raise AIError("Model nie przygotował dość tekstu na wybraną długość podcastu. Dodaj bogatsze źródła lub skróć cel.")
        value = {"minutes": body["minutes"], "goal": topic[:160], "lines": lines}
    else:
        generated = request(call, "Przygotuj zadanie i szkic rozwiązania na podstawie źródeł. Podaj kilka wskazówek.",
                            SOLUTION, records[:4], temat=topic)
        value = generated | {"subject": topic[:160], "book": "Własne materiały", "chapter": "Szkic", "number": "1",
                             "author": "LernBetter", "origin": "Szkic lokalnego modelu", "checked": False}
    return validated(kind, value)


VOICES = {"A": "pl_PL-darkman-medium", "B": "pl_PL-gosia-medium"}


def synthesize(media, lines, path, active, target_minutes):
    from io import BytesIO

    memory = isinstance(path, BytesIO)
    cues = []
    frames, rate = 0, None
    with wave.open(path if memory else str(path), "wb") as target:
        for line in lines:
            ensure_running(active)
            audio_path = media.speech(line["text"], "pl", VOICES[line["speaker"]], 100)
            with wave.open(BytesIO(audio_path) if isinstance(audio_path, bytes) else str(audio_path), "rb") as source:
                if rate is None:
                    rate = source.getframerate()
                    target.setparams(source.getparams())
                if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (
                    rate, target.getnchannels(), target.getsampwidth()
                ):
                    raise AIError("Głosy podcastu muszą mieć zgodny format PCM.")
                start = frames / rate
                if memory and (frames + source.getnframes()) * source.getsampwidth() * source.getnchannels() > 140 * 1024**2:
                    raise AIError("Nagranie podcastu przekracza 140 MiB.")
                target.writeframes(source.readframes(source.getnframes()))
                frames += source.getnframes()
                cues.append({"start": start, "end": frames / rate})
    actual = frames / rate
    ratio = actual / (60 * target_minutes)
    if not memory and 0.80 <= ratio <= 1.30 and abs(actual - 60 * target_minutes) > 2:
        adjusted = path.with_name("paced.wav")
        local_command([get_ffmpeg_exe(), "-nostdin", "-v", "error", "-i", str(path),
                       "-af", f"atempo={ratio:.8f}", str(adjusted)], 90,
                      "Nie powiodło się wyrównanie tempa podcastu.", active)
        with wave.open(str(adjusted), "rb") as result:
            duration = result.getnframes() / result.getframerate()
        adjusted.replace(path)
        scale = duration / actual
        cues = [{key: value * scale for key, value in cue.items()} for cue in cues]
    return cues
