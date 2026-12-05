"""Native desktop controls. Owner operations are available in this process only."""

import argparse
import base64
from io import BytesIO
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sqlite3
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import webbrowser

from dataclasses import replace
from datetime import datetime
import segno

from server.accounts import Accounts, usage
from server.account_backup import export_accounts, restore_accounts
from server.account_keys import default_data_dir
from server.database import database
from server.network import LOCAL, private_interfaces
from server.releases import Releases
from server.service import Service
from desktop.registration_panel import show_registration_panel




class Panel:
    def __init__(self, root, store):
        self.root = root
        self.store = store
        self.maintenance = None
        self.service = None
        self.targets = []
        self.selection = tk.StringVar()
        self.address = tk.StringVar(value="Serwer zatrzymany")
        self.port = tk.StringVar(value=str(store.get_port()))
        self.usage_cache = {}
        self.usage_busy = False
        self.notice = tk.StringVar()
        self.qr = None
        self.registration_window = None
        root.title("LernBetter · Panel serwera")
        frame = ttk.Frame(root, padding=16)
        frame.grid(sticky="nsew")
        frame.columnconfigure(0, weight=1)
        root.columnconfigure(0, weight=1)
        ttk.Label(frame, text="Adres serwera", font=("Segoe UI", 13, "bold")).grid(sticky="w")
        toolbar = ttk.Frame(frame)
        toolbar.grid(row=1, column=0, sticky="ew", pady=(5, 6))
        toolbar.columnconfigure(0, weight=1)
        self.interfaces = ttk.Combobox(toolbar, textvariable=self.selection, state="readonly", width=39)
        self.interfaces.grid(row=0, column=0, sticky="ew")
        ttk.Button(toolbar, text="Odśwież", command=self.refresh_interfaces).grid(row=0, column=1, padx=4)
        ttk.Button(toolbar, text="Zastosuj adres", command=self.use_selection).grid(row=0, column=2)
        ttk.Label(frame, textvariable=self.address).grid(row=2, sticky="w")
        self.qr_label = ttk.Label(frame)
        self.qr_label.grid(row=2, column=1, rowspan=4, sticky="n", padx=(12, 0))
        links = ttk.Frame(frame)
        links.grid(row=3, sticky="w", pady=6)
        ttk.Button(links, text="Otwórz LernBetter", command=self.open_browser).pack(side="left")
        ttk.Button(links, text="Zatrzymaj", command=self.stop_button).pack(side="left")
        ttk.Label(frame, text="Port").grid(row=4, sticky="w")
        ttk.Entry(frame, textvariable=self.port, width=8).grid(row=4, sticky="w", padx=(40, 0))
        ttk.Label(frame, textvariable=self.notice, wraplength=480).grid(row=5, sticky="w", pady=6)

        ttk.Label(frame, text="Konta i zalogowane urządzenia").grid(row=6, sticky="w")
        self.devices = ttk.Treeview(frame, columns=("usage", "ip", "mac", "seen"),
                                    show="tree headings", height=12, selectmode="browse")
        for key, title, width in (
                ("#0", "ID konta lub sesji", 245), ("usage", "Zużycie / limit", 150),
                ("ip", "Lokalne IP", 115), ("mac", "MAC", 145), ("seen", "Aktywność", 120)):
            self.devices.heading(key, text=title)
            self.devices.column(key, width=width)
        self.devices.grid(row=7, columnspan=2, sticky="nsew")
        actions = ttk.Frame(frame)
        actions.grid(row=8, sticky="w", pady=6)
        for label, action in (
                ("Odłącz urządzenie", self.revoke), ("Zmień limit", self.change_quota),
                ("Usuń konto", self.delete_account), ("Zaszyfrowana kopia kont", self.backup_accounts),
                ("Odtwórz kopię", self.restore_accounts), ("Ochrona rejestracji", self.open_registration)):
            ttk.Button(actions, text=label, command=action).pack(side="left", padx=(0, 5))
        self.refresh_interfaces()
        self.start(LOCAL)
        self.refresh_devices()
        root.protocol("WM_DELETE_WINDOW", self.exit)

    def open_registration(self):
        if self.registration_window is not None and self.registration_window.winfo_exists():
            self.registration_window.lift()
        else:
            self.registration_window = show_registration_panel(self.root, self.store.registration)

    def refresh_interfaces(self):
        active = self.selection.get()
        self.targets = [LOCAL, *private_interfaces()]
        labels = [f"{item.name} · {item.address}" for item in self.targets]
        self.interfaces.configure(values=labels)
        self.interfaces.current(labels.index(active) if active in labels else 0)

    def use_selection(self):
        if self.maintenance is not None:
            return
        index = self.interfaces.current()
        if index < 0:
            return
        listener = self.targets[index]
        if listener != LOCAL and listener not in list(private_interfaces()):
            self.notice.set("Wybrany interfejs zmienił adres lub jest odłączony. Odśwież listę.")
            return
        self.start(listener)

    def start(self, listener):
        try:
            listener = replace(listener, port=int(self.port.get()))
        except ValueError:
            self.notice.set("Wpisz port od 1 do 65535.")
            return
        previous = self.service.listener if self.service else None
        if previous == listener:
            return
        try:
            self.stop()
        except RuntimeError as error:
            self.notice.set(str(error))
            return
        try:
            self.service = Service(self.store, listener)
        except (OSError, ValueError, RuntimeError) as error:
            if previous is not None:
                try:
                    self.service = Service(self.store, previous)
                except (OSError, ValueError, RuntimeError):
                    pass
            self.show_address()
            if previous:
                self.port.set(str(previous.port))
            self.notice.set(f"Nie można użyć {listener.authority}. Sprawdź, czy port jest wolny. {error}")
            return
        self.store.set_port(listener.port)
        self.show_address()
        self.notice.set("HTTP bez szyfrowania połączenia. Używaj w zaufanej sieci lokalnej.")

    def show_address(self):
        if self.service is None:
            self.address.set("Serwer zatrzymany")
            self.qr = None
            self.qr_label.configure(image="")
            return
        self.address.set(self.service.listener.url)
        if self.service.listener.address.is_loopback:
            self.qr = None
            self.qr_label.configure(image="")
            return
        image = BytesIO()
        segno.make_qr(self.service.listener.url).save(image, kind="png", scale=4)
        self.qr = tk.PhotoImage(data=base64.b64encode(image.getvalue()).decode("ascii"))
        self.qr_label.configure(image=self.qr)

    def stop_button(self):
        try:
            self.stop()
        except RuntimeError as error:
            self.notice.set(str(error))

    def stop(self):
        if self.service is not None:
            self.service.close()
            self.service = None
        self.show_address()
        self.notice.set("")

    def open_browser(self, path=""):
        if self.service is not None:
            webbrowser.open(self.service.listener.url + path)

    def refresh_devices(self):
        accounts, sessions = self.store.overview()
        if not self.usage_busy and self.maintenance is None:
            self.usage_busy = True
            def scan():
                sizes = {}
                try:
                    for account in accounts:
                        ident = account["id"]
                        path = self.store.root / "accounts" / ident / "library.sqlite3"
                        if not path.exists():
                            sizes[ident] = 0
                            continue
                        library = self.store.library(ident)
                        with database(library.path, snapshot=True) as db:
                            sizes[ident] = usage(db)
                    self.usage_cache = sizes
                except (KeyError, OSError):
                    pass
                finally:
                    self.usage_busy = False
            Thread(target=scan, daemon=True).start()
        existing = set(self.devices.get_children())
        for row in accounts:
            ident = row["id"]
            amount = self.usage_cache.get(ident)
            used = "…" if amount is None else f"{amount / 1e6:.2f}"
            values = (f"{used} / {row['quota'] / 1e6:g} MB", "", "", "")
            if ident in existing:
                self.devices.item(ident, values=values)
                existing.remove(ident)
            else:
                self.devices.insert("", "end", iid=ident, text=ident, values=values)
        children = {item for row in accounts for item in self.devices.get_children(row["id"])}
        for row in sessions:
            ident = row["id"]
            parent = row["account"]
            if not self.devices.exists(parent) or parent in existing:
                continue
            values = ("", row["ip"], row["mac"] or "—", datetime.fromtimestamp(row["seen"]).strftime("%d.%m %H:%M"))
            if ident in children:
                self.devices.item(ident, values=values)
                children.remove(ident)
            else:
                self.devices.insert(parent, "end", iid=ident, text=ident, values=values)
        for item in children | existing:
            if self.devices.exists(item):
                self.devices.delete(item)
        self.root.after(2500, self.refresh_devices)

    def selected_account(self):
        selection = self.devices.selection()
        return (self.devices.parent(selection[0]) or selection[0]) if selection else None

    def revoke(self):
        selected = self.devices.selection()
        if selected and self.devices.parent(selected[0]):
            self.store.revoke(selected[0])

    def change_quota(self):
        account = self.selected_account()
        if account:
            current = next((row["quota"] for row in self.store.overview()[0] if row["id"] == account), None)
            if current is None:
                return
            limit = simpledialog.askinteger("Limit konta", "Maksymalna ilość danych w MB", minvalue=0,
                                             maxvalue=100000, initialvalue=current // 1_000_000, parent=self.root)
            if limit is not None:
                self.store.set_quota(account, limit * 1_000_000)

    def delete_account(self):
        account = self.selected_account()
        if account and messagebox.askyesno("Usuń konto", f"Trwale usunąć konto {account} i jego dane?"):
            self.pause_accounts(lambda: self.store.delete(account), "Usuwanie konta.", "Konto usunięte.")

    def backup_accounts(self):
        if self.maintenance is not None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".lbaccounts",
                                            filetypes=[("Zaszyfrowane konta", "*.lbaccounts")])
        if not path:
            return
        password = simpledialog.askstring("Kopia kont", "Hasło do kopii (minimum 12 znaków)",
                                          show="*", parent=self.root)
        if not password or len(password) < 12:
            return
        self.pause_accounts(lambda: export_accounts(self.store, path, password),
                            "Zapisywanie zaszyfrowanej kopii.", "Kopia kont zapisana.")

    def restore_accounts(self):
        if self.maintenance is not None:
            return
        path = filedialog.askopenfilename(filetypes=[("Zaszyfrowane konta", "*.lbaccounts")])
        if not path:
            return
        parent = filedialog.askdirectory(title="Wybierz miejsce na nowy folder danych")
        if not parent:
            return
        password = simpledialog.askstring("Odtwórz kopię", "Hasło do kopii", show="*", parent=self.root)
        if not password:
            return
        output = []

        def finish(ok):
            if ok:
                messagebox.showinfo("Kopia odtworzona", f"Dane są w nowym folderze:\n{output[0]}\n\n"
                                    "Aby je otworzyć, uruchom panel z opcją --data-dir wskazującą ten folder.")

        self.run_maintenance(lambda: output.append(restore_accounts(path, parent, password)),
                             "Sprawdzanie i odtwarzanie kopii.", "Kopia odtworzona w nowym folderze.", finish)

    def pause_accounts(self, work, progress, success):
        if self.maintenance is not None or self.usage_busy:
            self.notice.set("Panel odczytuje dane. Spróbuj ponownie za chwilę.")
            return
        listener = self.service.listener if self.service else None
        try:
            self.stop()
        except RuntimeError as error:
            self.notice.set(str(error))
            return
        self.run_maintenance(work, progress, success, lambda ok: self.start(listener) if listener else None)

    def run_maintenance(self, work, progress, success, finished=None):
        result = []

        def execute():
            try:
                work()
            except Exception as error:
                logger.exception("Operacja obsługi biblioteki zakończyła się błędem")
                result.append(str(error))

        def finish():
            if self.maintenance.is_alive():
                self.root.after(150, finish)
                return
            self.maintenance = None
            if finished:
                finished(not result)
            if result:
                self.notice.set("Operacja nie powiodła się.")
                messagebox.showerror("Kopie LernBetter", result[0])
            else:
                self.notice.set(success)

        self.notice.set(progress)
        self.maintenance = Thread(target=execute, name="LernBetter backup")
        self.maintenance.start()
        self.root.after(150, finish)

    def exit(self):
        if self.maintenance is not None:
            self.notice.set("Poczekaj na zakończenie kopii lub odtwarzania.")
            return
        try:
            self.stop()
        except RuntimeError as error:
            self.notice.set(str(error))
            return
        self.root.destroy()


