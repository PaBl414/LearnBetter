"""Delimited text, workbook previews and portable set archives."""

import csv
from io import BytesIO, StringIO
import json
from pathlib import PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import load_workbook

from server.backup import media_key
from server.editor import SetDraft, media_refs
from server.media import Media


MAX_ROWS = 5000
MAX_ARCHIVE = 48 * 1024 * 1024


def checked_zip(data):
    archive = ZipFile(BytesIO(data))
    try:
        entries = archive.infolist()
        if (len(entries) > 4000 or len({entry.filename for entry in entries}) != len(entries)
                or sum(entry.file_size for entry in entries) > MAX_ARCHIVE):
            raise ValueError("Archiwum przekracza dozwolony rozmiar lub zawiera powtórzone pliki.")
        if any(PurePosixPath(entry.filename).is_absolute() or ".." in PurePosixPath(entry.filename).parts for entry in entries):
            raise ValueError("Nieprawidłowa ścieżka w archiwum.")
    except Exception:
        archive.close()
        raise
    return archive


def custom_breaks(text, separator, delimiter):
    if separator is None:
        return text
    if not separator or separator == delimiter or '"' in separator or "\r" in separator or "\n" in separator:
        raise ValueError("Użyj innego separatora rekordów.")
    parts, quoted, field_start, index = [], False, True, 0
    while index < len(text):
        char = text[index]
        if quoted and char == '"' and text[index:index + 2] == '""':
            parts.append('""')
            index += 2
            continue
        if not quoted and text.startswith(separator, index):
            parts.append("\n")
            index += len(separator)
            field_start = True
            continue
        if char == '"' and (quoted or field_start):
            quoted = not quoted
        if not quoted:
            field_start = char in (delimiter, "\n", "\r")
        parts.append(char)
        index += 1
    return "".join(parts)


def preview(data, kind, *, delimiter="\t", records=None, encoding="utf-8-sig",
            sheet=None, front=0, back=1, header=False):
    if front == back:
        raise ValueError("Wybierz dwie różne kolumny.")
    if kind == "xlsx":
        with checked_zip(data):
            pass
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            sheets = workbook.sheetnames
            if sheet is not None and sheet not in sheets:
                raise ValueError("Nie znaleziono wybranego arkusza.")
            values = workbook[sheet or sheets[0]].iter_rows(values_only=True, max_col=max(front, back) + 1)
            return collect(values, front, back, header) | {"sheets": sheets}
        finally:
            workbook.close()
    if len(delimiter) != 1 or delimiter in ('"', "\r", "\n"):
        raise ValueError("Wybierz jeden znak separatora pól.")
    text = custom_breaks(data.decode(encoding), records, delimiter)
    reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
    parsed = collect(reader, front, back, header)
    return parsed | {"sheets": []}


def collect(values, front, back, header):
    seen, rows, issues = set(), [], []
    for line, row in enumerate(values, 1):
        if line == 1 and header:
            continue
        if line > MAX_ROWS + int(header):
            raise ValueError("Limit importu to 5000 wierszy.")
        pair = tuple(str(row[col]) if col < len(row) and row[col] is not None else "" for col in (front, back))
        if not row:
            continue
        if any(len(side) > 4000 for side in pair):
            issues.append({"line": line, "kind": "length"})
            continue
        key = tuple(side.strip().casefold() for side in pair)
        if not all(key):
            issues.append({"line": line, "kind": "incomplete"})
        elif key in seen:
            issues.append({"line": line, "kind": "duplicate"})
        seen.add(key)
        rows.append({"line": line, "front": pair[0], "back": pair[1]})
    return {"rows": rows, "issues": issues}


def text_export(rows, separator):
    destination = StringIO(newline="")
    writer = csv.writer(destination, delimiter=separator, lineterminator="\r\n")
    writer.writerows((row["front"], row["back"]) for row in rows)
    return destination.getvalue().encode("utf-8-sig")


def set_export(library, content):
    payload = BytesIO()
    draft = SetDraft.model_validate({key: content[key] for key in ("title", "description", "language", "rows")})
    data = draft.model_dump(mode="json")
    attachments = sorted({digest for row in data["rows"] for _, _, digest in media_refs(row)})
    with library.media_lock, ZipFile(payload, "w", ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps({"format": 1, "set": data}, ensure_ascii=False))
        size = len(archive.read("manifest.json"))
        for digest in attachments:
            key = media_key(digest)
            source = library.media_path(digest)
            size += source.stat().st_size
            if size > MAX_ARCHIVE:
                raise ValueError("Zestaw przekracza limit pakietu 48 MiB.")
            archive.write(source, key)
    return payload.getvalue()


def read_set(data):
    from hashlib import sha256
    with checked_zip(data) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if not isinstance(manifest, dict) or manifest.get("format") != 1:
            raise ValueError("Nieobsługiwana wersja pakietu.")
        content = SetDraft.model_validate(manifest["set"]).model_dump(mode="json")
        attachment_kinds = {}
        for row in content["rows"]:
            for _, kind, digest in media_refs(row):
                if digest in attachment_kinds and attachment_kinds[digest] != kind:
                    raise ValueError("Niezgodny rodzaj załącznika.")
                attachment_kinds[digest] = kind
        if set(archive.namelist()) != {"manifest.json", *(media_key(digest) for digest in attachment_kinds)}:
            raise ValueError("Manifest nie odpowiada plikom pakietu.")
        attachments = {}
        for digest, kind in attachment_kinds.items():
            raw = archive.read(media_key(digest))
            if sha256(raw).hexdigest() != digest:
                raise ValueError("Suma kontrolna załącznika jest nieprawidłowa.")
            Media.check(raw, kind)
            attachments[digest] = (kind, raw)
    return content, attachments
