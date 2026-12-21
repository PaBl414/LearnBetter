# Stan projektu

Domyślne wydanie używa kont i lokalnego adresu HTTP. Instrukcje uruchomienia na Windowsie i Linuksie są w [README](../README.md). Listę planowanych zmian i stan ich realizacji zawiera [plan ulepszeń](plan-ulepszen-sol-6.2.md).

| Funkcja | Konta HTTP | Starszy tryb HTTPS |
|---|---|---|
| Biblioteka, edytor, fiszki, nauka, egzaminy, postępy i gry | Dostępne | Dostępne |
| Prywatna biblioteka SQLCipher, limit konta, sesje i kopie `.lbaccounts` | Dostępne | — |
| Przejęcie ćwiczenia między urządzeniami jednego konta | Dostępne | — |
| Role sparowanych urządzeń i wspólna biblioteka | — | Dostępne |
| Dokumenty, OCR i notatki audio | Prywatne TXT, Markdown, PDF, obrazy i audio. OCR i transkrypcja używają lokalnych pakietów | Dostępne, również DOCX i PPTX |
| Asystent i pracownia | Prywatne zadania i szkice. Asystent weryfikuje dosłowne cytaty ze wskazanych źródeł | Dostępne z lokalnymi modelami |
| Pokoje i grupy | Konta, pseudonimy i zatwierdzenie przez gospodarza. Raport od pięciu uczestników, którzy wyrazili zgodę i odpowiedzieli | Dostępne z parowaniem urządzeń |
| Nauka offline z pakietami PWA | Zaszyfrowane pakiety z osobnym hasłem w bezpiecznym kontekście z Service Worker i Web Crypto | Dostępna w bezpiecznym kontekście z Service Worker |

## Weryfikacja obszaru 6

| Próba | Wynik |
|---|---|
| Izolacja kont | Drugie konto nie pobiera cudzych dokumentów ani pakietów. Uczestnik pokoju traci dostęp do mediów po usunięciu |
| Pokoje i grupy | Raport pojawia się po pięciu zgodach i odpowiedziach. Po cofnięciu zgody wynik jest ponownie liczony |
| Offline w Firefoksie na Windowsie | Pakiet zapisano w postaci zaszyfrowanej. Po zatrzymaniu serwera aplikacja otwierała go wyłącznie po podaniu hasła |
| Audio na Windowsie | Lokalny Whisper odczytał nagranie testowe z zakresem czasu. Ponawianie wysyłki i OCR sprawdzono w testach modułów |
| Odbiór sprzętowy | Do sprawdzenia pozostają fizyczny mikrofon, drugi komputer w LAN i Linux. Reguły asystenta dla kont sprawdzono na odpowiedziach testowych |

## Weryfikacja obszaru 8

