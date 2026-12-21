"""Check internal Markdown links in the repository guides."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\]\(\s*(?:<([^>]+)>|([^\s)]+))[^\n)]*\)")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")


def markdown_lines(path):
    fence = None
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None:
            yield number, line


def anchors(path):
    used = set()
    for _, line in markdown_lines(path):
        used.update(re.findall(r'<(?:a|span)\b[^>]*(?:id|name)="([^"]+)"', line))
        if match := HEADING.match(line):
            slug = re.sub(r"[^\w -]", "", match[1].lower()).replace(" ", "-")
            anchor, index = slug, 1
            while anchor in used:
                anchor = f"{slug}-{index}"
                index += 1
            used.add(anchor)
    return used


def main():
    guides = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
    invalid = []
    for guide in guides:
        for number, line in markdown_lines(guide):
            for match in LINK.finditer(line):
                link = match[1] or match[2]
                url = urlsplit(link)
                if url.scheme or url.netloc:
                    continue
                base = ROOT if url.path.startswith("/") else guide.parent
                target = (base / unquote(url.path).lstrip("/")).resolve() if url.path else guide
                if not target.is_relative_to(ROOT) or not target.exists() or (
                    url.fragment and target.suffix == ".md" and unquote(url.fragment) not in anchors(target)
                ):
                    invalid.append(f"{guide.relative_to(ROOT)}:{number}: {link}")
    if invalid:
        raise SystemExit("\n".join(invalid))
    print(f"Checked local links in {len(guides)} Markdown guides.")


if __name__ == "__main__":
    main()
