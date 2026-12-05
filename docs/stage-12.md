# Etap 12 · Postępy, cele i przypomnienia

Otwórz **Postępy i cele** z menu albo **Postępy** w zestawie.

| Widok | Co można zrobić |
|---|---|
| Postępy | Sprawdzić stan bieżącej wersji fiszki w obu kierunkach lub w jednym wybranym. Lista pokazuje brakującą próbę, błędy z maksymalnie 10 ostatnich samodzielnych prób, serie i osiągnięcia. Wybrane karty można zbiorczo oznaczyć gwiazdką. |
| Historia | Zobaczyć kalendarz ostatnich 90 dni, ocenione próby, łączny aktywny czas i eksport CSV. Równoległe przedziały z różnych urządzeń liczą się tylko raz. |
| Plan nauki | Ustawić termin, dni tygodnia, dodatkowe dni wolne i dzienny budżet minut. Można wejść do planu z celu **Do sprawdzianu**, eksportować ICS i uruchomić Pomodoro z domyślnymi okresami 25 i 5 minut. |

Opanowanie wymaga dwóch samodzielnych poprawnych prób w osobnych rundach lub podejściach. Jeżeli włączono pytania pisemne, co najmniej jedna próba musi być pisemna. Późniejszy błąd przywraca stan **W nauce**. Po korekcie wyniki i serie są wyliczane z poprawionej historii. Fiszki o zmienionej treści mają nową wersję wiedzy.

Plan rozdziela pozostałe karty na dostępne dni, zaokrąglając dzienny przydział w górę. Gdy plan miał przynajmniej dwa dni, ostatni z nich jest przeznaczony na błędy. Domyślne oszacowanie wynosi 90 sekund na kartę i ustępuje medianie, gdy dostępne są pomiary opanowania. Po opuszczeniu dnia aplikacja przelicza obciążenie i pokazuje, ile kart przekracza budżet.

Przypomnienia pojawiają się w aplikacji i panelu Windows podczas działania serwera. Domyślna godzina to 10:00, a godziny ciszy to 22:00–07:00. Powiadomienie zaplanowane w ciszy czeka do jej końca. Harmonogram korzysta ze strefy ustawionej w powtórkach. Pomodoro działa lokalnie w przeglądarce.

**Reset danych nauki** wymaga uprawnienia do edycji. Runda, ścieżka opanowania, terminy FSRS i historia pulpitu mają osobne operacje. Przed zapisem aplikacja pokazuje zakres i tworzy kopię w katalogu `backups`. Reset ścieżki pozostawia gwiazdki, terminy i historię. Reset historii usuwa wcześniejsze wpisy z pulpitu i CSV. Oryginalne wyniki arkuszy oraz wpisy potrzebne do odtworzenia stanu pozostają dostępne. Zbiorczy reset historii zeruje również łączny aktywny czas na pulpicie.

Migracja `0008_progress` zachowuje dotychczasowe próby. [Uruchomienie na Windowsie](stage-09.md).
