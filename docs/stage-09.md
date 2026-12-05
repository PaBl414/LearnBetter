# Etap 09 – Fiszki i powtórki

Z menu **Fiszki i powtórki** wybierz zestaw albo wszystkie aktywne zestawy. Możesz również wejść z pojedynczego zestawu lub połączyć fiszki z kilku zestawów i wybrać **Sortuj lub powtarzaj te fiszki**. Ostatnią sesję można wznowić z innego sparowanego urządzenia.

| Tryb | Obsługa |
|---|---|
| Przeglądanie | Zaczyna od definicji. Kliknięcie lub spacja odwraca fiszkę, strzałki zmieniają kartę. Automat domyślnie pokazuje stronę przez 3 sekundy, czeka na odtwarzane audio i zatrzymuje się po ukryciu karty przeglądarki. |
| Sortowanie | Gest lub strzałka w lewo oznacza **Jeszcze się uczę**, w prawo **Umiem**. Można cofnąć ostatnie przypisanie, powtórzyć trudne karty lub cały zakres i otworzyć tryb **Ucz się** z kartami z rundy. |
| Powtórki FSRS | Po odsłonięciu karty oceny **Powtórz**, **Trudno**, **Dobrze** i **Łatwo** pokazują termin. Można nacisnąć klawisz od 1 do 4. Po wyczerpaniu kolejki aplikacja pokazuje następny termin. |

Prognozę i zapis terminu oblicza py-fsrs 6.0.0 z przypiętymi parametrami i retencją 90%. Fiszki do powtórki pojawiają się przed nowymi. Krótka powtórka wraca do tej samej sesji po nadejściu terminu. Cofnięcie ostatniej oceny przywraca termin, wykorzystanie limitu i licznik ocen. Samoocena w sortowaniu jest zapisywana osobno.

W **Ustawieniach powtórek** można zmienić strefę czasową i dzienny limit nowych kart. Domyślne wartości to `Europe/Warsaw` i 20 kart łącznie dla wszystkich zestawów. Automat odtwarza nagrania przypięte do fiszek. Głos Piper można uruchomić przyciskiem odsłuchu.

Przy aktualizacji uruchom instalację ponownie, żeby dodać FSRS i dane stref czasowych z paczki. Migracja `0006_flashcards` wykona się przy uruchomieniu serwera.

Jeśli PowerShell blokuje lokalne skrypty, zależności można doinstalować bez uruchamiania pliku `.ps1`, korzystając z istniejącego środowiska `.venv`.

```powershell
.\.venv\Scripts\python.exe -m pip install --no-index --require-hashes --find-links .\packaging\wheelhouse -r .\packaging\requirements-win.lock
.\.venv\Scripts\python.exe -X utf8 -m desktop.panel
```
