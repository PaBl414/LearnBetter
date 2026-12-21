"""Read a single document unit in a short-lived worker process."""

import json
from io import BytesIO
import math
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys
from zipfile import BadZipFile, ZipFile
from contextlib import closing

from defusedxml import ElementTree as XML
from defusedxml.common import DefusedXmlException


MAX_UPLOAD = 32 * 1024 * 1024
MAX_TEXT = 2 * 1024 * 1024
MAX_EXPANDED = 128 * 1024 * 1024
MAX_XML = 12 * 1024 * 1024
MAX_UNITS = 1500
PART_LENGTH = 8000
BLOCKED = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
FORMAT = {".txt": "text", ".md": "markdown", ".pdf": "pdf", ".docx": "docx", ".pptx": "pptx"}
FORMAT.update(dict.fromkeys((".jpg", ".jpeg", ".png", ".webp"), "image"))
FORMAT.update(dict.fromkeys((".wav", ".mp3", ".m4a", ".webm"), "audio"))
CONTENT_TYPE = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
}
SCHEMAS = {
    "docx": ("wordprocessingml", "document"),
    "pptx": ("presentationml", "presentation"),
    "slide": ("presentationml", "sld"),
}
VISUAL = {"drawing", "pict", "pic", "oMath", "oMathPara", "graphicFrame", "tbl", "object"}


class DocumentError(ValueError):
    pass


def decode_text(raw):
    if len(raw) > MAX_TEXT:
        raise DocumentError("Plik tekstowy przekracza 2 MiB.")
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        value = raw.decode(encoding)
    except UnicodeError as error:
        raise DocumentError("Tekst wymaga kodowania UTF-8 lub UTF-16 z BOM.") from error
    if BLOCKED.search(value):
        raise DocumentError("Plik tekstowy zawiera niedozwolone znaki sterujące.")
    return value.replace("\r\n", "\n").replace("\r", "\n")


def validate_header(filename, path, size):
    if not filename or len(filename) > 180 or any(character in filename for character in ("/", "\\", ":")) or BLOCKED.search(filename) or "\n" in filename or "\r" in filename:
        raise DocumentError("Nieprawidłowa nazwa dokumentu.")
    extension = Path(filename).suffix.lower()
    kind = FORMAT.get(extension)
    if not kind:
        raise DocumentError("Wybierz obsługiwany dokument, zdjęcie lub plik audio.")
    if not size or size > MAX_UPLOAD:
        raise DocumentError("Dokument musi mieścić się w limicie 32 MiB i zawierać dane.")
    if kind in {"text", "markdown"}:
        if size > MAX_TEXT:
            raise DocumentError("Plik tekstowy przekracza 2 MiB.")
        decode_text(path.getvalue() if isinstance(path, BytesIO) else path.read_bytes())
    else:
        if isinstance(path, BytesIO):
            head = path.getbuffer()[:1024].tobytes()
        else:
            with path.open("rb") as stream:
                head = stream.read(1024)
        if kind == "pdf" and not re.search(rb"%PDF-[12]\.\d", head):
            raise DocumentError("Plik nie ma nagłówka PDF.")
        if kind in CONTENT_TYPE and not head.startswith(b"PK\x03\x04"):
            raise DocumentError("Plik nie ma nagłówka archiwum Open XML.")
        signatures = {
            ".jpg": head.startswith(b"\xff\xd8\xff"), ".jpeg": head.startswith(b"\xff\xd8\xff"),
            ".png": head.startswith(b"\x89PNG\r\n\x1a\n"),
            ".webp": head.startswith(b"RIFF") and head[8:12] == b"WEBP",
            ".wav": head.startswith(b"RIFF") and head[8:12] == b"WAVE",
            ".mp3": head.startswith(b"ID3") or len(head) > 2 and head[0] == 255 and head[1] & 224 == 224,
            ".m4a": head[4:8] == b"ftyp",
            ".webm": head.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in head[:64],
        }
        if kind in {"image", "audio"} and not signatures[extension]:
            raise DocumentError("Nagłówek pliku nie odpowiada jego rozszerzeniu.")
    return kind


def local(node):
    return node.tag.rsplit("}", 1)[-1]


def xml_name(name):
    return (not name.startswith("/") and "\\" not in name and ":" not in name
            and all(part not in {"", ".", ".."} for part in name.split("/")))


