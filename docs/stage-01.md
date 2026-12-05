# Etap 01 · Rejestr ekranów i próby techniczne

Numery Q i V odpowiadają źródłom w LernBetter_Plan.md. Sposób rozmieszczenia odtworzono na podstawie publicznej analizy z planu. Układ jest własnym projektem w zielonej palecie, z nagłówkami szeryfowymi i panelem pomocniczym po prawej. Zmiana dotyczy rozdziału wizualnego planu. Nazwy i ścieżki nauki pozostają rozpoznawalne.

| Ekran | Potwierdzona funkcja i źródło | Rekonstrukcja układu | Własna decyzja |
|---|---|---|---|
| Główna | Biblioteka i kursy · Q55, V1 | Pulpit i skróty | Kontynuacja i powtórki na dziś na górze |
| Biblioteka | Foldery, tagi i kolekcje · Q42–48 | Podział materiałów i lista | Filtr obok listy, panel kursu po prawej |
| Zestaw | Fiszki i przechodzenie do ćwiczeń · Q4, Q16, Q28 | Karta centralna, akcje nad nią, lista pojęć poniżej | Duży obszar obrotu z widoczną instrukcją |
| Edytor | Karty pojęcie–definicja i import · Q29–37 | Pola stron obok siebie | Na telefonie definicja bezpośrednio pod pojęciem |
| Ucz się | Runda, pytanie i ocena · Q16–17 | Skupienie na pytaniu bez panelu | Tekst oceny obok koloru i jeden punkt skupienia |
| Test | Pytania z zestawu i oddanie · Q28 | Formularz z czytelnym końcem | Planowany autosave i wznowienie |
| Wynik | Ocena i omówienie · Q23, Q28 | Wynik nad szczegółami | Główne działanie prowadzi do powtórki błędów |

**Różnice względem publicznych referencji.** Główna przejmuje skrót do wznowienia nauki z Q55 i stawia go nad powtórkami. Plan nauki i lokalna biblioteka zastępują rekomendacje. Fiszka od razu pokazuje definicję na stronie zestawu, a opis Q4 kieruje najpierw do trybu Flashcards. Obrót i nawigacja między kartami pozostają dostępne. Z zestawu do przykładowego pytania w „Ucz się” prowadzi jedno kliknięcie. Q16 przewiduje dodatkowy wybór celu. W Q28 użytkownik konfiguruje liczbę i typ pytań oraz naciska „Start”. Makieta prowadzi jednym kliknięciem do pytania i pokazuje wynik natychmiast po oddaniu. Własny przycisk pod omówieniem pozwala wrócić do ćwiczenia. Liczby kroków liczone od otwartego zestawu dotyczą makiety i publicznych instrukcji. Układy biblioteki i edytora pozostają rekonstrukcją z planu. Opcje, zapis postępu i wiele typów pytania mają własne etapy produkcyjne.

| Zakres funkcji | Źródła z planu | Etap wdrożenia |
|---|---|---|
| Fundament, LAN, trwałe dane i ustawienia | Q8, Q55, T1, T2 | 02–04 |
| Biblioteka lokalna, edytor, import, eksport, audio i diagramy | Q29–48, Q59 | 05–07 |
| Oceny, fiszki i harmonogram | Q4, Q17–19, Q22, T3 | 08–09 |
| Adaptacja, pisanie, dyktando i test | Q6, Q16, Q21, Q28 | 10–11 |
| Statystyki, plan, serie i trudne terminy | Q7, Q13, Q60–61 | 12 |
| Cztery gry | Q0, Q38, Q40, Q63 | 13 |
| OCR, audio, pomoc AI i materiały generowane | Q15, Q23, Q25–26, Q36–37, Q57, Q64, T4 | 14–16 |
| Pokoje, gospodarze i raporty | Q1, Q3, Q14, Q44, Q49–52 | 17 |
| Nauka poza LAN, dystrybucja, kopie i odbiór | Q8, T1–2 | 18–20 |

## Czy makiety przechodzą odbiór

Chromium Headless Shell 158.0.8127.107 uruchomił pliki lokalne w trybie offline. Wszystkie 21 kombinacji (7 × 390/768/1440 px) wyrenderowało właściwy nagłówek bez przepełnienia poziomego wewnątrz makiety. Przeszły też Enter, Tab, Shift+Tab, obrót fiszki spacją, zmiana fiszki, pusty filtr, blokada pustej odpowiedzi oraz wynik pozytywny i negatywny. Strona nie wykonała żadnego żądania HTTP ani HTTPS. Sprawdzenie obejmuje Chromium na komputerze.

## Komputer i pomiary

Windows 10 Pro 19045 x64, Intel Core i5-4690K (4 wątki logiczne, AVX2), 15,90 GiB RAM. Python 3.12.16 z SQLite 3.53.1 zaliczył próbę FTS5. Weryfikacja przeglądarki działała na Node 26.13.1. Silniki AI i audio uruchomiono bez GPU. Szczyt RAM to szczytowy zestaw roboczy procesu Windows w MiB. Czasy zawierają start procesu, gdy wskazano to w tabeli.

