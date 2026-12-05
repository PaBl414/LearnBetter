# Etapy 03 i 04 · Dane, kopie i interfejs

## Uruchomienie

Rozpakuj nową paczkę. Jeżeli aktualizujesz etap 02, zatrzymaj poprzedni panel Windows. Uruchom ponownie instalator, aby dołączyć nowe zależności.

```powershell
.\packaging\setup.ps1
.\packaging\start.ps1
```

Paczka zawiera zbudowany frontend i lokalne pakiety Pythona. Node.js jest potrzebny podczas przebudowy ze źródeł, a sam serwer korzysta z przygotowanych plików. Dotychczasowy katalog danych i parowanie z etapu 02 pozostają w użyciu. Bibliotekę tworzy osobny plik `library.sqlite3`.

## Baza i kopia

- SQLite działa z WAL, `synchronous=FULL` i kluczami obcymi. Wersje schematu prowadzi Alembic. Dla istniejącej bazy przed migracją powstaje kopia w folderze `backups` katalogu danych.
- Treść, aktualizacja stanu sesji, liczniki prób i potwierdzenie polecenia zapisują się w jednej transakcji. Przy ponowieniu tego samego polecenia serwer odtwarza poprzedni wynik. Ponowne użycie identyfikatora ze zmienioną treścią zwraca konflikt.
- Magazyn przypisuje plikom SHA-256. Kopia zawiera migawkę SQLite oraz wyłącznie powiązane z nią pliki. Weryfikacja obejmuje schemat, integralność, klucze obce, rozmiary i skróty. W tym przyroście nie ma publicznego wgrywania mediów.
- W panelu Windows kliknij **Utwórz kopię** lub **Odtwórz do nowego folderu**. Odtworzenie weryfikuje pliki przed publikacją nowego katalogu. Kopia biblioteki pomija klucz CA, certyfikaty i zgody urządzeń. Odtworzoną bibliotekę można uruchomić przez `.\packaging\start.ps1 -DataDir 'ścieżka-do-odtworzonego-folderu'`. Urządzenia trzeba sparować z nową instalacją.

## Korzystanie z interfejsu

Na głównej wybierz **Dodaj przykładowy zestaw**, potem otwórz go w bibliotece. Fiszkę obraca kliknięcie, spacja lub Enter. Strzałki przy aktywnej karcie zmieniają fiszkę. Wyszukiwarka przyrostu filtruje tytuły już zapisanych zestawów. Pełne wyszukiwanie, foldery i edytor są w następnych etapach.

W **Ustawieniach** wybierz zakres globalny lub bieżące urządzenie. Motyw jasny, ciemny lub systemowy i język PL/EN są globalne. Własne ustawienia dostępności urządzenia mają pierwszeństwo. Podczas konfliktu aplikacja zachowuje szkic i pozwala ponowić zapis po odświeżeniu wersji. Nieaktywna jeszcze synteza głosu odczyta zapisane preferencje, gdy powstanie funkcjonalność audio.

Powiadomienia pokazują utworzenie przykładowego zestawu i kopii. Stan przeczytania jest osobny dla każdego urządzenia. Po utracie WSS aplikacja pokazuje stan połączenia i ponawia połączenie. Po wznowieniu odświeża dane serwera.

## Testy i ograniczenia

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p 'stage_0[23]_*.py' -v
npm --prefix web ci
npm --prefix web run build
```

Dziewięć testów integracyjnych obejmuje między innymi nagłe zakończenie procesu podczas zapisu i migracji, spójność kopii przy otwartej transakcji, odrzucenie uszkodzonej kopii oraz ponowienie zapisu tej samej próby. Drugi sparowany klient otrzymał motyw przez WSS, a ustawienie wielkości tekstu jednego urządzenia pozostało lokalne. W Chromium sprawdzono przejście klawiaturą do zestawu, obrót fiszki, zapis motywu oraz ekrany o szerokości 320 px przy ustawieniu tekstu 200%.

Serwer sprawdzono na koncie testowym Windows z kluczem CA podstawionym wyłącznie w próbie. Pełny odbiór natywnego okna z DPAPI na koncie właściciela i próba na fizycznym telefonie z odłączonym internetem pozostają otwarte po etapie 02.
