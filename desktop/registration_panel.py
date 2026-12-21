"""Local administrator controls for registration challenges."""

from datetime import datetime
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk


DECISIONS = {
    "captcha": "CAPTCHA", "captcha_failed": "Błędna CAPTCHA", "wait": "Oczekiwanie",
    "admin": "Potrzebny kod", "registered": "Utworzono konto", "name_unavailable": "Nazwa niedostępna",
    "assistance_requested": "Prośba o weryfikację", "verify_captcha": "Potwierdzono CAPTCHA",
    "issue": "Wydano kod", "cancel": "Anulowano karę", "exception": "Przyznano wyjątek",
}


def show_registration_panel(parent, risk):
    window = tk.Toplevel(parent)
    window.title("LernBetter · Ochrona rejestracji")
    frame = ttk.Frame(window, padding=12)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    table = ttk.Treeview(frame, columns=("time", "case", "decision", "scores", "state"),
                         show="headings", selectmode="browse", height=16)
    for column, title, size in (
            ("time", "Czas", 110), ("case", "Numer sprawy", 255), ("decision", "Decyzja", 150),
            ("scores", "Urządzenie / Sieć / Próby", 170), ("state", "Stan sprawy", 100)):
        table.heading(column, text=title)
        table.column(column, width=size)
    table.grid(row=0, column=0, sticky="nsew")
    scroll = ttk.Scrollbar(frame, command=table.yview)
    table.configure(yscrollcommand=scroll.set)
    scroll.grid(row=0, column=1, sticky="ns")

    def refresh(case=None):
        selection = table.selection()
        table.delete(*table.get_children())
        now = int(risk.clock())
        for row in risk.history(case=case):
            groups = row["device"], row["network"], row["behavior"]
            points = " / ".join(map(str, groups)) + f" = {sum(groups)}" if groups[0] is not None else "—"
            remaining = max((row["wait_until"] or 0) - now, 0)
            state = ("Zamknięta" if row["done"] else f"{remaining // 60} min {remaining % 60:02d} s"
                     if remaining else "Otwarta" if row["done"] == 0 else "Wygasła")
            table.insert("", "end", iid=str(row["id"]), values=(
                datetime.fromtimestamp(row["at"]).strftime("%d.%m %H:%M:%S"),
                row["case_id"], DECISIONS.get(row["decision"], row["decision"]), points, state,
            ))
        if selection and table.exists(selection[0]):
            table.selection_set(selection[0])

    def selected_case():
        selection = table.selection()
        if selection:
            return table.set(selection[0], "case")
        messagebox.showinfo("Ochrona rejestracji", "Wybierz sprawę z historii.", parent=window)
        return None

    def act(action):
        ident = selected_case()
        if ident is None:
            return
        if action in {"cancel", "exception", "verify_captcha"}:
            prompt = ("Anulować aktualną karę dla tej sprawy?" if action == "cancel"
                      else "Potwierdzić tożsamość osoby w tej sprawie? Naliczony czas nadal obowiązuje."
                      if action == "verify_captcha" else "Zezwolić na jedną rejestrację w tej sprawie bez dodatkowych wyzwań?")
            if not messagebox.askyesno("Ochrona rejestracji", prompt, parent=window):
                return
        try:
            code = risk.admin(ident, action)
        except ValueError as error:
            messagebox.showerror("Ochrona rejestracji", str(error), parent=window)
        else:
            refresh()
            if code:
                # The original code is never shown again in the decision history.
                minutes = risk.policy.admin_code_ttl // 60
                simpledialog.askstring("Jednorazowy kod", f"Skopiuj kod. Jest ważny {minutes} min.",
                                       initialvalue=code, parent=window)

    def select_case():
        ident = simpledialog.askstring("Znajdź sprawę", "Wklej numer sprawy otrzymany od użytkownika.", parent=window)
        if not ident:
            return
        ident = ident.strip().lower()
        refresh(ident)
        for item in table.get_children():
            if table.set(item, "case") == ident:
                table.selection_set(item)
                table.see(item)
                return
        messagebox.showinfo("Znajdź sprawę", "Nie znaleziono sprawy w historii.", parent=window)

    controls = ttk.Frame(frame)
    controls.grid(row=1, column=0, sticky="w", pady=(8, 0))
    for label, command in (
            ("Odśwież", refresh), ("Znajdź sprawę", select_case),
            ("Potwierdź CAPTCHA", lambda: act("verify_captcha")), ("Wydaj kod", lambda: act("issue")), ("Anuluj karę", lambda: act("cancel")),
            ("Przyznaj wyjątek", lambda: act("exception"))):
        ttk.Button(controls, text=label, command=command).pack(side="left", padx=(0, 5))
    refresh()
    return window
