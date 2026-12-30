# LernBetter

LernBetter to aplikacja do nauki w sieci lokalnej. Panel serwera działa na Windowsie i Linuksie x86_64, a z aplikacji można korzystać w przeglądarce na komputerze lub telefonie.

## Co działa w trybie kont

- Prywatne biblioteki, edytor zestawów, fiszki, ćwiczenia, testy, postępy i gry.
- Warsztat fiszek: **Utwórz → Z notatek**. Prywatne szkice do 50 propozycji, lokalne rozpoznawanie par i luk, próby bez zapisania postępów, wykrywanie powtórek, cytaty dokumentów i kontrolowana publikacja. Szkice wliczają się do limitu konta i zaszyfrowanego eksportu; pełna wklejka jest utrwalana tylko na życzenie. Warsztat nie jest dostępny w starszym trybie wspólnym.
- Fiszki mają osobne animacje odwracania i zmiany karty, gesty przeglądania na telefonie oraz czytelną siatkę ocen FSRS. Dzienny kalendarz pokazuje szczegóły wybranego dnia.
- W ustawieniach można zobaczyć podgląd wyglądu przed zapisem i włączyć opcjonalne dźwięki nauki (domyślnie wyłączone). Dźwięki nie dotyczą dyktand, testów ani gier.

- Strona startowa z planem na dziś, ostatnio ćwiczonymi zestawami i wznowieniem sesji. Skrót `Ctrl+K` (macOS: `Cmd+K`) otwiera wyszukiwanie funkcji.
- Historia błędów z filtrem poprawionych kart i powtarzaniem pełnego zakresu w partiach do 100 fiszek. W pakiecie offline można wybrać kierunek nauki.
- **Postępy → Błędy → Mylone pojęcia** (od wersji **0.5.0**) pokazują pary mylone w różnych sesjach. Możesz też wybrać dwie fiszki w zestawie, porównać odpowiedzi, zapisać własną wskazówkę i sprawdzić się bez podpowiedzi po przerwie. Dwie odpowiedzi trafiają do postępów po zakończeniu sprawdzenia.
- Biblioteka z podziałem na strony, zapisanymi widokami i zmianą tagów wielu zaznaczonych zestawów. Przeniesienie zestawu do kosza można cofnąć z jego widoku; trwałe usunięcie nie podlega tej opcji.
- W widoku zestawu możesz filtrować fiszki według postępów, terminu, gwiazdek i mediów. Wybór kart działa między stronami i filtrami. Tryb **Sprawdź się tutaj** odsłania odpowiedzi na żądanie i nie zapisuje postępów.
- **Ćwicz wybrane** dzieli fiszki na partie do przeglądania, powtórek FSRS lub lekcji. Powrót do zestawu z edytora lub nauki odtwarza roboczy wybór w bieżącym logowaniu. Gwiazdki zmieniane zbiorczo można cofnąć dla fiszek, których stan nadal odpowiada zapisanej zmianie.
- W tabeli edytora można wkleić dwukolumnowy arkusz, sprawdzić niepełne i powtarzające się fiszki oraz wykonać dosłowną zamianę tekstu z podglądem. Nowe obrazy PNG/JPEG można przyciąć przed przesłaniem.
- Profile ustawień nauki, ćwiczeń i testów są zapisywane w bibliotece konta. W dyktandzie dostępne są trzy odsłuchy z przerwami; przed oddaniem testu można przejrzeć braki i oznaczenia, a oddane podejścia porównać.
- W edytorze fiszki otwórz **Multimedia → Oznacz elementy**. Dodaj regiony z nazwami i opcjonalnymi opisami. W podglądzie ucznia sprawdź, czy zasłony zakrywają podpisy. W prywatnym koncie **Ucz się z obrazu** pozwala nazwać zakryte miejsca, wskazać je na ilustracji lub odpowiedzieć na podstawie opisu. Po rundzie możesz wrócić do trudnych miejsc. Wyniki regionów mają własny reset i przenoszą się w eksporcie prywatnej biblioteki.
- Plan tygodniowy pokazuje minuty celów i aktualne terminy FSRS osobno. Podgląd zmiany celu, gotowość w wymaganych kierunkach oraz historia pojedynczej fiszki są dostępne w postępach. Drukowanie można ograniczyć do fiszek z gwiazdką lub do poprawy.
- W **Postępy → Plan nauki → Połącz plany** można ustawić wspólny budżet dla kilku celów. Każdy dzień ma osobny limit od 0 do 720 minut, a zero oznacza wolne. Można zapisać wyjątki dat, wyłączyć naukę w dniu sprawdzianu i sprawdzić wpływ zmian przed zapisem. Widok **Mój tydzień** pokazuje 28 dni, odlicza zmierzoną aktywność i pozwala rozpocząć dzisiejszy blok. Przydział i czas są szacunkami. Kalendarz ICS jest kopią bieżącego planu, domyślnie bez nazw celów. Profil i jego ustawienia przenoszą się razem z prywatną biblioteką.
- Dyktando z lokalną syntezą mowy oraz podgląd i potwierdzanie resetu postępów.
- Rejestracja i logowanie, lokalna CAPTCHA, ograniczenia rejestracji oraz kody administratora.
- Oddzielne bazy SQLCipher, szyfrowane załączniki oraz zaszyfrowane kopie kont `.lbaccounts`.
- Prywatne dokumenty z odnośnikami z fiszek, korekta OCR i notatki z nagrań. OCR, transkrypcja i asystent wymagają odpowiednich lokalnych pakietów.
- Pokoje LAN dla zalogowanych kont. Uczestnicy dołączają z pseudonimem, a wyniki grupowe są dobrowolne i zbiorcze.
- Pakiety offline na komputerze przy bezpiecznym adresie, np. `http://127.0.0.1:8443`. Otwierają się osobnym hasłem. Odłączenie urządzenia w panelu nie usuwa pakietu z urządzenia, które nie ma połączenia.

