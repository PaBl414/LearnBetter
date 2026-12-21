"""Native desktop controls. Owner operations are available in this process only."""

import argparse
import base64
from io import BytesIO
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import sqlite3
from threading import Thread
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
import webbrowser

from dataclasses import replace
from datetime import datetime
import segno

from server.accounts import Accounts, usage
from server.account_keys import default_data_dir
from server.database import database
from server.diagnostics import probe_cipher
from server.maintenance import PANEL_ZONE
from server.network import LOCAL, private_interfaces
from server.releases import Releases
from server.service import switch_listener
from desktop.backup_controls import BackupControls
from desktop.legacy_import_dialog import show_legacy_import
from desktop.registration_panel import show_registration_panel

logger = logging.getLogger(__name__)




class Panel:
    def __init__(self, root, store, security_root=None):
        self.root = root
        self.store = store
        self.maintenance = None
        self.service = None
        self.retiring = []
        self.backups = BackupControls(self, security_root)
        self.targets = []
        self.selection = tk.StringVar()
        self.address = tk.StringVar(value="Serwer zatrzymany")
        self.port = tk.StringVar(value=str(store.get_port()))
        self.usage_cache = {}
        self.usage_busy = False
        self.device_data = ([], [])
        self.scan_result = SimpleQueue()
        self.account_filter = tk.StringVar()
        self.over_limit = tk.BooleanVar()
        self.notice = tk.StringVar()
        self.qr = None
        self.registration_window = None
        root.title("LernBetter · Panel serwera")
        frame = ttk.Frame(root, padding=12)
        frame.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tabs = ttk.Notebook(frame)
        tabs.grid(sticky="nsew")
        for title, build in (("Połączenie", self.build_connection_tab),
                             ("Konta i urządzenia", self.build_accounts_tab),
                             ("Kopie", self.build_backups_tab)):
            tab = ttk.Frame(tabs, padding=12)
            tabs.add(tab, text=title)
            build(tab)
        tabs.select(0)
        tabs.enable_traversal()
        ttk.Label(frame, textvariable=self.notice, wraplength=680).grid(row=1, sticky="w", pady=(8, 0))

        self.refresh_interfaces()
        saved = self.store.listener_address()
        chosen = next((target for target in self.targets if str(target.address) == saved), None)
        if chosen:
            self.interfaces.current(self.targets.index(chosen))
        self.start(chosen or LOCAL, persist=not saved or chosen is not None, fallback=True)
        self.refresh_devices()
        self.root.after(500, self.backups.tick_backups)
        root.protocol("WM_DELETE_WINDOW", self.exit)

    def build_connection_tab(self, frame):
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text="Adres serwera", font=("Segoe UI", 13, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(frame, textvariable=self.address, font=("Segoe UI", 12)).grid(row=1, column=0, sticky="w")
        ttk.Label(frame, text="HTTP · sieć zaufana").grid(row=2, column=0, sticky="w")
        self.qr_label = ttk.Label(frame)
        self.qr_label.grid(row=0, column=1, rowspan=5, sticky="ne", padx=(16, 0))

        toolbar = ttk.Frame(frame)
        toolbar.grid(row=3, column=0, sticky="ew", pady=(12, 4))
        toolbar.columnconfigure(1, weight=1)
        ttk.Label(toolbar, text="Interfejs").grid(row=0, column=0, sticky="w")
        self.interfaces = ttk.Combobox(toolbar, textvariable=self.selection, state="readonly", width=39)
        self.interfaces.grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(toolbar, text="Odśwież", command=self.refresh_interfaces).grid(row=0, column=2)
        ttk.Label(toolbar, text="Nowy port").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Entry(toolbar, textvariable=self.port, width=8).grid(row=1, column=1, sticky="w", padx=6)
        ttk.Button(toolbar, text="Zastosuj adres", command=self.use_selection).grid(row=1, column=2)

        links = ttk.Frame(frame)
        links.grid(row=4, column=0, sticky="w", pady=6)
        for label, action in (("Otwórz LernBetter", self.open_browser), ("Kopiuj adres", self.copy_address),
                              ("Pomoc SSL", self.ssl_help), ("Sprawdź z telefonu", self.check_phone), ("Zatrzymaj", self.stop_button)):
            ttk.Button(links, text=label, command=action).pack(side="left", padx=(0, 5))

    def build_accounts_tab(self, frame):
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        filters = ttk.Frame(frame)
        filters.grid(row=0, columnspan=2, sticky="ew")
        ttk.Label(filters, text="ID lub IP").pack(side="left")
        ttk.Entry(filters, textvariable=self.account_filter, width=28).pack(side="left", padx=5)
        ttk.Checkbutton(filters, text="Tylko ponad limitem", variable=self.over_limit,
                        command=self.render_devices).pack(side="left")
        self.account_filter.trace_add("write", lambda *_: self.render_devices())
        self.devices = ttk.Treeview(frame, columns=("usage", "ip", "mac", "seen"),
                                    show="tree headings", height=12, selectmode="browse")
        for key, title, width in (
                ("#0", "Konto lub urządzenie", 245), ("usage", "Zużycie / limit", 150),
                ("ip", "Lokalne IP", 115), ("mac", "MAC", 145), ("seen", "Status i aktywność", 205)):
            self.devices.heading(key, text=title)
            self.devices.column(key, width=width)
        self.devices.grid(row=1, column=0, sticky="nsew")

        vertical = ttk.Scrollbar(frame, orient="vertical", command=self.devices.yview)
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.devices.xview)
        horizontal.grid(row=2, column=0, sticky="ew")
        self.devices.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        for index, actions in enumerate((
            (("Odłącz urządzenie", self.revoke), ("Zmień limit", self.change_quota), ("Usuń konto", self.delete_account)),
            (("Ochrona rejestracji", self.open_registration), ("Import ze starszej biblioteki", self.import_legacy)),
        ), 3):
            group = ttk.Frame(frame)
            group.grid(row=index, column=0, sticky="w", pady=(5, 0))
            for label, action in actions:
                ttk.Button(group, text=label, command=action).pack(side="left", padx=(0, 5))

    def build_backups_tab(self, frame):
        actions = (("Zaszyfrowana kopia kont", self.backups.backup_accounts), ("Sprawdź kopię", self.backups.check_backup),
                   ("Odtwórz kopię", self.backups.restore_accounts), ("Harmonogram kopii", self.backups.configure_backup), ("Ponów teraz",self.backups.retry_now),
                   ("Sprawdź możliwość uruchomienia",self.backups.check_startup))
        for index, (label, action) in enumerate(actions):
            ttk.Button(frame, text=label, command=action).grid(row=index // 2, column=index % 2, sticky="ew", padx=4, pady=4)
        ttk.Label(frame, textvariable=self.backups.status, wraplength=680).grid(row=3, columnspan=2, sticky="w", pady=8)

    def open_registration(self):
        if self.maintenance is not None:
            return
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
        self.start(listener, confirm=True)

    def start(self, listener, *, persist=True, confirm=False, fallback=False, use_entry=True, show_ready=True):
        if self.maintenance is not None:
            return
        try:
            if use_entry:
                listener = replace(listener, port=int(self.port.get()))
        except ValueError:
            self.notice.set("Wpisz port od 1 do 65535.")
            return
        previous = self.service.listener if self.service else None
        if previous == listener:
            if self.service.thread.is_alive():
                return
            self.stop()
        if previous is not None and confirm and not messagebox.askyesno(
                "Zmiana adresu", f"Klienci korzystający z {previous.url} stracą połączenie.\n"
                f"Po przełączeniu otwórz {listener.url}. Kontynuować?", parent=self.root):
            return
        outcome = []

        def prepare():
            try:
                outcome.append(switch_listener(self.store, listener, persist=persist))
            except (OSError, ValueError, RuntimeError):
                if not fallback or listener.address == LOCAL.address:
                    raise
                outcome.append(switch_listener(self.store, replace(LOCAL, port=listener.port), persist=False))

        def finish(ok):
            if ok:
                if self.service:
                    self.service.announce_address(outcome[0].listener.url)
                    self.retiring.append(self.service)
                    self.root.after(5000, self.service.retire)
                self.service = outcome[0]
                self.port.set(str(self.service.listener.port))
                self.show_address()
            elif previous:
                self.port.set(str(previous.port))

        ready = "Serwer gotowy. Adres i kod QR są aktualne." if show_ready else None
        self.run_maintenance(prepare, "Sprawdzanie nowego adresu…", ready, finish)

    def active_url(self):
        return self.service.listener.url if self.service is not None else None

    def show_address(self):
        if self.service is None:
            self.address.set("Serwer zatrzymany")
            self.qr = None
            self.qr_label.configure(image="")
            return
        url = self.active_url()
        self.address.set(url)
        image = BytesIO()
        segno.make_qr(url).save(image, kind="png", scale=4)
        self.qr = tk.PhotoImage(data=base64.b64encode(image.getvalue()).decode("ascii"))
        self.qr_label.configure(image=self.qr)

    def check_phone(self):
        service=self.service
        if service is None or service.listener.address.is_loopback:
            messagebox.showinfo("Sprawdź z telefonu","Najpierw wybierz adres LAN zamiast 127.0.0.1.",parent=self.root)
            return
        check=service.app.state.connection_check
        token=check.begin()
        url=service.listener.url+"/connection-check#"+token
        window=tk.Toplevel(self.root)
        window.title("Sprawdź połączenie z telefonu")
        ttk.Label(window,text=service.listener.url,wraplength=360).pack(padx=16,pady=8)
        image=BytesIO()
        segno.make_qr(url).save(image,kind="png",scale=5)
        photo=tk.PhotoImage(data=base64.b64encode(image.getvalue()).decode("ascii"))
        label=ttk.Label(window,image=photo);label.image=photo;label.pack(padx=16,pady=8)
        status=tk.StringVar(value="Zeskanuj QR i potwierdź na telefonie. Próba trwa do 120 sekund.")
        ttk.Label(window,textvariable=status,wraplength=360).pack(padx=16,pady=8)
        def close():
            check.cancel(token)
            window.destroy()
        def poll():
            if not window.winfo_exists():
                return
            state=check.status(token) if self.service is service else "expired"
            if state=="waiting":
                window.after(1000,poll)
            else:
                status.set("Telefon potwierdził dostęp do serwera." if state=="confirmed" else
                           "Brak potwierdzenia lub zmiana adresu. Sprawdź Wi-Fi, adres i zaporę; nie ustalono przyczyny.")
                check.cancel(token)
        window.protocol("WM_DELETE_WINDOW",close)
        ttk.Button(window,text="Zamknij",command=close).pack(pady=8)
        poll()

    def stop_button(self):
        if self.maintenance is not None:
            return
        try:
            self.stop()
        except RuntimeError as error:
            self.notice.set(str(error))

    def stop(self):
        for service in self.retiring[:]:
            service.close()
            self.retiring.remove(service)
        if self.service is not None:
            self.service.close()
            self.service = None
        self.show_address()
        self.notice.set("")

    def open_browser(self, path=""):
        if url := self.active_url():
            webbrowser.open(url + path)

    def copy_address(self):
        if url := self.active_url():
            self.root.clipboard_clear()
            self.root.clipboard_append(url)
            self.notice.set("Skopiowano pełny adres.")

    def ssl_help(self):
        example = self.active_url() or "http://127.0.0.1:8443"
        messagebox.showinfo("Pomoc z połączeniem HTTP",
            f"Adres panelu: {example}\n\nJeśli widzisz „SSL otrzymał rekord…” albo błąd bezpiecznego połączenia, "
            "skopiuj adres i sprawdź po załadowaniu, czy przeglądarka używa http:// i portu z panelu. "
            "Jeśli zamienia adres na https://, sprawdź ustawienia trybu HTTPS dla tej witryny albo otwórz adres w innej przeglądarce. "
            "HTTP jest dostępny tylko w zaufanej sieci. Kod QR z adresem 127.0.0.1 działa na komputerze z serwerem.",
            parent=self.root)

    def refresh_devices(self):
        for service in self.retiring[:]:
            if not service.thread.is_alive():
                service.close()
                self.retiring.remove(service)
        finished_scan = False
        try:
            accounts, sessions, sizes = self.scan_result.get_nowait()
            finished_scan = True
            if accounts is not None:
                self.device_data = accounts, sessions
                self.usage_cache = sizes
                self.render_devices()
            self.usage_busy = False
        except Empty:
            pass
        if not finished_scan and not self.usage_busy and self.maintenance is None:
            self.usage_busy = True
            Thread(target=self.scan_devices, daemon=True).start()
        self.root.after(400 if self.usage_busy else 2500, self.refresh_devices)

    def scan_devices(self):
        try:
            accounts, sessions = self.store.overview(recent=True)
            sizes = {}
            for account in accounts:
                ident = account["id"]
                try:
                    path = self.store.root / "accounts" / ident / "library.sqlite3"
                    if path.is_file():
                        with database(self.store.library(ident).path, snapshot=True) as db:
                            sizes[ident] = usage(db)
                    else:
                        sizes[ident] = 0
                except (KeyError, OSError):
                    continue
            self.scan_result.put((accounts, sessions, sizes))
        except Exception:
            logger.exception("Odczyt listy kont")
            self.scan_result.put((None, None, None))

    def render_devices(self):
        accounts, sessions = self.device_data
        query = self.account_filter.get().strip().casefold()
        devices = {}
        for row in sessions:
            devices.setdefault(row["account"], []).append(row)
        visible = set()
        for row in accounts:
            ident = row["id"]
            group = devices.get(ident, [])
            amount = self.usage_cache.get(ident)
            if self.over_limit.get() and (amount is None or amount <= row["quota"]):
                continue
            if query and query not in ident.casefold() and not any(query in dev["ip"].casefold() for dev in group):
                continue
            used = "…" if amount is None else f"{amount / 1e6:.2f}"
            self.device_row(ident, "", ident, (f"{used} / {row['quota'] / 1e6:g} MB", "", "", ""))
            visible.add(ident)
            for device in group:
                key = device["id"]
                seen = datetime.fromtimestamp(device["seen"], PANEL_ZONE).strftime("%d.%m %H:%M")
                status = "Sesja ważna" if device["active"] else "Ostatnio widziane"
                self.device_row(key, ident, key if device["active"] else "Poprzednie logowanie",
                                ("", device["ip"], device["mac"] or "niedostępny", status + " · " + seen))
                visible.add(key)
            for child in self.devices.get_children(ident):
                if child not in visible:
                    self.devices.delete(child)
        for parent in self.devices.get_children():
            if parent not in visible:
                self.devices.delete(parent)

    def device_row(self, key, parent, label, values):
        if self.devices.exists(key):
            self.devices.item(key, text=label, values=values)
        else:
            self.devices.insert(parent, "end", iid=key, text=label, values=values)

    def selected_account(self):
        selection = self.devices.selection()
        return (self.devices.parent(selection[0]) or selection[0]) if selection and self.devices.exists(selection[0]) else None

    def revoke(self):
        selected = self.devices.selection()
        if self.maintenance is None and selected and self.devices.parent(selected[0]) and not selected[0].startswith("seen/"):
            self.store.revoke(selected[0])

    def change_quota(self):
        if self.maintenance is not None:
            return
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
        if self.maintenance is not None or self.usage_busy:
            return
        account = self.selected_account()
        devices = self.store.account_device_count(account) if account else None
        if devices is not None and messagebox.askyesno("Usuń konto",
                f"Trwale usunąć konto {account} i jego dane?\nWażne sesje: {devices[0]}.", parent=self.root):
            delete = self.service.delete_account if self.service else self.store.delete
            self.run_maintenance(lambda: delete(account), "Usuwanie konta.", "Konto usunięte.")

    def import_legacy(self):
        show_legacy_import(self.root, self.store, self.selected_account(), self.pause_accounts,
                           busy=self.maintenance is not None)

    def pause_accounts(self, work, progress, success, finished=None, *, quiet=False):
        if self.maintenance is not None or self.usage_busy:
            self.notice.set("Panel odczytuje dane. Spróbuj ponownie za chwilę.")
            return
        listener = self.service.listener if self.service else None
        if self.registration_window is not None and self.registration_window.winfo_exists():
            self.registration_window.destroy()
        try:
            self.stop()
        except RuntimeError as error:
            self.notice.set(str(error))
            return
        def resume(ok):
            if listener:
                self.start(listener, persist=False, fallback=True, use_entry=False, show_ready=False)
            if finished:
                finished()

        self.run_maintenance(work, progress, success, resume, quiet=quiet)

    def run_maintenance(self, work, progress, success, finished=None, *, quiet=False):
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
                self.notice.set("Operacja nie powiodła się. " + result[0])
                if not quiet:
                    messagebox.showerror("LernBetter", result[0], parent=self.root)
            elif success:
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
    try:
        root = tk.Tk()
    except tk.TclError as error:
        from desktop.launch import show_tk_failure
        show_tk_failure(error)
        return
    root.withdraw()
    try:
        probe_cipher()
        options.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_file = (options.data_dir / "panel.lock").open("a+b")
    except (OSError, RuntimeError) as error:
        messagebox.showerror("Nie można przygotować środowiska lub katalogu danych", str(error), parent=root)
        root.destroy()
        return
    with lock_file as lock:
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
                current = releases.current()
                application, _ = releases.paths(current)
                if application != Path(__file__).resolve().parents[1]:
                    raise RuntimeError("Wydanie zostało przełączone. Uruchom LernBetter ponownie.")
                if options.data_dir != releases.root / "data":
                    raise ValueError("Uruchom zainstalowane wydanie ze skrótu LernBetter.")
                data = releases.account_path(current)
            else:
                data = options.data_dir
            Panel(root, Accounts(data), options.data_dir)
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as error:
            messagebox.showerror("Nie można uruchomić LernBetter", str(error))
            root.destroy()
            return
        root.deiconify()
        root.mainloop()


if __name__ == "__main__":
    main()
