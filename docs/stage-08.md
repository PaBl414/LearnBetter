# Etap 08 · Wspólny silnik pytań i ocen

Na stronie zestawu wybierz **Ćwicz pytania** albo wejdź w **Ćwiczenia** z menu. Ustaw zakres, typ i kierunek, pokaż podgląd i rozpocznij. Filtry działają łącznie. Gdy zabraknie fiszek lub bodźców, podgląd wskazuje zmianę filtra, liczby pytań albo typu. Jedna fiszka bez własnych dystraktorów nie otrzyma sztucznego pytania wyboru.

Dostępne są wybór pojedynczy i wielokrotny, prawda/fałsz, dopasowanie, odpowiedź pisemna, luki, liczby, wzory, rozpoznanie obrazu, wybór obrazu, wskazanie obszaru, dyktando i odpowiedź otwarta. Dyktando wybiera dostępne nagrania z kart. Obraz i diagram muszą mieć zapisany załącznik. Ćwiczenie z obszarami pozwala klikać na diagram lub używać numerowanych przycisków.

## Ustawienia autora

W edytorze rozwiń **Ocenianie pojęcia** lub **Ocenianie definicji**. Można tam wprowadzić aliasy, wymagane odpowiedzi i ich kolejność, dopuścić wybór pełnego zestawu odpowiedzi, wpisać liczbę, jednostkę i tolerancję, oznaczyć wzór, luki i kryteria. W tolerancji względnej wpisana wartość 0,01 oznacza 1%. Przy lukach wpisz `{{1}}`, `{{2}}` itd. w miejsce pustych pól. Zapis kryterium to `punkty | treść`.

Silnik zachowuje oryginalną odpowiedź i wersję reguły. Po ocenie pokazuje wzorzec, różnice i wyjaśnienie. W ćwiczeniu można zmienić werdykt lub zaznaczyć spełnione kryteria. Zmiana zapisuje historię korekty i aktualizuje punktację, serię, zbiorczy postęp i kolejkę powtórek. Alias zapisuje się osobną akcją dostępną z uprawnieniami edycji. W zadaniu ocenianym wynik pojawia się po zakończeniu, a do korekty potrzebne są uprawnienia edycji.

## Stan wdrożenia

- Silnik używa deterministycznych reguł i zamrożonego klucza. Odpowiedź w trybie znaczeniowym spoza klucza i aliasów może wymagać ręcznej decyzji. Model semantyczny przewidziano na etap 15.
- Grupy wiedzy korzystają z zapisanych ocen dla bieżącej wersji fiszki. Szczegółową logikę opanowania rozwiną etapy 10 i 12.
- Schemat `0005_assessment` dodaje historię korekt. Przy pierwszym starcie aplikacja tworzy kopię bazy poprzedniej wersji.
- Testy obejmują różnice w zapisie `CO/Co`, `−2/2`, negację, polskie znaki, przecinek dziesiętny, równoważne etykiety, brak audio, obrazy, puste odpowiedzi i odtworzenie wyniku. Próba w Chromium przez HTTPS potwierdziła podgląd, zapis, informację zwrotną, korektę i układ 320 px. Test fizycznego telefonu pozostaje otwarty.
