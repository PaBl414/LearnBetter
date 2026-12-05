# Etap 20 · Odbiór końcowy LernBetter

Stan z 5 grudnia 2026 r. Wersja do odbioru to **1.0.0-rc.1**. Ostateczne wydanie 1.0 pozostaje wstrzymane do zamknięcia kryteriów z planu. Paczka do lokalnej ewaluacji zawiera instalator i wersję przenośną Windows x64, Python, interfejs, narzędzia OCR, modele i głosy.

## Zmiany po odbiorze

- Pierwsze parowanie wymaga czterech statycznych plików. Włączono je do podpisanego wydania i dodano do obowiązkowego zestawu weryfikowanego przez instalator.
- Migracja `0016_catalog_search` indeksuje znormalizowane treści kart i dokumentów. Wstępna próba wyszukiwania bez indeksu przekroczyła 3 s. Po zmianie powtórzono serię na tej samej wielkości biblioteki.
- Proces modelu działa z niższym priorytetem Windows, maksymalnie na czterech wątkach i z monitorowanym limitem pamięci. Przekroczenie limitu kończy zadanie i zwalnia proces.

## Odbiór i wymagane próby

| Obszar | Wynik |
|---|---|
| Bez internetu | Podpisany ZIP uruchomiono z dołączonego Pythona w czystym katalogu. Świeży profil Chromium przeszedł parowanie i otworzył 13 ekranów bez żądań HTTP lub HTTPS poza adresem LernBetter. Próbę pełnych funkcji z fizycznie odłączonym WAN wykonuje się na routerze testowym. |
| Siedem ekranów | Chromium sprawdziło siedem ekranów z planu i sześć dodatkowych w trzech szerokościach 390, 640 i 1440 px, łącznie 39 widoków. Konfiguracja egzaminu ma podgląd przed startem, a konfiguracja nauki ma wybór zakresu i trybu. Te kroki różnią się od skróconej ścieżki makiety. |
| Dostępność | W próbie Chromium nie wystąpiło poziome przepełnienie strony. Sprawdzono klawisz Tab. Powiększono pola wyboru i przyciski formatowania. W ostatnim pomiarze część kontrolek zestawu i edytora nadal miała wysokość 24 px. Odbiór na telefonach, w Edge i Firefox oraz z czytnikiem ekranu pozostaje otwarty. |
| Wydajność | 100 tys. kart, 1000 zestawów, 1 mln prób, pięć klientów HTTPS na jednym komputerze, 200 mierzonych operacji każdego typu. W pierwszej poprawnej serii p95 wyniósł 61,76 ms dla wyszukiwania, 73,52 ms dla przyjęcia odpowiedzi i 39,78 ms dla otwarcia zestawu. Pomiary łącza LAN są otwarte. |
| Obciążenie AI | Pięciu klientów potwierdziło 200 odpowiedzi podczas pracy Qwen3-4B. p95 wyniósł 93,67 ms przy limicie 500 ms. Start rozgrzanego modelu trwał 4,12 s, a generowanie odpowiedzi z cytowanym źródłem 32,75 s. |
| Trwałość | Potwierdzony zapis katalogu przetrwał wymuszone zakończenie procesu i odtworzenie kopii. SQLite `SQLITE_FULL` nie pozostawił częściowego zapisu ani wpisu operacji. Fizyczne rozłączenie Wi-Fi jest otwarte. |
| Prywatność | Funkcje dostępu dla gości, zakres odpowiedzi i odwołanie sesji mają testy integracyjne. Rzeczywiste parowanie z Windows DPAPI pozostaje otwarte, ponieważ testowy profil Windows zwraca przy DPAPI błąd `WinError 2`. |
| Jakość nauki | Wszystkie 77 testów Pytest przeszło, w tym testy HTTPS. Zestaw obejmuje pytania PL/EN, diagramy, formuły, liczbowe progi tolerancji, korekty, losowanie, historię i powtórki FSRS. Osobny test porównuje reguły TypeScript i Python. |
| Stabilność | Krótka próba 68,5 s z 20 symulowanymi uczestnikami, 480 poprawnie zapisanymi odpowiedziami, importem i kopiami w tle. RSS od 56,0 do 56,8 MiB. Próba ośmiogodzinna jest otwarta. |

Rozbieżność opisów licencji modelu obrazowego blokuje publiczną dystrybucję pełnej paczki. Szczegóły i odnośniki źródłowe są w [wykazie komponentów](components.md).

## Powtórzenie odbioru

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'stage_*.py'
.\.venv\Scripts\python.exe -m tests.stage_20_benchmark --ai
.\.venv\Scripts\python.exe -m tests.stage_20_room_run --seconds 28800
.\.venv\Scripts\python.exe -m tests.stage_20_browser C:\sciezka\chrome-headless-shell.exe
```

[Instrukcja Windows](windows-guide.md) · [Mapa projektu](project-map.md) · [Komponenty](components.md)
