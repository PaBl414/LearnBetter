# LernBetter na Windows

## Pierwsze uruchomienie

1. Ze źródeł zainstaluj Python 3.12 x64 z Tcl/Tk oraz Node.js 22.12 lub nowszy. W głównym folderze uruchom `py -3.12 desktop/launch.py` i wybierz **Przygotuj i uruchom**. Z gotowej paczki Windows uruchom **LernBetter.cmd**.
2. Na komputerze z serwerem kliknij **Otwórz LernBetter**. Domyślna konfiguracja lokalna otwiera `http://127.0.0.1:8443`. Na telefonie w tej samej sieci wybierz w panelu interfejs LAN, kliknij **Zastosuj adres**, a potem zeskanuj nowy kod QR lub otwórz skopiowany adres.
3. Na stronie wybierz **Utwórz konto** lub **Zaloguj się**. Użyj hasła przeznaczonego dla LernBetter, ponieważ HTTP przesyła dane bez szyfrowania. W panelu można zmienić port. Adres i QR uwzględnią nowy port.

## Diagnostyka

- **Błąd SSL.** Skopiuj adres z panelu i sprawdź, czy przeglądarka używa `http://` oraz portu widocznego w panelu. Jeśli adres zmienia się na `https://`, sprawdź ustawienia trybu HTTPS dla tej witryny.
- **Brak sterownika SQLCipher.** W wersji źródłowej ponownie wybierz **Przygotuj i uruchom**. Sprawdź `.venv/setup.log` lub uruchom `.\.venv\Scripts\python.exe -m server.diagnostics`. Przy błędzie klucza zachowaj bazę i powiązany klucz oraz sprawdź możliwość przywrócenia kopii.

## Konta i kopie

W panelu kont można sprawdzić użycie miejsca, zmienić limit, odłączyć urządzenie i usunąć konto po potwierdzeniu. Do przenoszenia kont służą zaszyfrowane kopie `.lbaccounts` i ich klucz odzyskiwania. Aktualne polecenia kopii i aktualizacji opisuje [README](../README.md#kopie-i-aktualizacje).

W bibliotece utwórz zestaw, otwórz edytor i wybierz **Importuj karty**. Wklej pary rozdzielone tabulatorem lub wskaż plik CSV, TSV, TXT, XLSX albo LBSET. Sprawdź podgląd, dodaj karty do szkicu i zapisz zestaw.

Instrukcja parowania należy do [archiwum starszego trybu HTTPS](stage-02.md).