def archived_members(archive):
    entries = archive.infolist()
    if len(entries) > 6000 or sum(entry.file_size for entry in entries) > MAX_EXPANDED:
        raise DocumentError("Archiwum Open XML przekracza bezpieczny limit rozpakowania.")
    names = set()
    for entry in entries:
        name = entry.filename.rstrip("/") if entry.is_dir() else entry.filename
        if not xml_name(name) or name in names or entry.flag_bits & 1:
            raise DocumentError("Archiwum zawiera nieprawidłową ścieżkę, duplikat lub szyfrowany składnik.")
        if name.casefold().endswith("vbaproject.bin"):
            raise DocumentError("Dokument zawiera makra.")
        names.add(name)
    return names


def read_xml(archive, name):
    entry = archive.getinfo(name)
    if entry.file_size > MAX_XML:
        raise DocumentError("Składnik XML jest zbyt duży.")
    with archive.open(entry) as stream:
        content = stream.read(MAX_XML + 1)
    if len(content) > MAX_XML:
        raise DocumentError("Składnik XML jest zbyt duży.")
    return XML.fromstring(content, forbid_dtd=True)


def internal_target(parent, target):
    if not target or "\\" in target or ":" in target:
        raise DocumentError("Nieprawidłowy odnośnik wewnętrzny dokumentu.")
    target = target.lstrip("/") if target.startswith("/") else posixpath.join(parent, target)
    result = posixpath.normpath(target)
    if not xml_name(result):
        raise DocumentError("Nieprawidłowy odnośnik wewnętrzny dokumentu.")
    return result


def archive_main(archive, kind):
    archived_members(archive)
    rels = read_xml(archive, "_rels/.rels")
    if local(rels) != "Relationships":
        raise DocumentError("Nieprawidłowe odnośniki pakietu Open XML.")
    office = [node for node in rels if node.get("Type", "").endswith("/officeDocument")]
    if len(office) != 1 or office[0].get("TargetMode") == "External":
        raise DocumentError("Brak głównego składnika Open XML.")
    main = internal_target("", office[0].get("Target", ""))
    content = read_xml(archive, "[Content_Types].xml")
    if local(content) != "Types" or not any(
        node.get("PartName") == "/" + main and node.get("ContentType") == CONTENT_TYPE[kind] for node in content
    ):
        raise DocumentError("Zawartość Open XML nie odpowiada rozszerzeniu pliku.")
    return main


def paragraph(node):
    pieces = []
    for part in node.iter():
        name = local(part)
        if name == "t":
            pieces.append(part.text or "")
        elif name == "tab":
            pieces.append("\t")
        elif name in {"br", "cr"}:
            pieces.append("\n")
    return "".join(pieces)


