# Etap 18 · Nauka poza LAN

Na zaufanym urządzeniu z prawem edycji otwórz **Offline**, wybierz materiał i kliknij **Pobierz na urządzenie**. Lista pokazuje rozmiar, stan pobrania, liczbę zdarzeń i ostatnią synchronizację. Przed rozłączeniem otwórz pobrany materiał. Pamięć przeglądarki może zostać wyczyszczona. Cofnięcie dostępu blokuje synchronizację odłączonej kopii.

Pobrane fiszki, powtórki FSRS, pytania, dyktanda z pobranym audio, gry, czytanie i szkice działają lokalnie. Pokoje, AI i egzaminy nadzorowane korzystają z lokalnego serwera. Po powrocie do LAN użyj **Synchronizuj**. Przy kolizji powtórek wskaż ocenę do harmonogramu. Obie próby pozostają w historii. Szkic i odpowiedzi związane ze zmienioną wersją materiału zachowują własne dane.

## Punkt kontrolny

Migracja `0014_offline` zapisana. Testy serwera potwierdziły zachowanie dokładnie 30 prób po powtórzeniu partii, ograniczenie pobierania do zaufanych urządzeń właściciela, rezerwacje FSRS, konflikty i zmianę generacji po odtworzeniu. Łącznie 13 testów zakończyło się pomyślnie.

Po pobraniu zestawu zamknięto Chromium. Przeglądarkę uruchomiono ponownie z tym samym profilem w symulowanym trybie bez sieci. Zapisała 30 odpowiedzi w IndexedDB i po odzyskaniu połączenia wykonała dwie synchronizacje. Kolejka była pusta.

Porównano 1024 przejścia harmonogramu oraz 18 odpowiedzi z regułami serwera. Poprawiono obliczenia ocen liczbowych na granicy tolerancji i wznowienie nauki po kilku dniach przerwy.
