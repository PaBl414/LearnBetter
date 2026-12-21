"""Validate the atomic frontend build without starting the application."""
from hashlib import sha256
import json
from pathlib import Path

ENTRIES = ("src","public","scripts","package.json","package-lock.json","tsconfig.json","vite.config.ts",
           "app.html","index.html","login.html","pair.html","portal.css","portal.js","api-errors.mjs","api-errors.d.mts")

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def source_digest(web):
    files = []
    for name in ENTRIES:
        item = web / name
        files.extend(p for p in item.rglob("*") if p.is_file()) if item.is_dir() else files.extend([item] if item.is_file() else [])
    return sha256("".join(p.relative_to(web).as_posix()+"\0"+digest(p)+"\n"
                          for p in sorted(files,key=lambda p:p.relative_to(web).as_posix())).encode()).hexdigest()

def frontend_status(web):
    dist = web / "dist"
    if not (dist / "index.html").is_file():
        return "missing"
    try:
        manifest = json.loads((dist / "build-manifest.json").read_text(encoding="utf-8"))
        if manifest["version"] != 1 or "index.html" not in manifest["files"]:
            return "incomplete"
        for name,value in manifest["files"].items():
            path = (dist / name).resolve()
            if not path.is_relative_to(dist.resolve()) or not path.is_file() or digest(path)!=value:
                return "incomplete"
        return "stale" if (web / "src").is_dir() and source_digest(web)!=manifest["sources"] else "ok"
    except (OSError,ValueError,TypeError,KeyError):
        return "stale" if (web / "src").is_dir() else "incomplete"
