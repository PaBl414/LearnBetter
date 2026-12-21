"""Windows installer, local updates and portable release entry points."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from server.releases import Releases


ROOT = Path(__file__).resolve().parents[1]


def install(source, destination):
    releases = Releases(destination)
    if releases.current():
        raise ValueError("Ten katalog zawiera już LernBetter. Uruchom Aktualizuj.cmd.")
    if releases.root.is_relative_to(source):
        raise ValueError("Wybierz folder instalacji poza pakietem przenośnym.")
    releases.root.mkdir(parents=True, exist_ok=True)
    def prepare(app):
        destination = releases.root / "installer"
        with TemporaryDirectory(prefix=".installer-", dir=releases.root) as temp:
            launcher = Path(temp) / "installer"
            for name in ("runtime", "desktop", "server"):
                shutil.copytree(app / name, launcher / name)
            (launcher / "packaging").mkdir()
            shutil.copy2(app / "packaging/trusted-update.pub", launcher / "packaging")
            for name in ("LernBetter.cmd", "Aktualizuj.cmd", "Odinstaluj.cmd"):
                shutil.copy2(app / "packaging/installed" / name, releases.root)
            if not destination.exists():
                launcher.rename(destination)
            elif destination.resolve() != destination or not (destination / "desktop/release_cli.py").is_file():
                raise ValueError("Wybierz katalog bez innego instalatora.")

    releases.install(source, prepare=prepare)
    print(f"Zainstalowano LernBetter w {releases.root}. Uruchom LernBetter.cmd.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "start", "update", "rollback", "uninstall"))
    parser.add_argument("root", nargs="?", type=Path)
    parser.add_argument("package", nargs="?", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "install":
            default = Path(os.environ["LOCALAPPDATA"]) / "LernBetterApp"
            target = args.root or Path(input(f"Folder instalacji [{default}]: ").strip().strip('"') or default)
            install(ROOT, target)
            return
        releases = Releases(args.root)
        if args.action == "update" and ROOT == releases.root / "installer":
            app, _ = releases.paths(releases.current())
            command = [str(app / "runtime/python.exe"), "-E", "-s", "-B", "-X", "utf8",
                       "-m", "desktop.release_cli", "update", str(releases.root)]
            if args.package:
                command.append(str(args.package.resolve()))
            return subprocess.run(command, cwd=app, check=False).returncode
        if args.action == "start":
            releases.launch()
        elif args.action == "update":
            package = args.package or Path(input("Ścieżka do podpisanego pakietu ZIP: ").strip().strip('"'))
            if not package.is_file() or package.suffix.lower() != ".zip":
                raise ValueError("Wybierz lokalny plik ZIP.")
            releases.install(package)
            print("Aktualizacja gotowa. Uruchom LernBetter.cmd.")
        elif args.action == "rollback":
            releases.rollback()
            print("Przywrócono poprzednie wydanie razem z odpowiadającą mu generacją danych.")
        elif args.action == "uninstall":
            if input("Usunąć aplikację i zachować dane? [t/N] ").strip().lower() not in ("t", "tak"):
                return 2
            releases.uninstall()
            print(f"Dane są w {releases.root / 'data'}.")
    except (OSError, ValueError, RuntimeError, BadZipFile, KeyError, subprocess.SubprocessError) as error:
        print(f"Operacja nie powiodła się. {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