def lock_panel(file):
    if os.name == "nt":
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=default_data_dir())
    parser.add_argument("--install-dir", type=Path)
    options = parser.parse_args()
    if options.install_dir and os.name != "nt":
        parser.error("--install-dir jest dostępne tylko dla paczki Windows.")
    options.data_dir = options.data_dir.resolve()
    options.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    root = tk.Tk()
    with (options.data_dir / "panel.lock").open("a+b") as lock:
        try:
            lock_panel(lock)
        except OSError:
            messagebox.showerror("LernBetter", "Panel dla tego katalogu jest już uruchomiony.")
            root.destroy()
            return
        try:
            handler = RotatingFileHandler(options.data_dir / "errors.log", maxBytes=1024**2,
                                          backupCount=2, encoding="utf-8")
            handler.setLevel(logging.ERROR)
            handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
            logging.getLogger().addHandler(handler)
            if options.install_dir:
                releases = Releases(options.install_dir)
                application, _ = releases.paths(releases.current())
                if application != Path(__file__).resolve().parents[1]:
                    raise RuntimeError("Wydanie zostało przełączone. Uruchom LernBetter ponownie.")
            Panel(root, Accounts(options.data_dir))
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as error:
            messagebox.showerror("Nie można uruchomić LernBetter", str(error))
            root.destroy()
            return
        root.mainloop()


if __name__ == "__main__":
    main()
