"""Select and transfer flashcard sets from an older library."""

import sqlite3
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from server.legacy_import import available_sets, import_plan, import_sets


def show_legacy_import(root, store, ident, pause_accounts, *, busy):
    if not ident or busy:
        messagebox.showinfo("Import", "Zaznacz konto docelowe w panelu.", parent=root)
        return
    path = filedialog.askopenfilename(parent=root, title="Biblioteka, do której masz dostęp",
                                      filetypes=[("Starsza biblioteka", "library.sqlite3")])
    if not path:
        return
    try:
        entries = available_sets(path)
    except (OSError, sqlite3.Error, ValueError):
        messagebox.showerror("Import", "Nie można odczytać starszej biblioteki.", parent=root)
        return
    window = tk.Toplevel(root)
    window.title("Wybierz zestawy do przeniesienia")
    window.transient(root)
    ttk.Label(window, text="Konto docelowe " + ident).pack(padx=12, pady=8)
    listing = tk.Listbox(window, selectmode="extended", width=60, height=14)
    listing.pack(padx=12, pady=8, fill="both", expand=True)
    for entry in entries:
        listing.insert("end", f"{entry['title']}  ({entry['cards']} fiszek)")

    def finish():
        selected = [entries[index]["id"] for index in listing.curselection()]
        if not selected:
            return
        try:
            plan = import_plan(path, selected)
        except (OSError, sqlite3.Error, ValueError):
            messagebox.showerror("Import", "Nie można przygotować wybranych zestawów.", parent=window)
            return
        size = f"{plan['bytes'] / 1_000_000:.2f} MB"
        note = f"Zestawy: {len(selected)}. Szacowany rozmiar: {size}.\n"
        note += "Import obejmuje fiszki i ich załączniki. Pomija postępy, sesje, foldery, tagi i dokumenty. Kontynuować?"
        if not messagebox.askyesno("Potwierdź dostęp do starej biblioteki", note, parent=window):
            return
        password = simpledialog.askstring("Zgoda właściciela konta", "Hasło konta docelowego",
                                          show="*", parent=window)
        if password is None:
            return
        window.destroy()

        def work():
            store.authorize_local_import(ident, password)
            result = import_sets(path, selected, store.library(ident), plan["fingerprint"])
            return f"Przeniesiono {result['imported']}. Pominięto {result['skipped']}."

        pause_accounts(work, "Przenoszę wybrane zestawy…", "Import zakończony.")

    ttk.Button(window, text="Podgląd importu", command=finish).pack(pady=8)