| Próba | Czas | Szczyt RAM | Wynik |
|---|---:|---:|---|
| Piper darkman medium | 20,86 s | 218,2 MiB | 16,95 s audio po uruchomieniu nowego procesu |
| Piper gosia medium | 8,80 s | 219,1 MiB | 17,04 s audio po uruchomieniu nowego procesu |
| whisper.cpp small PL | 69,94 s | 837,1 MiB | 60 s pliku, 24,2% WER |

Próba ASR wykorzystała trzy powtórzenia tej samej syntetycznej wypowiedzi w głosie gosia, rozdzielone pauzami i dopełnione ciszą. Błędy obejmowały m.in. „Gen” → „Den”, „DNA” → „dena” i „genotyp” → „denotyp”. Wynik opisuje cały tor synteza–transkrypcja i wymaga sprawdzenia na naturalnej mowie. Czasy głosów pochodzą z jednego uruchomienia każdego wariantu. Pierwszy proces mógł ponieść większy koszt inicjalizacji systemu. Potwierdzono poprawne pliki WAV obu głosów. Ocena ludzkiego odsłuchu pozostaje otwarta.

Zostawić Whisper jako zadanie w kolejce z postępem i edytowalną transkrypcją. Dla Piper utrzymywać załadowany głos w procesie roboczym i buforować gotowe audio. Produkcyjną jakość zweryfikować dłuższymi próbkami naturalnej mowy.

### Qwen3-4B Q4_K_M

llama.cpp załadował model na CPU z czterema wątkami, kontekstem 4096 i wyłączonym długim rozumowaniem. Od startu procesu do gotowości minęło 36,87 s. Szczyt RAM wyniósł 4811,6 MiB (4,70 GiB). Wiersze poniżej mierzą żądania już po starcie procesu.

| Zadanie | Do pierwszego tekstu | Łącznie | Generowanie | Ocena próbki |
|---|---:|---:|---:|---|
| Wyjaśnienie pojęcia | 10,88 s | 31,44 s | 3,41 tok/s | Poprawnie rozróżnia allel i genotyp. Powtarza treść i popełnia błędy językowe. |
| Pięć fiszek | 8,02 s | 47,00 s | 3,08 tok/s | Pięć poprawnych merytorycznie par. Brakuje żądanego separatora, część pytań wymaga korekty językowej. |
| Ocena parafrazy | 8,84 s | 18,00 s | 4,04 tok/s | Poprawne „TAK” z uzasadnieniem zgodnym z materiałem. |

W etapie 15 uruchamiać model raz dla serii żądań. Przyjąć jedno aktywne zadanie z kolejką, zwracać status od razu i przesyłać tekst wyjaśnienia strumieniowo. Dla kart sprawdzać format i liczbę par przed pokazaniem edytowalnego podglądu. Szybka reguła tekstowa ma pierwszeństwo przy ocenianiu. Te decyzje wynikają z czasu oczekiwania od 18 do 47 s na gotowy wynik. Pomiar obejmuje jedną próbkę na zadanie i model tekstowy. Próba modelu obrazu i projektora pozostaje otwarta.

## Próba HTTPS

Zaliczone na komputerze · tymczasowy CA i certyfikat serwera z adresem IP w SAN, weryfikacja łańcucha przez klienta Python, odpowiedzi HTTP 200 dla strony diagnostycznej, HTML, CSS i JS. Klient zaufał CA tylko w ramach próby. Nie modyfikowano magazynu zaufania ani zapory.

Do fizycznej próby służy tryb `--lan` skryptu HTTPS. Na telefonie w tej samej prywatnej sieci trzeba przenieść publiczny plik `trial-ca.cer`, sprawdzić jego SHA-256, ręcznie zaufać CA, otworzyć podany adres i sprawdzić mikrofon oraz pamięć po odświeżeniu. Potem powtórzyć przy odłączonym WAN i wciąż działającym Wi‑Fi. Zapisać model telefonu, wersję systemu i przeglądarki, a po teście usunąć zaufanie i zatrzymać skrypt. Prywatny klucz pozostaje w katalogu tymczasowym komputera. Serwer udostępnia wyłącznie statyczne makiety i stronę próby.

## Powtórzenie prób

Z katalogu projektu. W próbie przeglądarki na tym komputerze dodatkowe flagi uruchomiły Chromium po błędzie osobnego procesu GPU.

```powershell
node tests/stage-01-browser.mjs <ścieżka-do-chrome.exe> --disable-software-rasterizer --in-process-gpu --single-process
python -X utf8 tests/stage_01_benchmark.py <katalog-zasobów> <katalog-wyników> audio
python -X utf8 tests/stage_01_benchmark.py <katalog-zasobów> <katalog-wyników> text
python -X utf8 tests/stage_01_https.py
python -X utf8 tests/stage_01_https.py --lan <adres-IPv4-komputera>
```

Skrypt pomiarowy oczekuje w katalogu zasobów rozpakowanych archiwów w folderach `llama` i `whisper`, zainstalowanych pakietów Piper w folderze `piper` oraz plików GGUF, BIN, ONNX i ONNX.JSON obok folderów. Próba certyfikatu używa `cryptography`. Pakiety, rewizje i skróty są w [rejestrze zasobów](stage-01-assets.md).
