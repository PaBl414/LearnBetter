"""Backup dialogs and automatic backup scheduling for the desktop panel."""

from datetime import datetime
from time import monotonic
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

from server.account_backup import check_accounts_backup, check_account_startup, export_accounts, restore_accounts
from server.maintenance import AccountBackupSchedule, PANEL_ZONE


class BackupControls:
    def __init__(self, panel, security_root):
        self.panel = panel
        self.schedule = AccountBackupSchedule(panel.store, security_root)
        self.retry_at = 0
        self.status = tk.StringVar()

    def backup_accounts(self):
        if self.panel.maintenance is not None:
            return
        path = filedialog.asksaveasfilename(defaultextension=".lbaccounts",
                                            filetypes=[("Zaszyfrowane konta", "*.lbaccounts")])
        if not path:
            return
        password = simpledialog.askstring("Kopia kont", "Hasło do kopii (minimum 12 znaków)",
                                          show="*", parent=self.panel.root)
        if not password or len(password) < 12:
            return
        self.panel.pause_accounts(lambda: export_accounts(self.panel.store, path, password),
                            "Zapisywanie zaszyfrowanej kopii.", "Kopia kont zapisana.")

    def check_startup(self):
        self.check_backup(startup=True)

    def check_backup(self,startup=False):
        if self.panel.maintenance is not None:
            return
        path = filedialog.askopenfilename(filetypes=[("Zaszyfrowane konta", "*.lbaccounts")])
        if not path:
            return
        password = simpledialog.askstring("Sprawdź kopię", "Hasło do kopii lub treść pliku klucza odzyskiwania",
                                          show="*", parent=self.panel.root)
        if not password:
            return
        output = []

        def finish(ok):
            if not ok:
                return
            report = output[0]
            warning = "" if report["format"] >= 2 else (
                "\nStarszy format nie przechowuje listy bibliotek. Sprawdzono biblioteki obecne w kopii.")
            messagebox.showinfo("Kopia sprawdzona",
                                f"Konta: {report['accounts']}\nBiblioteki: {report['libraries']}\n"
                                f"Załączniki: {report['attachments']}\n"
                                f"Rozmiar: {report['bytes'] / 1e6:.2f} MB{warning}"+("\nMigracje, katalogi i próbki: OK" if startup else ""))

        self.panel.run_maintenance(lambda: output.append((check_account_startup if startup else check_accounts_backup)(path, password)),
                             "Sprawdzanie zaszyfrowanej kopii.", "Kopia przeszła kontrolę.", finish)

    def restore_accounts(self):
        if self.panel.maintenance is not None:
            return
        path = filedialog.askopenfilename(filetypes=[("Zaszyfrowane konta", "*.lbaccounts")])
        if not path:
            return
        parent = filedialog.askdirectory(title="Wybierz miejsce na nowy folder danych")
        if not parent:
            return
        password = simpledialog.askstring("Odtwórz kopię", "Hasło do kopii lub treść pliku klucza odzyskiwania",
                                          show="*", parent=self.panel.root)
        if not password:
            return
        output = []

        def finish(ok):
            if ok:
                messagebox.showinfo("Kopia odtworzona", f"Dane są w nowym folderze:\n{output[0]}\n\n"
                                    "Aby je otworzyć, uruchom panel z opcją --data-dir wskazującą ten folder.")

        self.panel.run_maintenance(lambda: output.append(restore_accounts(path, parent, password)),
                             "Sprawdzanie i odtwarzanie kopii.", "Kopia odtworzona w nowym folderze.", finish)

    def update_backup_status(self):
        config = self.schedule.config()
        verified = config.get("verified")
        stamp = datetime.fromisoformat(verified).astimezone(PANEL_ZONE).strftime("%d.%m.%Y %H:%M") if verified else "brak"
        detail = f"codziennie o {config['hour']:02d}:00" if config.get("enabled") else "wyłączony"
        info=self.schedule.attempt_status()
        attempt=info.get("attempt")
        error=info.get("error")
        retry=info.get("retry")
        labels={"missing_device":"Nośnik niedostępny","no_space":"Brak miejsca","denied":"Odmowa zapisu","verification":"Kontrola kopii nieudana","backup_failed":"Tworzenie kopii nieudane"}
        extra=("\nOstatnia próba: "+datetime.fromisoformat(attempt).astimezone(PANEL_ZONE).strftime("%d.%m. %H:%M")) if attempt else ""
        if error:extra+=" · "+labels.get(error,"Nieznany błąd")
        if retry:extra+=" · Ponowienie: "+datetime.fromisoformat(retry).astimezone(PANEL_ZONE).strftime("%d.%m. %H:%M")
        self.status.set(f"Harmonogram {detail} · Ostatnia zweryfikowana kopia {stamp}"+extra)

    def configure_backup(self):
        if self.panel.maintenance is not None:
            return
        config = self.schedule.config()
        if config.get("enabled"):
            result = messagebox.askyesnocancel("Harmonogram kopii",
                "Tak — ustaw godzinę i folder.\nNie — wyłącz harmonogram.\nAnuluj — wróć do panelu.", parent=self.panel.root)
            if result is None:
                return
            if not result:
                self.schedule.disable()
                self.update_backup_status()
                return
        directory = filedialog.askdirectory(title="Wybierz folder kopii", parent=self.panel.root)
        if not directory:
            return
        hour = simpledialog.askinteger("Godzina kopii", "Podaj godzinę w czasie polskim (0–23)",
                                       initialvalue=config.get("hour", 20), minvalue=0, maxvalue=23, parent=self.panel.root)
        if hour is None:
            return
        recovery = filedialog.asksaveasfilename(title="Zapisz klucz odzyskiwania na osobnym nośniku",
            defaultextension=".txt", initialfile="LernBetter-klucz-odzyskiwania.txt", parent=self.panel.root)
        if recovery:
            self.panel.run_maintenance(lambda: self.schedule.configure(directory, hour, recovery),
                "Zapisywanie harmonogramu…", "Harmonogram zapisany. Zachowaj plik klucza poza komputerem.",
                lambda ok: self.update_backup_status() if ok else None)

    def retry_now(self):
        if self.panel.maintenance is not None or self.panel.usage_busy or not self.schedule.config().get("enabled"):
            return
        self.panel.pause_accounts(self.schedule.run,"Ponawianie kopii automatycznej.",
            "Kopia automatyczna zapisana i sprawdzona.",self.update_backup_status,quiet=True)

    def tick_backups(self):
        try:
            if self.panel.maintenance is None and not self.panel.usage_busy and monotonic() >= self.retry_at:
                self.update_backup_status()
                if self.schedule.due():
                    self.retry_at = monotonic() + 300
                    self.panel.pause_accounts(self.schedule.run, "Automatyczna kopia. Serwer chwilowo zatrzymany.",
                        "Kopia automatyczna zapisana i sprawdzona.", self.update_backup_status, quiet=True)
        except (ValueError, RuntimeError, OSError) as error:
            self.retry_at = monotonic() + 300
            self.panel.notice.set(f"Harmonogram kopii: {error}")
        finally:
            self.panel.root.after(5000, self.tick_backups)