Starsza biblioteka zachowuje własny katalog. Porównanie modułów w obu trybach znajduje się w [stanie projektu](docs/status.md).

Ze starszej biblioteki można przenieść wybrane zestawy przez **Import ze starszej biblioteki** w panelu serwera. Wskaż konto, plik `library.sqlite3` i zestawy. Po podglądzie właściciel potwierdza hasłem konta. Import zapisuje kopię bazy docelowej i przenosi fiszki z załącznikami. Historia wspólnej nauki pozostaje w starszej bibliotece.

## Uruchomienie ze źródeł

### Windows

Zainstaluj **Python 3.12 x64 z Tcl/Tk** i **Node.js 22.12 lub nowszy**. Z głównego folderu projektu uruchom:

```powershell
py -3.12 desktop/launch.py
```

Wybierz **Przygotuj i uruchom** przy pierwszym starcie. Ten krok może wymagać internetu. Wybierz **Dodaj skrót** lub wykonaj `py -3.12 desktop/launch.py --shortcut`, aby utworzyć jeden skrót **Uruchom LernBetter** na pulpicie. Kolejne uruchomienia korzystają z lokalnego środowiska. W razie błędu możesz ponowić przygotowanie i odczytać dziennik `.venv/setup.log`.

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
python3 desktop/launch.py
```

Przy pierwszym starcie wybierz **Przygotuj i uruchom**. Dodaj skrót **Uruchom LernBetter** do menu aplikacji przyciskiem w oknie lub komendą `python3 desktop/launch.py --shortcut`. Kolejne starty używają lokalnego środowiska. Wybór innego interpretera, np. `python3.12 desktop/launch.py`, wpływa na pierwszy etap przygotowania.

Domyślny katalog danych to `~/.local/share/LernBetter`. Klucz SQLCipher jest osobnym plikiem dostępnym tylko właścicielowi w `~/.config/LernBetter/PrivateKeys`. Aplikacja uwzględnia `XDG_DATA_HOME` i `XDG_CONFIG_HOME`. Do przeniesienia całej instalacji między komputerami używaj zaszyfrowanej kopii `.lbaccounts`. Instalator i paczka offline z wcześniejszych etapów są przeznaczone dla Windowsa.

### Po uruchomieniu

Przy pierwszym uruchomieniu panel nasłuchuje na tym komputerze. Aby włączyć dostęp z telefonu, wybierz interfejs LAN i kliknij **Zastosuj adres**. Panel zapamiętuje ostatni działający adres i port. Domyślny port to `8443`. **HTTP · sieć zaufana** oznacza, że komunikacja w LAN jest nieszyfrowana. Klienci otrzymują komunikat z nowym adresem przed zamknięciem poprzedniego nasłuchu.

**„SSL otrzymał rekord przekraczający…”** — w panelu kliknij **Kopiuj adres** i wklej go w pasek przeglądarki. Po załadowaniu sprawdź, czy adres nadal zaczyna się od `http://` i ma port widoczny w panelu. Jeśli przeglądarka wymusza HTTPS, sprawdź ustawienia trybu HTTPS dla tej witryny albo użyj innej przeglądarki. Instrukcję znajdziesz również w **Pomoc SSL** w panelu. QR z adresem `127.0.0.1` działa na komputerze z serwerem.

