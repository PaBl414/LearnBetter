# Etap 19 · Kopie, utrzymanie i dystrybucja

## Windows x64

Rozpakuj pełny ZIP. **Uruchom.cmd** otwiera wersję przenośną z danymi w folderze `Dane`. **Zainstaluj.cmd** instaluje LernBetter do wskazanego folderu. Po instalacji uruchamiaj **LernBetter.cmd**. Paczka zawiera środowisko Python, zbudowany interfejs, narzędzia OCR, transkrypcję, modele AI i głosy. Nie potrzebujesz zewnętrznego Pythona, Node ani ustawień PowerShell.

Zamknij panel przed aktualizacją. **Aktualizuj.cmd** przyjmuje lokalny pełny ZIP podpisany kluczem wydania. Weryfikuje manifest i skróty, robi kopię oraz wykonuje migrację na oddzielnej bibliotece. Po sprawdzeniu przełącza wersję i dane razem. Uruchom `Aktualizuj.cmd rollback`, aby wrócić do poprzedniego wydania i jego biblioteki. **Odinstaluj.cmd** zachowuje katalog `data`.

## Kopie i utrzymanie

Panel tworzy kopię po 20:00 albo przy pierwszym późniejszym uruchomieniu. Przechowuje 7 kopii dziennych, 4 tygodniowe i 3 miesięczne. Kopie przed zmianami mają osobne nazwy. Wybierz **Drugi nośnik**, aby automatycznie kopiować archiwa na inny dostępny dysk. Panel pokazuje datę ostatniej kopii, stan drugiego nośnika, rozmiar danych, modele, zadania i dziennik błędów.

**Kopia zaszyfrowana** zapisuje przenośny plik `.lbk` zabezpieczony hasłem. **Odtwórz kopię** sprawdza poprawność danych w osobnym katalogu, tworzy kopię bieżących danych i otwiera odtworzoną bibliotekę. Odłączone kolejki wymagają ponownego uzgodnienia z serwerem. Kopia zawiera bibliotekę i przechowywane w niej ustawienia. Klucz CA i sparowane urządzenia są lokalne dla instalacji. Na innym komputerze ponów konfigurację zaufania i parowanie.

Materiały w koszu można przywrócić przez 30 dni. Archiwa z okresu sprzed usunięcia mogą nadal zawierać te materiały.

## Punkt kontrolny

Zapisano kod kopii, odbudowy biblioteki, dystrybucji offline i podpisanych aktualizacji. Skrypty budowania to `packaging/build_runtime.py` i `packaging/build_release.py`. Do podpisania następnych pakietów służy lokalny klucz z `.release-signing`; nie jest częścią wydania. Odbiór wykonany na tym komputerze jest opisany w statusie projektu.
