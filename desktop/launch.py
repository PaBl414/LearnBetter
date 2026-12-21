"""Prepare the source installation on request, then open the local server panel."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Thread


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from desktop.frontend_build import frontend_status
WINDOWS = os.name == "nt"
RUNTIME = ROOT / (".venv/Scripts/python.exe" if WINDOWS else ".venv-linux/bin/python")
FRONTEND = ROOT / "web/dist/index.html"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def diagnose(runtime=RUNTIME):
    checks = []
    def test(code, command, action):
        try:
            result = subprocess.run([str(runtime),"-X","utf8","-c",command],cwd=ROOT,
                                    capture_output=True,creationflags=HIDDEN,timeout=30)
            ok = result.returncode==0
        except (OSError,subprocess.SubprocessError):
            ok = False
        checks.append((code,ok,action))
        return ok
    if not runtime.is_file():
        checks.append(("environment",False,"Przygotuj środowisko projektu."))
    else:
        test("interpreter","from server.diagnostics import check_interpreter; check_interpreter()","Wybierz obsługiwany CPython x64.")
        test("tk","import tkinter; r=tkinter.Tk(); r.withdraw(); r.destroy()","Napraw Tcl/Tk lub dostęp do ekranu.")
        test("dependencies","import desktop.panel","Uruchom przygotowanie zależności.")
        if test("sqlcipher-driver","from server.diagnostics import cipher_driver; cipher_driver()","Zainstaluj sterownik SQLCipher z wymagań projektu."):
            test("sqlcipher-probe","from server.diagnostics import probe_cipher; probe_cipher()","Napraw SQLCipher; test bazy tymczasowej nie przeszedł.")
    frontend=frontend_status(ROOT/"web")
    checks.append(("frontend-"+frontend,frontend=="ok","Przebuduj interfejs (Node.js i npm)."))
    return checks

def available():
    return all(ok for _,ok,_ in diagnose())


def prepare(log, use_wheelhouse):
    if WINDOWS:
        shell = shutil.which("powershell.exe") or shutil.which("pwsh")
        if not shell:
            raise RuntimeError("Brak PowerShell.")
        command = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "packaging/setup.ps1"),
                   "-Python", sys.executable.replace("pythonw.exe", "python.exe")]
        if not use_wheelhouse:
            command.append("-FromPyPI")
    else:
        command = ["bash", str(ROOT / "packaging/setup.sh")]
    with log.open("wb") as stream:
        subprocess.run(command, cwd=ROOT, check=True, stdout=stream, stderr=subprocess.STDOUT,
                       env={**os.environ, "PYTHON": sys.executable}, creationflags=HIDDEN)
        if WINDOWS and frontend_status(ROOT/"web") != "ok":
            npm = shutil.which("npm.cmd")
            if not npm:
                raise RuntimeError("Zainstaluj Node.js 22.12 lub nowszy wraz z npm.")
            for arguments in (["ci"], ["run", "build"]):
                subprocess.run([npm, "--prefix", "web", *arguments], cwd=ROOT, check=True,
                               stdout=stream, stderr=subprocess.STDOUT, creationflags=HIDDEN)


def create_shortcut():
    if WINDOWS:
        shell = shutil.which("powershell.exe") or shutil.which("pwsh")
        if not shell:
            raise RuntimeError("Brak PowerShell do utworzenia skrótu.")
        script = """