| Próba | Wynik |
|---|---|
| Windows 10, Firefox i Edge (Chromium) | Przeszła ścieżka HTTP od rejestracji, przez import, naukę, egzamin, ruch w grze i reset, po wylogowanie |
| Szybkie testy na Windowsie | 96 testów Pythona i 5 testów JavaScriptu zaliczonych, 2 testy uprawnień plików pominięte do uruchomienia na Linuksie |
| Kompilacja i dokumentacja | Zbudowano interfejs i sprawdzono lokalne odnośniki w 28 plikach Markdown |
| Ubuntu i fizyczny telefon | Odbiór pozostaje do wykonania. Workflow przedwydaniowy obejmuje obie przeglądarki na Ubuntu, a kroki dla telefonu opisuje [README](../README.md#testy) |
| Starsze HTTPS, lokalne modele, pomiary wydajności | Poza zakresem tej próby |

Próba Chromium na Windowsie korzysta w skrypcie testowym z selektorowej pętli zdarzeń. Pozwala to domknąć serwer testowy po nagłym odłączeniu przeglądarki w trybie bez okna.

## Archiwum etapów 01–20

Poniższe raporty opisują stan w chwili zakończenia danego etapu. Instrukcje dotyczące certyfikatu, parowania i starszych skryptów odnoszą się do ówczesnego wydania.

**Etap 01 · Odbiór lokalny Windows.** Siedem makiet, 21 kombinacji rozmiaru, rejestr wymagań i raport sprzętowy są dostępne w projekcie. Pełny odbiór etapu pozostaje otwarty do czasu próby na telefonie.

| Warunek | Stan |
|---|---|
| Główna, biblioteka, zestaw, edytor, nauka, test i wynik przy 390, 768 i 1440 px | 21 z 21 w Chromium |
| Powiązanie wymagań z publicznymi źródłami i opis różnic | [Rejestr i raport z prób](stage-01.md) |
| Wybrane ścieżki klawiaturą, fiszki, filtr i ocena testu | Zaliczone w Chromium |
| Lokalny model tekstowy, transkrypcja i dwa głosy PL na CPU | Wyniki w raporcie |
| HTTPS, certyfikat, mikrofon, pamięć i działanie bez WAN | TLS sprawdzony na komputerze. Makiety uruchomione w trybie offline Chromium. Telefon, mikrofon oraz fizyczna próba bez WAN w toku odbioru. |
| Wersje i licencje zasobów | [Przypięte wersje i SHA-256 dla prób](stage-01-assets.md). Warunki redystrybucji obu głosów oraz pozostałe zasoby instalatora wymagają dalszej weryfikacji. |

**Dane projektu.** Prototyp korzysta z przykładowego zestawu przechowywanego w pamięci strony. Sondy zapisują pliki pomiarowe poza aplikacją. Brak trwałej migracji danych.

## Etap 02 · Przyrost serwera

| Obszar | Stan |
|---|---|
| HTTPS, statyczny interfejs, parowanie i dwa poziomy dostępu | Testy integracyjne zaliczone na Windows |
| Odczyt prywatnego adresu i ponowne wystawienie certyfikatu po zmianie adresu | Przejście z loopback na prywatny IPv4 sprawdzone z tego komputera |
| Zamknięcie aktywnego WSS po cofnięciu zgody | Zaliczone, limit testu poniżej 2 s |
| Instalacja bez repozytorium PyPI | Przypięte paczki lokalne z SHA-256 |
| Natywny panel i klucz DPAPI | Kod gotowy. Błędy Tcl/Tk i DPAPI na koncie piaskownicy ograniczyły test przyrostu |
| Telefon i komputer w LAN bez WAN | Do fizycznego sprawdzenia. Ustawienia zaufania i zapora wymagają ręcznej decyzji |

**Dane.** Ten etap używa osobnej bazy operacyjnej `access.sqlite3` dla CA i sparowanych urządzeń. Baza materiałów i jej migracje wejdą w etapie 03. Pierwszy krok po odbiorze to schemat danych biblioteki i migracja początkowa. Szczegóły w [instrukcji etapu 02](stage-02.md).

## Etapy 03 i 04 · Dane i interfejs

| Obszar | Stan |
|---|---|
| SQLite i wersjonowane migracje | Rejestr operacji, transakcje, klucze obce, FTS i magazyn SHA-256 |
| Kopie i odtworzenie | SQLite Backup API, manifest mediów i weryfikacja przed odtworzeniem w nowym katalogu |
| Interfejs | Responsywna rama React, widok zestawu, motywy, PL/EN i powiadomienia |
| Ustawienia | Globalne oraz lokalne preferencje dostępności, zapis z kontrolą wersji |

**Dane.** Dodano osobną bibliotekę `library.sqlite3`. Istniejący `access.sqlite3` nadal zawiera parowanie i dane CA. Schemat biblioteki ma rewizję `0002_interface`.

**Pierwszy krok etapu 05.** Rozszerzyć działającą bibliotekę o operacje na zestawach, folderach, kursach i tagach. Szczegóły uruchomienia i weryfikacji są w [instrukcji etapów 03 i 04](stage-03-04.md).

## Etap 05 · Biblioteka

Wdrożono tworzenie zestawów, kolekcje, filtry, wyszukiwanie z odnośnikami do treści, kosz, kopiowanie i łączenie oraz sesję fiszek z oryginalnymi identyfikatorami kart. Schemat `0003_catalog` dodaje język zestawu, archiwizację, przypinanie i gwiazdki. Migracja tworzy kopię poprzedniej bazy.
Instrukcja i odbiór są w [opisie etapu 05](stage-05.md). Następny etap to edytor, import i eksport.

## Etapy 06 i 07 · Edytor i multimedia

Dodano autosave, rozwiązywanie konfliktów, import, eksport, wydruk A4 oraz obraz, audio i diagramy. Schemat `0004_editor_media` pozwala zachować niepełne karty poza sesjami wraz z lokalnymi i serwerowymi szkicami. [Instrukcje etapów 06–07](stage-06-07.md). Następny etap to wspólny silnik pytań i ocen.

## Etap 08 · Pytania i ocenianie

Dodano podgląd i sesje ćwiczeń, reguły oceniania, metadane autora, zapisaną historię prób i korekt oraz kolejkę błędów. Schemat `0005_assessment` zachowuje historię zmiany ocen. [Instrukcja etap 08](stage-08.md). Następny etap to fiszki i rozłożone w czasie powtórki.

## Etap 09 – Fiszki i powtórki

Dodano przeglądanie, sortowanie i kolejkę powtórek FSRS. Schemat `0006_flashcards` przechowuje stan odtwarzacza, samoocenę, terminy i historię ocen. [Instrukcja etapu 09](stage-09.md). Następny etap to tryby nauki.

## Etap 10 · Ucz się, pisanie i dyktando

Dodano adaptacyjne rundy, pisanie, dyktando z nagraniem lub syntezą i wznawianie sesji. Proces zapisu korzysta z istniejących tabel sesji, prób i korekt. [Instrukcja etapu 10](stage-10.md). Następny etap to test z zestawu.

## Etap 11 · Test z zestawu

Dodano arkusze z ustalonym kluczem, autosave, przejęcie podejścia, test na czas, historię wyników, korektę, wydruk i trening błędów. Schemat `0007_exams` przechowuje potwierdzone odpowiedzi, termin i spóźnione szkice. [Instrukcja etapu 11](stage-11.md). Następny etap to postępy, cele i przypomnienia.

## Etap 12 · Postępy, cele i przypomnienia

Dodano postępy wyliczane z prób, kalendarz aktywności, cele do sprawdzianu, CSV i ICS, przypomnienia oraz Pomodoro. Schemat `0008_progress` zapisuje cele, aktywność i granice resetu. [Instrukcja etapu 12](stage-12.md). Następny etap to cztery gry indywidualne.

## Etap 13 · Cztery gry indywidualne

Dodano Pary, Orbity, Klocki i Klejnoty z zapisem planszy, samouczkiem, pauzą, rekordami i przeglądem błędów. Schemat `0009_games` zapisuje rekordy według wersji zestawu i konfiguracji gry. [Instrukcja etapu 13](stage-13.md). Następny etap to dokumenty, skany i notatki audio.

## Etap 14A · Import dokumentów i fiszki

Dodano lokalny import TXT, Markdown, PDF, DOCX i PPTX. Kolejka przechowuje oryginały, wznawia PDF i PPTX od kolejnej jednostki i pozwala poprawić oraz opublikować tekst lub wykorzystać go w fiszkach. Schemat `0010_documents` zapisuje stan importu i pochodzenie kart. [Instrukcja etapu 14A](stage-14a.md).

## Etap 14B · Skany i notatki audio

Zakończono etap 14. Tesseract odczytuje obrazy i skanowane strony PDF. Odczyt można powtórzyć dla wybranej strony po obrocie i przycięciu. Notatki z plików lub mikrofonu przetwarza lokalny whisper.cpp. Schemat `0011_document_media` przechowuje parametry OCR i potwierdzone partie nagrań. [Instrukcja etapu 14B](stage-14b.md).

## Etapy 15 i 16 · Asystent i pracownia

Dodano lokalne modele tekstowe i obrazowe, wyszukiwanie znaczeniowe i odpowiedzi z cytatami, historię rozmów oraz propozycje oceny do zatwierdzenia. Pracownia obejmuje opracowania, banki egzaminacyjne, podcasty i katalog rozwiązań. Schemat `0012_studio` przechowuje szkice, nagrania i zgłoszenia pytań. [Instrukcja etapów 15 i 16](stage-15-16.md).

### Punkt wznowienia

- Etapy 15 i 16 są wdrożone. Modele tekstowy i obrazowy oraz wyszukiwanie E5 sprawdzono na lokalnych wagach. Z jednego dokumentu utworzono wszystkie cztery materiały, a podcast zapisano i odczytano po ponownym otwarciu bazy.
- Automatyczne zaliczanie parafraz pozostaje wyłączone. Zbiór 200 odpowiedzi PL wykazał 7 zaliczonych poprawnych parafraz i 6 błędnych zaliczeń przy progu 0,94. Ocena znaczenia wymaga potwierdzenia.
- Pełny zestaw 66 testów zakończył się pomyślnie. Kontrola pakietów potwierdziła zgodność aktualizacji z pełną wersją offline, skróty 42 pakietów Pythona i obecność pięciu plików modeli.
- Próba z rzeczywistym modelem i Piperem utworzyła podcast, który odczytano po ponownym otwarciu bazy. Jego naturalna długość wyniosła 6:17 dla celu 5 minut i ujawniła zbyt wąski zakres dopasowania tempa. Zakres poszerzono. Test PCM odtwarza zmierzoną długość i sprawdza tempo oraz synchronizację. Tryby 5, 10 i 20 minut sprawdzono na próbkach PCM.
- Aktualizacja jest w `LernBetter_Etapy_15_16_aktualizacja.zip`. Pełna lokalna paczka z modelami to `LernBetter_Etapy_15_16_offline.zip`.

## Etap 17 · Wspólna nauka

Zapisano punkt kontrolny etapu 17 po wdrożeniu pokojów, grup i raportów. Migracja `0013_rooms` przechowuje stan rozgrywek, uprawnienia gości i ich odpowiedzi oddzielnie od wyników właściciela. Testy czterech symulowanych uczestników potwierdziły jedno rozstrzygnięcie przy równoczesnych ruchach, wznowienie po rozłączeniu i izolację odpowiedzi. Osobna próba sprawdziła przeniesienie profilu, współtworzenie i wygaśnięcie zaproszenia. [Etap 17](stage-17.md)

## Etap 18 · Nauka poza LAN

Zapisano punkt kontrolny etapu 18. Pakiety PWA przechowują materiał, media i zdarzenia w IndexedDB. Migracja `0014_offline` dodaje rezerwacje dnia, rozliczanie zdarzeń i zapis konfliktów FSRS. Testy serwera potwierdziły 30 prób bez duplikatów po ponowieniu synchronizacji. [Etap 18](stage-18.md)

## Etap 19 · Kopie, utrzymanie i dystrybucja

Zapisano punkt kontrolny etapu 19. Panel automatyzuje kopie i retencję, obsługuje drugi nośnik, szyfrowanie i przywracanie danych. Wydanie Windows x64 zawiera tryb przenośny i instalator oraz podpisy umożliwiające sprawdzanie lokalnych aktualizacji. [Etap 19](stage-19.md)

Migracja `0015_group_members` rozszerza raporty grup o stały profil uczestnika między zadaniami. Następny etap planu to 20, czyli odbiór końcowy i wydanie 1.0.

Sprawdzono czystą instalację w osobnym katalogu, odtwarzanie zaszyfrowanej kopii z dołączonego środowiska oraz zawartość modeli. W profilu testowym Windows wywołanie DPAPI zwraca błąd, więc próby HTTPS używały testowych kluczy. Odbiór z rzeczywistym parowaniem na odrębnym komputerze pozostaje do etapu 20.

Pełny zestaw 75 testów przeszedł pomyślnie. Zweryfikowano blokadę uszkodzonej kopii i aktualizacji, odtwarzanie, zachowanie danych po błędzie migracji oraz wycofanie wydania. Pełny pakiet `LernBetter_Etapy_17_19_Windows_x64.zip` ma ok. 6,25 GB.

## Etap 20 · Odbiór końcowy

Przygotowano podpisaną wersję do odbioru 1.0.0-rc.1. Naprawiono brak stron pierwszego parowania w dystrybucji i dodano indeks wyszukiwania katalogu. Przeszło 77 testów oraz pomiar pod obciążeniem rzeczywistego modelu. Ostateczne wydanie jest wstrzymane do odbioru sprzętowego, sprawdzenia dostępności i stabilności oraz wyjaśnienia warunków redystrybucji modelu obrazowego. [Raport odbioru](stage-20.md)
