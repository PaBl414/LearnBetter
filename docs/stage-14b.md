# Etap 14B · Skany i notatki audio

W **Dokumentach** dodaj zdjęcie JPG, PNG lub WebP lub plik WAV, MP3, M4A, WebM. Dla obrazu i audio możesz wybrać polski, angielski albo wykrywanie automatyczne. OCR i transkrypcja działają lokalnie. Oryginał można pobrać z widoku dokumentu.

- **Skany.** PDF bez warstwy tekstowej na stronie ze skanem przechodzi przez OCR. Po odczycie wybierz fragment i porównaj tekst z obrazem. Rozwiń **Obrót, przycięcie i ponowny OCR**, aby poprawić ułożenie i odczytać wybraną stronę ponownie. Wycinek liczony jest w procentach pełnego obrazu przed obrotem. Przy niskiej pewności, wzorach, tabelach i piśmie ręcznym porównaj wynik z obrazem i uzupełnij opis.
- **Mikrofon.** Otwórz LernBetter przez HTTPS, zezwól przeglądarce użyć mikrofonu i kliknij **Nagraj**. Zatrzymaj lub wznów przechwytywanie przyciskiem pauzy. Partie powstają co około dwie sekundy, zapisują się w przeglądarce i trafiają na serwer. Po przerwie w połączeniu lub odłączeniu mikrofonu wybierz **Wyślij nagranie**, aby zachować dotychczasowe partie. Wróć do tego samego adresu LernBetter w tej samej przeglądarce.
- **Transkrypcja.** Kolejka przetwarza dźwięk po 30 sekund. Po anulowaniu lub błędzie wznawia pracę od ostatniego zapisanego segmentu. W widoku audio wybierz znacznik czasu, kliknij **Odsłuchaj fragment** i popraw tekst przed publikacją.

Limit oryginału i nagrania to 32 MiB. Plik audio może mieć do 2 godzin, a pojedyncze zdjęcie do 32 megapikseli.

## Aktualizacja na Windowsie

Uruchom instalację z nowej paczki w Pythonie 3.12 x64. Jeśli PowerShell blokuje skrypty `.ps1`, wykonaj te polecenia w katalogu projektu. Zachowaj katalog danych dotychczasowej instalacji.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index --require-hashes --find-links packaging\wheelhouse -r packaging\requirements-win.lock
.\.venv\Scripts\python.exe -X utf8 -m desktop.panel
```

Migracja `0011_document_media` uruchamia się wraz z projektem. Model wielojęzyczny small i dane językowe OCR są w `packaging/media-tools`.
