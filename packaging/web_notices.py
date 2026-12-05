"""Export notices from installed production web dependencies."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "web"


def build():
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    sections = ["LernBetter web dependencies", "Versions and notices from the locked npm packages."]
    for path, entry in sorted(lock["packages"].items()):
        if not path or entry.get("dev"):
            continue
        folder = ROOT / path
        if not (folder / "package.json").is_file() and entry.get("optional"):
            continue
        metadata = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        notices = sorted(file for file in folder.iterdir() if file.is_file() and
                         file.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE")))
        sections.append(f"{metadata['name']} {metadata['version']} ({metadata.get('license', 'see package metadata')})")
        for notice in notices:
            sections.append(notice.name + "\n" + notice.read_text(encoding="utf-8", errors="replace").strip())
    (ROOT / "THIRD_PARTY_NOTICES.txt").write_text("\n\n".join(sections) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build()