def parts(value, flags):
    if len(value.encode("utf-8")) > 4 * MAX_TEXT:
        raise DocumentError("Fragmenty wydobyte z dokumentu przekraczają limit tekstu.")
    result = []
    start = 0
    while len(value) - start > PART_LENGTH:
        cut = value.rfind("\n", start + PART_LENGTH // 2, start + PART_LENGTH)
        end = cut + 1 if cut >= 0 else start + PART_LENGTH
        result.append({"text": value[start:end], "flags": flags})
        start = end
    result.append({"text": value[start:], "flags": flags})
    return result


def slide_names(archive, main, root):
    path = PurePosixPath(main)
    relations = read_xml(archive, str(path.parent / "_rels" / (path.name + ".rels")))
    targets = {node.get("Id"): node.get("Target") for node in relations
               if node.get("Type", "").endswith("/slide") and node.get("TargetMode") != "External"}
    slides = next((node for node in root if local(node) == "sldIdLst"), ())
    names = []
    for slide in slides:
        ident = next((value for key, value in slide.attrib.items() if key.endswith("}id")), None)
        names.append(internal_target(str(path.parent), targets.get(ident)))
    return names


def office_unit(path, kind, index):
    with ZipFile(path) as archive:
        main = archive_main(archive, kind)
        root = read_xml(archive, main)
        validate_root(root, kind)
        if kind == "pptx":
            slides = slide_names(archive, main, root)
            if not 0 <= index < len(slides) <= MAX_UNITS:
                raise DocumentError("Prezentacja nie zawiera obsługiwanej liczby slajdów.")
            root = read_xml(archive, slides[index])
            validate_root(root, "slide")
            total = len(slides)
        else:
            if index != 0:
                raise DocumentError("Brak takiej części dokumentu.")
            total = 1
        value = "\n".join(paragraph(node) for node in root.iter() if local(node) == "p")
        flags = ["visual"] if any(local(node) in VISUAL for node in root.iter()) else []
        if not value.strip():
            flags.append("no_text")
        return total, parts(value, flags)


def validate_root(root, kind):
    schema, node = SCHEMAS[kind]
    namespaces = (f"http://schemas.openxmlformats.org/{schema}/2006/main", f"http://purl.oclc.org/ooxml/{schema}/main")
    if root.tag not in {f"{{{namespace}}}{node}" for namespace in namespaces}:
        raise DocumentError("Główny składnik dokumentu ma nieprawidłowy format.")


def pdf_unit(path, index, image=False, options=None):
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_raw
    from server.document_media import ocr, transform

    options = options or {}
    try:
        with closing(pdfium.PdfDocument(path)) as document:
            total = len(document)
            if not 0 <= index < total <= MAX_UNITS:
                raise DocumentError("PDF nie zawiera obsługiwanej liczby stron.")
            with closing(document[index]) as page:
                def raster():
                    width, height = page.get_size()
                    if not all(math.isfinite(side) and side > 0 for side in (width, height)):
                        raise DocumentError("Nieprawidłowy rozmiar strony PDF.")
                    scale = min(3, 2400 / max(width, height))
                    with closing(page.render(scale=scale)) as bitmap, closing(bitmap.to_pil()) as preview:
                        return preview.convert("RGB")

                if image:
                    transform(raster(), options).save(sys.stdout.buffer, format="PNG")
                    return
                with closing(page.get_textpage()) as content:
                    value = content.get_text_bounded(errors="replace").replace("\r\n", "\n")
                flags = []
                if not value.strip():
                    flags.append("no_text")
                if any(page.get_objects(filter=[pdfium_raw.FPDF_PAGEOBJ_IMAGE])):
                    flags.append("visual")
                if options.get("rescan") or {"no_text", "visual"}.issubset(flags):
                    try:
                        return total, ocr(raster(), options, flags)
                    except DocumentError:
                        if options.get("rescan"):
                            raise
                        flags.append("ocr_unavailable")
                return total, parts(value, flags)
    except pdfium.PdfiumError as error:
        raise DocumentError("PDF jest uszkodzony, zaszyfrowany lub nieobsługiwany.") from error


def read_unit(path, kind, index, options=None):
    if kind == "pdf":
        return pdf_unit(path, index, options=options)
    if kind == "image" and index == 0:
        from server.document_media import image_file, ocr

        return 1, ocr(image_file(path), options or {})
    if kind in CONTENT_TYPE:
        return office_unit(path, kind, index)
    if index != 0 or kind not in {"text", "markdown"}:
        raise DocumentError("Brak takiej części dokumentu.")
    return 1, parts(decode_text(path.getvalue() if isinstance(path, BytesIO) else path.read_bytes()), [])


def main():
    action, kind, filename, index, *arguments = sys.argv[1:]
    options = json.loads(arguments[0]) if arguments else {}
    try:
        if filename == "-":
            raw = sys.stdin.buffer.read(MAX_UPLOAD + 1)
            if not raw or len(raw) > MAX_UPLOAD:
                raise DocumentError("Nieprawidłowy rozmiar danych dokumentu.")
            path = BytesIO(raw)
        else:
            path = Path(filename)
        index = int(index)
        if action == "preview" and kind == "pdf":
            pdf_unit(path, index, image=True, options=options)
        elif action == "preview" and kind == "image" and index == 0:
            from server.document_media import image_file, transform

            transform(image_file(path), options).save(sys.stdout.buffer, format="PNG")
        elif action == "read":
            total, result = read_unit(path, kind, index, options)
            print(json.dumps({"total": total, "parts": result}, ensure_ascii=False))
        else:
            raise DocumentError("Nieobsługiwane polecenie odczytu.")
    except DocumentError as error:
        print(str(error), file=sys.stderr)
        return 2
    except (BadZipFile, KeyError, XML.ParseError, DefusedXmlException, RuntimeError, OSError, UnicodeError):
        print("Dokument jest uszkodzony lub zawiera nieobsługiwaną zawartość.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
