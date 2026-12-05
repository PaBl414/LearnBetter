# Etapy 15 i 16 · Asystent i pracownia

## Uruchomienie na Windowsie

Rozpakuj pełną paczkę offline. Jeśli masz paczkę aktualizacji bez wag, rozpakuj ją na kopię etapu 14 i przygotuj wagi poleceniem `python packaging/fetch_ai_models.py` na komputerze z internetem. Potem można przenieść całość na nośniku i uruchamiać bez internetu. Polecenie z opcją `--check` sprawdza SHA-256 lokalnych plików.

Przy istniejącym środowisku Python 3.12 x64 z Tcl/Tk, w katalogu LernBetter uruchom:

```powershell
.\.venv\Scripts\python.exe -m pip install --no-index --require-hashes --find-links packaging\wheelhouse -r packaging\requirements-win.lock
.\.venv\Scripts\python.exe -X utf8 -m desktop.panel
```

W świeżej kopii utwórz najpierw `.venv` przez `py -3.12 -m venv .venv` albo pełną ścieżkę do zainstalowanego interpretera. Zachowaj katalog danych. Schemat `0012_studio` aktualizuje bazę przy następnym starcie.

## Asystent

Wejdź w **Asystent** lub otwórz go z zestawu, dokumentu, opracowania albo wyniku. Domyślna odpowiedź opiera się na zaznaczonych materiałach. Włączenie całej biblioteki i odpowiedzi spoza materiału jest osobne. Z odpowiedzi można przygotować edytowalne fiszki. Historia i szkice pracowni są przypisane do sparowanego urządzenia.

Silnik tekstowy to Qwen3 4B na CPU. Analiza obrazu ze skanu albo wybranej strony PDF korzysta z osobnego Qwen2.5-VL. Wyszukiwanie łączy ranking słów i wektory E5. Czas zadania zależy od długości źródła i CPU. Zadanie można przerwać w interfejsie.

Ocena znaczenia wymaga potwierdzenia. Na zbiorze 200 polskich odpowiedzi kandydat automatycznego zaliczania z progiem 0,94 zaliczył 7 ze 100 poprawnych parafraz i 6 ze 100 błędnych odpowiedzi. Reguły wykluczyły krytyczne rozbieżności liczb, jednostek i negacji. Wynik nie spełnia progów planu.

## Pracownia

- **Opracowanie.** Wygeneruj szkic ze źródła. Popraw konspekt, streszczenie i materiały sekcji. Propozycję ponownego wygenerowania sekcji porównasz z zapisaną wersją przed zastosowaniem.
- **Egzamin próbny.** Wybierz temat, typy zadań, poziom, liczbę pytań i czas. Przejrzyj klucz, popraw lub wycofaj pytania, a potem uruchom arkusz. Po oddaniu można zgłosić pytanie. Wykluczenie przez edytora zmienia wynik i liczbę możliwych punktów.
- **Podcast.** Wybierz docelowe 5, 10 lub 20 minut. Pracownia dobiera długość tekstu i dopasowuje tempo, jeśli naturalna długość wynosi od 80% do 130% celu. Popraw szkic dialogu i zleć nagranie. Dwa polskie głosy Piper tworzą plik WAV z synchronizacją wypowiedzi. Nagranie spoza tego zakresu zachowuje naturalne tempo i rzeczywistą długość. Odtwarzacz zapamiętuje miejsce w przeglądarce.
- **Rozwiązania.** Przeszukuj katalog według przedmiotu, książki, rozdziału, zadania, ISBN lub strony. Pakiet startowy obejmuje 30 autorskich zadań z matematyki, języka polskiego i historii. Własne rozwiązanie można wpisać, wczytać z JSON lub przygotować jako szkic ze źródła. [Kontrola redakcyjna 50 pytań](stage-16-question-review.md).

Materiały po zmianie źródła pokazują oznaczenie możliwej nieaktualności. Wygenerowaną treść przejrzyj przed użyciem w egzaminie.