**SQLCipher** — panel przed otwarciem kont sprawdza aktualny interpreter i wykonuje próbę szyfrowania. W razie braku sterownika wyświetla polecenie naprawy. W źródłach uruchom ponownie przygotowanie z programu startowego. Jeśli istniejąca baza zgłasza zły klucz lub możliwe uszkodzenie, zachowaj jej pliki i użyj sprawdzonej kopii oraz odpowiedniego klucza.

### Kopie i aktualizacje

W panelu **Harmonogram kopii** wybierz folder i godzinę w czasie polskim. Panel nadrobi pominięty termin i zatrzyma zapisy na czas migawki. Zachowuje siedem ostatnich automatycznych kopii i usuwa starszą dopiero po sprawdzeniu nowej. Zapisz klucz odzyskiwania osobno i zabierz jego kopię poza komputer. Przy sprawdzaniu lub odtwarzaniu archiwum wklej zawartość pliku klucza w pole hasła.

Podpisaną paczkę Windows uruchom przez `LernBetter.cmd`. Jeżeli chcesz ją zainstalować w osobnym katalogu, uruchom w rozpakowanej paczce `runtime\python.exe -m desktop.release_cli install`. Do aktualizacji zamknij panel i wskaż ZIP w `Aktualizuj.cmd`. Przy pierwszym przejściu ze starszej instalacji użyj programu z nowej, zaufanej paczki: `runtime\python.exe -m desktop.release_cli update "KATALOG_INSTALACJI" "PAKIET.zip"`. Aktualizacja weryfikuje podpis i uruchamia próbnie serwer na kopii danych. `Aktualizuj.cmd rollback` przełącza na poprzednią aplikację razem z jej danymi z momentu aktualizacji. Dane utworzone później pozostają w generacji nowszej wersji.

Ustawienia punktacji są w `server/registration_config.py`. W panelu **Ochrona rejestracji** administrator może przejrzeć decyzje, wydać kod dla konkretnej sprawy, anulować naliczony czas lub przyznać wyjątek dla jednej rejestracji.

### Konto, urządzenia i przechowywanie danych

W **Ustawieniach** możesz zmienić hasło, odłączyć pozostałe urządzenia, nazwać sesje i wygenerować jednorazowy kod odzyskiwania. Zapisz go poza urządzeniem. Kod jest ważny przez rok, a zmiana lub odzyskanie hasła kończy sesje i unieważnia stary kod.

