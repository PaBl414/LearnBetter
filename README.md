# LernBetter

LernBetter to aplikacja do nauki w sieci lokalnej. Panel serwera działa na Windowsie, a z aplikacji można korzystać w przeglądarce na komputerze lub telefonie.

## Co działa w trybie kont

- Prywatne biblioteki, edytor zestawów, fiszki, ćwiczenia, testy, postępy i gry.
- Rejestracja i logowanie, lokalna CAPTCHA, ograniczenia rejestracji oraz kody administratora.
- Oddzielne bazy SQLCipher, szyfrowane załączniki oraz zaszyfrowane kopie kont `.lbaccounts`.

Starsza biblioteka zachowuje własny katalog. Dokumenty, asystent, pracownia, synteza mowy, pokoje i nauka offline pozostają funkcjami wcześniejszego trybu i nie są dostępne w trybie kont.

## Uruchomienie ze źródeł

Zainstaluj **Python 3.12 x64 dla Windows z Tcl/Tk** i **Node.js 22.12 lub nowszy**. W głównym folderze projektu uruchom w PowerShellu:

```powershell
.\packaging\setup.ps1 -FromPyPI
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe -m desktop.panel
```

Pierwsze pobranie zależności wymaga internetu. Do późniejszego uruchomienia wystarczy ostatnia komenda. Jeśli masz pełny katalog `packaging/wheelhouse`, możesz zainstalować pakiety Pythona bez sieci, pomijając `-FromPyPI`. Pakiety JavaScript są przypięte w `web/package-lock.json`.

Panel zaczyna nasłuchiwać na tym komputerze. Aby włączyć dostęp z telefonu, wybierz swój interfejs LAN i kliknij **Zastosuj adres**. Panel pokaże adres HTTP i kod QR. Domyślny port to `8443`. **Używaj zaufanej sieci lokalnej. HTTP nie szyfruje komunikacji.**

Ustawienia punktacji są w `server/registration_config.py`. W panelu **Ochrona rejestracji** administrator może przejrzeć decyzje, wydać kod dla konkretnej sprawy, anulować naliczony czas lub przyznać wyjątek dla jednej rejestracji.

## Testy

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p stage_13_games.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'stage_2[12]*.py' -v
```

Te same sprawdzenia i kompilację interfejsu uruchamia GitHub Actions na Windowsie.

## Dokumentacja

- [Jak opublikować źródła i gdzie są pliki wydania](docs/github.md)
- [Mapa projektu](docs/project-map.md)
- [Plan projektu](LernBetter_Plan.md)
- [Wcześniejszy stan projektu i opis etapów](docs/status.md)

## Licencja

Kod i dokumentacja LernBetter są dostępne na [licencji MIT](LICENSE). Komponenty zewnętrzne zachowują własne licencje.
