"""Original Polish practice problems with checked worked answers."""

PACK = {
    "Matematyka": [
        ("Równania", "Rozwiąż 4x − 7 = 13.", "Dodaj 7 do obu stron.", "4x = 20, czyli x = 5. Sprawdzenie: 20 − 7 = 13.", "Rozwiąż 6x − 5 = 25."),
        ("Równania", "Rozwiąż x/3 + 4 = 9.", "Odejmij 4, potem pomnóż przez 3.", "x/3 = 5, więc x = 15.", "Rozwiąż x/4 + 8 = 14."),
        ("Procenty", "Kurtkę za 240 zł przeceniono o 15%. Ile kosztuje po przecenie?", "Cena końcowa to 85% ceny początkowej.", "240 × 0,85 = 204 zł.", "Obniż cenę 180 zł o 25%."),
        ("Procenty", "Po podwyżce o 20% cena wynosi 90 zł. Ile wynosiła wcześniej?", "90 zł odpowiada 120% ceny wyjściowej.", "90 ÷ 1,20 = 75 zł.", "Po podwyżce o 15% cena wynosi 138 zł. Oblicz poprzednią."),
        ("Geometria", "Przyprostokątne mają długość 9 cm i 12 cm. Oblicz przeciwprostokątną.", "Dodaj kwadraty długości przyprostokątnych.", "c² = 81 + 144 = 225 cm², więc c = 15 cm.", "Oblicz przeciwprostokątną dla długości 8 cm i 15 cm."),
        ("Geometria", "Pole trójkąta wynosi 36 cm², a podstawa ma 9 cm. Oblicz wysokość.", "Korzystaj z P = ah/2.", "h = 2 × 36 ÷ 9 = 8 cm.", "Oblicz wysokość, gdy pole wynosi 42 cm², a podstawa 7 cm."),
        ("Funkcje", "Znajdź miejsce zerowe f(x) = −3x + 12.", "Podstaw 0 za f(x).", "−3x + 12 = 0, zatem x = 4.", "Znajdź miejsce zerowe g(x) = 2x − 18."),
        ("Statystyka", "Znajdź medianę liczb 6, 11, 3, 5, 14 i 7.", "Uporządkuj liczby i znajdź dwie środkowe.", "3, 5, 6, 7, 11, 14. Mediana to (6 + 7)/2 = 6,5.", "Znajdź medianę zbioru 15, 2, 8, 11, 4, 7."),
        ("Prawdopodobieństwo", "W pudełku są 3 czerwone, 5 niebieskich i 2 zielone kulki. Jakie jest prawdopodobieństwo wylosowania kulki nieniebieskiej?", "Dodaj liczbę czerwonych i zielonych kulek.", "Jest 5 sprzyjających wyników spośród 10 równoprawdopodobnych. P = 1/2.", "Policz szansę wylosowania kulki niezielonej."),
        ("Ciągi", "Pierwszy wyraz ciągu arytmetycznego to 4, a różnica to 3. Oblicz siódmy wyraz.", "Od pierwszego do siódmego wyrazu jest sześć kroków.", "a₇ = 4 + 6 × 3 = 22.", "Oblicz a₈, gdy a₁ = 5, a różnica wynosi −2."),
    ],
    "Język polski": [
        ("Składnia", "Wskaż podmiot i orzeczenie w zdaniu „Po zmroku latarnia oświetlała most”.", "Sprawdź, co wykonywało czynność.", "Podmiot to „latarnia”, orzeczenie to „oświetlała”.", "Wskaż podmiot i orzeczenie w zdaniu „Wczoraj Magda czytała książkę”."),
        ("Składnia", "Rozpoznaj rodzaj zdania podrzędnego w „Wróciłem wcześniej, ponieważ padało”.", "Zapytaj, dlaczego ktoś wrócił.", "To zdanie okolicznikowe przyczyny. Wyjaśnia wcześniejszy powrót.", "Rozpoznaj rodzaj zdania „Zostałem w domu, bo zachorowałem”."),
        ("Odmiana", "Określ przypadek słowa „siostrze” w zdaniu „Pożyczyłem siostrze zeszyt”.", "Zadaj pytanie: komu pożyczyłem?", "„Siostrze” jest w celowniku, liczbie pojedynczej.", "Określ przypadek „koledze” w zdaniu „Pomogłem koledze”."),
        ("Odmiana", "Określ czas i osobę czasownika „przeczytaliście”.", "Końcówka „-ście” odpowiada zaimkowi „wy”.", "Druga osoba liczby mnogiej, czas przeszły.", "Określ czas i osobę formy „napisaliśmy”."),
        ("Środki stylistyczne", "Jaki środek stylistyczny występuje w zdaniu „Ulica ziewnęła po deszczu”?", "Ziewanie jest czynnością przypisaną ulicy.", "To personifikacja, czyli nadanie ulicy cechy żywej osoby.", "Nazwij zabieg w zdaniu „Noc przykryła miasto kocem”."),
        ("Środki stylistyczne", "Wskaż porównanie w zdaniu „Szyna lśniła jak srebrna wstążka”.", "Poszukaj łącznika „jak”.", "„Jak srebrna wstążka” porównuje wygląd szyny do wstążki.", "Wskaż porównanie w zdaniu „Śnieg skrzypiał jak styropian”."),
        ("Interpunkcja", "Wstaw przecinek w zdaniu „Wiem że zamknąłeś drzwi”.", "Zaznacz granicę dwóch zdań składowych.", "„Wiem, że zamknąłeś drzwi”. Zdanie podrzędne zaczyna się od „że”.", "Wstaw przecinek w zdaniu „Słyszałem że zaczęły się zapisy”."),
        ("Frazeologia", "Wyjaśnij „mieć asa w rękawie” w zdaniu „Iga miała asa w rękawie podczas negocjacji”.", "Pomyśl o przewadze, której druga strona jeszcze nie zna.", "Iga miała przygotowany niewykorzystany argument lub środek dający przewagę.", "Wyjaśnij użycie „mieć asa w rękawie” podczas konkursu."),
        ("Gatunki", "Tekst broni tezy i przedstawia argumenty. Jaką szkolną formę wypowiedzi opisano?", "Zwróć uwagę na tezę i argumentację.", "Rozprawkę. Autor uzasadnia stanowisko argumentami i przykładami.", "Podaj tezę i argument o wartości pracy w parze."),
        ("Słowotwórstwo", "Wskaż wyraz podstawowy dla „ogrodnik”.", "Zastanów się, jakiego miejsca dotyczy zawód.", "Wyraz podstawowy to „ogród”. W formacji występuje wymiana ó:o oraz przyrostek -nik.", "Wskaż wyraz podstawowy dla „leśnik”."),
    ],
    "Historia": [
        ("Rozbiory", "Uporządkuj lata trzech rozbiorów Rzeczypospolitej: 1795, 1772 i 1793.", "Najwcześniejsza data należy do lat siedemdziesiątych XVIII wieku.", "Pierwszy w 1772 r., drugi w 1793 r., trzeci w 1795 r.", "Ile lat dzieliło drugi i trzeci rozbiór?"),
        ("Rozbiory", "Czy insurekcja kościuszkowska wybuchła przed trzecim rozbiorem?", "Porównaj lata 1794 i 1795.", "Tak. Insurekcja wybuchła w 1794 r., trzeci rozbiór nastąpił w 1795 r.", "Porównaj moment insurekcji z drugim rozbiorem."),
        ("Rozbiory", "Kto był Najwyższym Naczelnikiem Siły Zbrojnej Narodowej w insurekcji 1794 r.?", "Zwróć uwagę na nazwę insurekcji.", "Tadeusz Kościuszko.", "Wymień dwóch przeciwników insurekcji kościuszkowskiej."),
        ("Królestwo Polskie", "Decyzje którego kongresu doprowadziły do utworzenia Królestwa Kongresowego?", "Kongres zakończył się w 1815 r.", "Kongresu wiedeńskiego.", "Podaj rok utworzenia Królestwa Kongresowego."),
        ("Królestwo Polskie", "Co oznaczała unia personalna Królestwa Polskiego z Rosją dla tronu polskiego?", "Unia personalna oznacza wspólnego monarchę.", "Car Rosji był zarazem królem Polski.", "Wyjaśnij, dlaczego wspólny monarcha nie oznaczał od razu identycznej administracji."),
        ("Powstanie listopadowe", "Podaj noc i rok rozpoczęcia powstania listopadowego.", "Zryw zaczął się pod koniec listopada.", "Noc z 29 na 30 listopada 1830 r.", "Czy powstanie styczniowe wybuchło przed czy po listopadowym?"),
        ("Powstanie listopadowe", "Jaką rolę w przygotowaniu powstania odgrywał Piotr Wysocki?", "Przypomnij warszawską Szkołę Podchorążych.", "Założył sprzysiężenie podchorążych, które przygotowało i rozpoczęło zryw.", "Wymień jedną przyczynę przyspieszenia terminu powstania."),
        ("Powstanie listopadowe", "Co Sejm zrobił wobec Mikołaja I w styczniu 1831 r.?", "Chodzi o władzę Mikołaja jako króla Polski.", "25 stycznia 1831 r. Sejm uchwalił detronizację Mikołaja I.", "Ustal, czy detronizacja nastąpiła przed czy po nocy listopadowej."),
        ("Wielka Emigracja", "Jak upadek powstania listopadowego wiąże się z Wielką Emigracją?", "Zastanów się nad skutkami represji dla uczestników.", "Po upadku powstania wielu uczestników i działaczy wyjechało z kraju, m.in. w obawie przed represjami. Była to Wielka Emigracja.", "Podaj inny skutek klęski listopadowej dla Królestwa."),
        ("Powstanie styczniowe", "W którym roku i przeciw któremu imperium wybuchło powstanie styczniowe?", "Szukaj w dziejach zaboru rosyjskiego.", "W 1863 r., przeciw Imperium Rosyjskiemu.", "Podaj dokładny dzień rozpoczęcia w Królestwie Polskim."),
    ],
}


def starter():
    return [{"id": f"start-{subject_index}-{index}", "kind": "solution", "title": f"{chapter} · {index}",
             "revision": 1, "sources": [], "body": {"subject": subject, "book": "LernBetter · Pakiet startowy",
             "chapter": chapter, "number": str(index), "isbn": "", "page": None, "author": "LernBetter",
             "origin": "Oryginalne zadanie · sprawdzenie redakcyjne", "checked": True,
             "problem": problem, "hints": [hint], "solution": solution, "similar": similar,
             "illustration": None, "refs": []}}
            for subject_index, (subject, items) in enumerate(PACK.items())
            for index, (chapter, problem, hint, solution, similar) in enumerate(items, 1)]