$ws = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$link = $ws.CreateShortcut((Join-Path $desktop 'Uruchom LernBetter.lnk'))
$link.TargetPath = $env:LERNBETTER_SHORTCUT_PYTHON
$link.Arguments = '"' + $env:LERNBETTER_SHORTCUT_ENTRY + '"'
$link.WorkingDirectory = $env:LERNBETTER_SHORTCUT_ROOT
$link.Save()
"""
        python = Path(sys.executable).with_name("pythonw.exe")
        subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", script], check=True,
                       env={**os.environ, "LERNBETTER_SHORTCUT_PYTHON": str(python if python.is_file() else sys.executable),
                            "LERNBETTER_SHORTCUT_ENTRY": str(ROOT / "desktop/launch.py"),
                            "LERNBETTER_SHORTCUT_ROOT": str(ROOT)}, creationflags=HIDDEN)
    else:
        def quote(value):
            escaped = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
            return '"' + escaped.replace("%", "%%").replace("\\", "\\\\") + '"'

        data = Path(os.environ.get("XDG_DATA_HOME", ""))
        if not data.is_absolute():
            data = Path.home() / ".local/share"
        directory = data / "applications"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "lernbetter.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Uruchom LernBetter\nTerminal=false\n"
            f"Exec={quote(sys.executable)} {quote(ROOT / 'desktop/launch.py')}\n", encoding="utf-8")


def start_panel(data_dir):
    pythonw = RUNTIME.with_name("pythonw.exe")
    command = [str(pythonw if WINDOWS and pythonw.is_file() else RUNTIME), "-X", "utf8", "-m", "desktop.panel"]
    if data_dir:
        command += ["--data-dir", str(data_dir.resolve())]
    subprocess.Popen(command, cwd=ROOT, creationflags=HIDDEN)


def show_tk_failure(error):
    detail = f"Interpreter nie może uruchomić Tcl/Tk:\n{sys.executable}\n\n{error}"
    if WINDOWS:
        from ctypes import windll
        windll.user32.MessageBoxW(None, detail, "LernBetter · Tcl/Tk", 0x10)
    else:
        print(detail, file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diagnose", action="store_true")
    parser.add_argument("--shortcut", action="store_true")
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    if args.diagnose:
        checks=diagnose(RUNTIME if not args.portable else Path(sys.executable))
        for code,ok,action in checks:
            print(f"{code}: {'OK' if ok else action}")
        return 0 if all(ok for _,ok,_ in checks) else 1
    if args.portable:
        sys.path.insert(0, str(ROOT))
        from desktop.panel import main as panel
        sys.argv = [sys.argv[0], "--data-dir", str(args.data_dir or ROOT / "Dane")]
        return panel()
    if args.shortcut:
        create_shortcut()
        return
    checks=diagnose()
    if all(ok for _,ok,_ in checks):
        start_panel(args.data_dir)
        return
    try:
        import tkinter as tk
        from tkinter import messagebox,ttk
        root = tk.Tk()
    except Exception as error:
        show_tk_failure(error)
        return
    root.title("Uruchom LernBetter")
    log = ROOT / (".venv" if WINDOWS else ".venv-linux") / "setup.log"
    notice = tk.StringVar(value="\n".join(f"{code}: {action}" for code,ok,action in checks if not ok))
    ttk.Label(root, textvariable=notice, wraplength=480, padding=16).pack()
    cached = tk.BooleanVar(value=WINDOWS and any((ROOT / "packaging/wheelhouse").glob("*.whl")))
    if WINDOWS and cached.get():
        ttk.Checkbutton(root, text="Użyj lokalnych pakietów Pythona", variable=cached).pack(pady=(0, 12))

    def install():
        notice.set("Przygotowywanie LernBetter…")
        button.state(["disabled"])
        outcome = []
        offline_packages = cached.get()

        def work():
            try:
                log.parent.mkdir(exist_ok=True)
                if all(ok for code,ok,_ in checks if not code.startswith("frontend-")):
                    npm=shutil.which("npm.cmd" if WINDOWS else "npm")
                    if not npm:
                        raise RuntimeError("Brak npm. Zainstaluj Node.js.")
                    with log.open("wb") as stream:
                        for arguments in (["ci"],["run","build"]):
                            subprocess.run([npm,"--prefix","web",*arguments],cwd=ROOT,check=True,stdout=stream,stderr=subprocess.STDOUT,creationflags=HIDDEN)
                else:
                    prepare(log, offline_packages)
                if not available():
                    raise RuntimeError("Środowisko nadal jest niekompletne.")
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                outcome.append(str(error))

        worker = Thread(target=work)
        worker.start()

        def finish():
            if worker.is_alive():
                root.after(100, finish)
            elif outcome:
                notice.set("Przygotowanie przerwane. Możesz ponowić brakujący krok.")
                button.state(["!disabled"])
                messagebox.showerror("LernBetter", f"{outcome[0]}\n\nDziennik: {log}", parent=root)
            else:
                start_panel(args.data_dir)
                root.destroy()

        root.after(100, finish)

    button = ttk.Button(root, text="Przebuduj interfejs" if all(ok for code,ok,_ in checks if not code.startswith("frontend-")) else "Przygotuj i uruchom", command=install)
    button.pack(pady=(0, 12))
    ttk.Button(root, text="Dodaj skrót", command=create_shortcut).pack(pady=(0, 12))
    root.mainloop()


if __name__ == "__main__":
    sys.exit(main())