Sesja trwa maksymalnie 30 dni od logowania. Historia logowań jest czyszczona po 30 dniach od wpisu. Sygnały rejestracji mają własne terminy. Próby wygasają po 24 godzinach, adresy IP używane przez punktację po 7 dniach, a fingerprint po 60 dniach. Powiązania MAC i przeglądarki znikają po usunięciu konta. Kopie zachowują stan z dnia utworzenia i wymagają osobnego usuwania. Przy odtworzeniu serwer usuwa wygasłe metadane oraz wszystkie sesje i kody odzyskiwania.

Przy obrazkowej CAPTCHA można poprosić administratora o lokalne potwierdzenie pod numerem sprawy. Po potwierdzeniu obowiązuje ten sam czas oczekiwania.

W **Ustawieniach → Miejsce na koncie** sprawdzisz limit, zużycie i największe załączniki. Plik współdzielony przez kilka fiszek zajmuje miejsce raz. Większe pliki mogą być nadal zarejestrowane w galerii po odpięciu od ostatniej fiszki. Nieużywane pliki można stamtąd usunąć w widoku miejsca.

Do przeniesienia jednej biblioteki użyj opcji **Przenieś bibliotekę**. Plik `.lblibrary` zawiera materiały, załączniki i postępy. Ustaw osobne hasło archiwum. Import przyjmuje pliki do 64 MiB i wczytuje je do pustej biblioteki w zgodnej wersji aplikacji. Po udanym imporcie zaloguj się ponownie na koncie docelowym.

### Dyktando i reset postępów

Dyktando korzysta z nagrania z fiszki albo generuje głos lokalnie przez Piper. Pełna paczka Windows zawiera modele głosu. Jeśli uruchamiasz aplikację ze źródeł i w katalogu `voices` nie ma modeli `.onnx`, pobierz je raz:

```powershell
.\.venv\Scripts\python.exe -m piper.download_voices --download-dir voices pl_PL-gosia-medium en_US-ljspeech-medium
```

Na Linuksie zamień ścieżkę Pythona na `.venv-linux/bin/python`. Samo odtwarzanie działa bez internetu.

W **Postępy → Reset danych nauki** wybierz zakres, sprawdź podgląd i potwierdź reset. Aplikacja zachowuje do pięciu zaszyfrowanych punktów sprzed resetu w podkatalogu `accounts/<id>/backups`. Każdy punkt zawiera bazę SQLCipher danego konta bez plików multimedialnych. Do samodzielnego odtworzenia całego konta służy kopia `.lbaccounts` tworzona w panelu serwera.

## Diagnostyka i obsługa prywatnych danych

- W ustawieniach konta: historia logowań z ostatnich 30 dni (IP domyślnie ukryte), filtrowanie załączników i podgląd faktycznie zwalnianego miejsca. Import archiwum biblioteki można sprawdzić przed zatwierdzeniem i wylogowaniem.
- Portal ma osobne tryby Logowanie i Rejestracja; wybierz tryb przed wpisaniem nazwy i hasła. Font Inter oraz grafiki są lokalne, bez połączenia z zewnętrznym serwisem.
- Dzisiaj pokazuje jedno najważniejsze działanie, biblioteka ma stałe okładki zestawów i liczniki powtórek. Podgląd importu pokazuje osobno pojęcie i definicję oraz do pięciu par; nie ogranicza to właściwego importu. Wskaźnik oczekiwania pojawia się po 180 ms, a zapis nadal jest potwierdzany przez serwer.
- Kod odzyskiwania znika z ekranu po dwóch minutach; ukrycie kodu nie unieważnia go. Zapisz go poza urządzeniem lub użyj dedykowanego wydruku.
- Diagnostyka bez uruchamiania panelu (Windows): `py -3.12 desktop/launch.py --diagnose`, Linux: `python3 desktop/launch.py --diagnose`. Sprawdza interpreter projektu, Tcl/Tk, SQLCipher i pliki interfejsu. Nie otwiera danych kont.
- Po zmianie źródeł launcher wykrywa nieaktualny frontend. `npm run build` w katalogu `web` buduje do katalogu tymczasowego i podmienia wynik dopiero po sukcesie.
- Panel serwera oferuje próbę połączenia z telefonu (czasowy QR; świadome potwierdzenie), ponawianie nieudanych automatycznych kopii oraz próbne migracje i odczyt bibliotek z kopii w odizolowanym katalogu.

