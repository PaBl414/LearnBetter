# LernBetter

LernBetter to aplikacja do nauki w sieci lokalnej. Panel serwera działa na Windowsie i Linuksie x86_64, a z aplikacji można korzystać w przeglądarce na komputerze lub telefonie.

## Co działa w trybie kont

- Prywatne biblioteki, edytor zestawów, fiszki, ćwiczenia, testy, postępy i gry.
- Rejestracja i logowanie, lokalna CAPTCHA, ograniczenia rejestracji oraz kody administratora.
- Oddzielne bazy SQLCipher, szyfrowane załączniki oraz zaszyfrowane kopie kont `.lbaccounts`.

Starsza biblioteka zachowuje własny katalog. Dokumenty, asystent, pracownia, synteza mowy, pokoje i nauka offline pozostają funkcjami wcześniejszego trybu i nie są dostępne w trybie kont.

## Uruchomienie ze źródeł

### Windows

Zainstaluj **Python 3.12 x64 dla Windows z Tcl/Tk** i **Node.js 22.12 lub nowszy**. W głównym folderze projektu uruchom w PowerShellu:

```powershell
.\packaging\setup.ps1 -FromPyPI
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe -m desktop.panel
```

Pierwsze pobranie zależności wymaga internetu. Do późniejszego uruchomienia wystarczy ostatnia komenda. Jeśli masz pełny katalog `packaging/wheelhouse`, możesz zainstalować pakiety Pythona bez sieci, pomijając `-FromPyPI`. Pakiety JavaScript są przypięte w `web/package-lock.json`.

### Linux

Wymagania obejmują **CPython 3.12–3.14 z Tcl/Tk i venv**, **Node.js 22.12 lub nowszy z npm** oraz sesję graficzną dla panelu. Zainstaluj pakiety odpowiednie dla swojej dystrybucji.

| Dystrybucja | Pakiety systemowe |
|---|---|
| Ubuntu 24.04+ / Debian 13 | `sudo apt update && sudo apt install python3 python3-venv python3-tk iproute2` |
| Fedora | `sudo dnf install python3 python3-tkinter nodejs npm iproute` |
| Arch Linux | `sudo pacman -Syu python tk nodejs npm iproute2` |

Sprawdź wersję przez `node --version`. Jeśli Twoja dystrybucja oferuje starszą wersję lub nie instalowałeś Node.js, pobierz aktualne wydanie LTS z [nodejs.org](https://nodejs.org/en/download). Na Ubuntu i Debianie kroki powyżej instalują tylko pakiety systemowe związane z Pythonem i siecią.

W katalogu projektu uruchom:

```bash
bash packaging/setup.sh
bash packaging/start.sh
```

Pierwsze polecenie wymaga internetu. Tworzy środowisko `.venv-linux`, instaluje zależności i buduje interfejs. Przy każdym następnym starcie wystarczy drugie polecenie. Możesz wskazać innego Pythona, np. `PYTHON=python3.12 bash packaging/setup.sh`.

Domyślny katalog danych to `~/.local/share/LernBetter`. Klucz SQLCipher jest osobnym plikiem dostępnym tylko właścicielowi w `~/.config/LernBetter/PrivateKeys`. Aplikacja uwzględnia `XDG_DATA_HOME` i `XDG_CONFIG_HOME`. Do przenoszenia kont między komputerami używaj zaszyfrowanej kopii `.lbaccounts`. Instalator i paczka offline z wcześniejszych etapów są przeznaczone dla Windowsa.

### Po uruchomieniu

Panel zaczyna nasłuchiwać na tym komputerze. Aby włączyć dostęp z telefonu, wybierz swój interfejs LAN i kliknij **Zastosuj adres**. Panel pokaże adres HTTP i kod QR. Domyślny port to `8443`. **Używaj zaufanej sieci lokalnej. HTTP nie szyfruje komunikacji.**

Ustawienia punktacji są w `server/registration_config.py`. W panelu **Ochrona rejestracji** administrator może przejrzeć decyzje, wydać kod dla konkretnej sprawy, anulować naliczony czas lub przyznać wyjątek dla jednej rejestracji.

## Testy

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p stage_13_games.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'stage_2[12]*.py' -v
```

Na Linuksie zamień `.\.venv\Scripts\python.exe` na `.venv-linux/bin/python`. GitHub Actions uruchamia te sprawdzenia i kompilację interfejsu na Windowsie i Ubuntu.

## Dokumentacja

- [Jak opublikować źródła i gdzie są pliki wydania](docs/github.md)
- [Mapa projektu](docs/project-map.md)
- [Plan projektu](LernBetter_Plan.md)
- [Wcześniejszy stan projektu i opis etapów](docs/status.md)

## Licencja

Kod i dokumentacja LernBetter są dostępne na [licencji MIT](LICENSE). Komponenty zewnętrzne zachowują własne licencje.
