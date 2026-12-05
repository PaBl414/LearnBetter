# Etap 05 · Biblioteka, wyszukiwanie i zestawy

Uruchom aplikację według [instrukcji instalacji](stage-03-04.md). Przy pierwszym starcie po aktualizacji z poprzedniego etapu baza przejdzie na schemat `0003_catalog`. Kopia sprzed migracji pojawi się w katalogu `backups`.

- **Utwórz** otwiera formularz nowego zestawu albo dodaje gotowy przykład. Pusty zestaw zapisuje tytuł, opis i język. Wprowadzanie i import własnych kart są w etapie 06.
- W **Bibliotece** można przeszukiwać tytuły, opisy, fiszki i istniejące fragmenty źródeł. Dokładny tytuł jest pierwszy. Po nim są prefiks, dalsze wystąpienie w tytule i dopasowania w treści. Wynik treści prowadzi do konkretnej fiszki lub fragmentu. Polskie znaki pozostają w źródłowym tekście.
- Foldery, kursy i tagi tworzy się pod listą zestawów. Powiązania zmienia się na stronie zestawu. Usunięcie kolekcji usuwa jej powiązania. Zestawy pozostają w bibliotece. Przypięcie, archiwizacja, kosz i przywracanie są dostępne na stronie zestawu.
- **Ucz się razem** tworzy sesję fiszek z identyfikatorami kart źródłowych. Wyboru wielokrotnie przypisanego zestawu nie powiela w sesji. Kopiowanie i łączenie tworzą niezależne karty. Połączenie pozwala zobaczyć powtarzające się terminy oraz zdecydować o zachowaniu identycznych par. Różne definicje są zawsze zachowywane.
- Lista pojęć pozwala zaznaczyć pojedyncze karty, cały zestaw lub zakres z klawiszem Shift. Można ukryć jedną stronę i zbiorczo dodać albo usunąć gwiazdki.

Dwanaście testów integracyjnych obejmuje regresje HTTPS i migracji oraz nowe przypadki wyszukiwania, usuwania folderu, duplikacji, sesji i kosza. Próba Chromium przez HTTPS objęła utworzenie „Łódź”, wyszukanie przez „lodz”, przejście do dopasowanej fiszki i otwarcie sesji. Fizyczna próba telefonu i odbiór panelu z DPAPI na koncie właściciela pozostają otwarte po etapie 02.