## Testy

```powershell
.\.venv\Scripts\python.exe -m tests.fast_suite
.\.venv\Scripts\python.exe -m tests.check_doc_links
npm.cmd --prefix web test
npm.cmd --prefix web run build
```

Na Linuksie użyj `.venv-linux/bin/python` i `npm`. GitHub Actions uruchamia te sprawdzenia przy każdym PR na Windowsie i Ubuntu. Na każdym PR w zadaniu Windows wykonywany jest także krótki scenariusz Chromium (`--smoke`) z kontrolą widoków 360, 768 i 1280 px. Brak przeglądarki oznacza niepowodzenie środowiska, a nie zaliczony test.

Przed wydaniem uruchom przepływ **Windows and Linux checks** ręcznie lub przez tag. Uruchamia test kont w Chromium i Firefoksie na obu systemach. Lokalnie po zbudowaniu interfejsu podaj `-m tests.stage_62_browser chromium` lub `-m tests.stage_62_browser firefox` do właściwego interpretera. Parametr `--executable` przyjmuje ścieżkę do zainstalowanej przeglądarki. Chromium obejmuje też Chrome i Edge.

Na telefonie w tej samej sieci otwórz kod QR z panelu. Sprawdź rejestrację, import, wpisanie odpowiedzi przy otwartej klawiaturze ekranowej, oddanie testu, ruch w grze, reset i wylogowanie. W raporcie wydania podaj system, przeglądarkę oraz wynik lub powód pominięcia. Raport powinien zawierać osobne wyniki dla przeglądarek, telefonu oraz ewentualnych prób HTTPS, modeli i wydajności.

## Dokumentacja

- [Jak opublikować źródła i gdzie są pliki wydania](docs/github.md)
- [Mapa projektu](docs/project-map.md)
- [Stan projektu, dostępność modułów i archiwum etapów](docs/status.md)
- [Instrukcja uruchomienia na Windowsie](docs/windows-guide.md)

## Licencja

Kod i dokumentacja LernBetter są dostępne na [licencji MIT](LICENSE). Komponenty zewnętrzne zachowują własne licencje.

### Recent workflow improvements

Documents offer in-document search, OCR review confirmation and timestamped audio transcripts. Studio lets users choose cards by section and shows citation verification status. Pairs has an optional explanation practice mode, Gems supports pointer dragging, and Blocks shows the last three placements. Offline packages include a local readiness check, incremental sync and guarded deletion. LAN rooms support optional lobby readiness and explicit retries after connection interruption. A local readiness check is not a guarantee of offline browser support; see existing offline prerequisites.

### Bezpieczne wznawianie pracy

Po utracie potwierdzenia zapisu odpowiedzi użyj „Sprawdź i ponów”. Aplikacja ponawia tę samą operację, zamiast tworzyć kolejną próbę. Przy wylogowaniu zaszyfrowane pakiety offline są domyślnie blokowane i zachowywane. Ich usunięcie to osobna decyzja po potwierdzonym wylogowaniu. Na urządzeniu współdzielonym pamiętaj, że HTTP w LAN nie szyfruje transmisji.

Raport kontroli obszaru S można przygotować przez `python -m tests.area_report --browser`. Wyniki pozostają w ignorowanym katalogu `build/qa/`. Brak przeglądarki lub testu fizycznego jest oznaczany oddzielnie.

Lekcja na dziś: wybierz /learn?tab=lesson, czas i zakres. Podgląd nie tworzy sesji; zmiana materiału wymaga ponownego potwierdzenia. Możesz wznowić lekcję, sprawdzić się po jej zakończeniu albo wrócić do pozostałych kierunków. Lekcje nie zapisują ocen FSRS.
