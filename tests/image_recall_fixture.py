"""Generate original labelled test maps without downloading assets."""

from io import BytesIO
from uuid import uuid4

from PIL import Image, ImageDraw

from server.editor import Editor, SetDraft
from server.media import Media


def command(library, revision=0):
    return {"operation_id": str(uuid4()), "installation_id": library.installation_id, "base_revision": revision}


def seed_map(library, deck, count=12, *, flaws=False, tall=False):
    width, height = (720, 1280) if tall else (1600, 900)
    image = Image.new("RGB", (width, height), "#d8eff6")
    draw = ImageDraw.Draw(image)
    columns = 10 if count == 80 else 4
    rows = (count + columns - 1) // columns
    regions = []
    for index in range(count):
        column, row = index % columns, index // columns
        left, top = .06 + .9 * column / columns, .09 + .86 * row / rows
        right, bottom = left + .70 / columns, top + .62 / rows
        label = f"Park {index + 1}"
        if flaws and index in {1, 2}:
            label = "Park taki sam"
        if flaws and index == 0:
            label = ""
        if flaws and index == count - 1:
            left, right = .93, .99
        if not flaws and index == 0:
            label = "Żółty park"
        if not flaws and index == 1:
            left, top, right, bottom = .06 + .70 / columns, .09, .06 + 1.60 / columns, .09 + .62 / rows
        shape = "polygon" if index == 4 else "rect"
        points = [[left, top], [right, bottom]] if shape == "rect" else [
            [left, top], [right, top], [(left + right) / 2, (top + bottom) / 2], [right, bottom], [left, bottom],
        ]
        regions.append({"id": str(uuid4()), "shape": shape, "points": points, "label": label,
                        "definition": f"Obiekt testowy z numerem {index + 1}.", "mask": True})
        draw.rectangle((left * width, top * height, right * width, bottom * height), outline="#283246", width=2)
        draw.text((left * width + 4, top * height + 4), label, fill="#131b2b")
    stream = BytesIO()
    image.save(stream, format="PNG")
    digest = Media(library).upload(deck, stream.getvalue(), "image")
    editor = Editor(library)
    draft = editor.read(deck)
    if not draft["rows"]:
        draft["rows"].append({"id": str(uuid4()), "front": "Mapa", "back": "Opis mapy", "options": {}})
    card = draft["rows"][0]
    card.setdefault("options", {}).setdefault("media", {})["front"] = {
        "image": digest, "alt": "Tekst autora", "regions": regions, "crop": [0, 0, .925, 1] if flaws else None,
    }
    version = draft.pop("revision")
    draft.pop("saved_at")
    editor.save(deck, "fixture", command(library, version), SetDraft.model_validate(draft).model_dump(mode="json"))
    return card["id"], digest, regions
