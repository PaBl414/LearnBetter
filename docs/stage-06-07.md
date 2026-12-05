# Etapy 06 i 07 · Edytor, pliki, multimedia i diagramy

Zainstaluj zależności ponownie za pomocą `packaging/setup.ps1`. Pierwszy start migracji zapisuje kopię bazy poprzedniej wersji. Paczka zawiera zbudowaną stronę, zależności i dwa głosy do działania lokalnego.

## Edytor i przenoszenie zestawów

Na stronie zestawu wybierz **Edytuj zestaw**. Edytor ma dwa pola na kartę, podgląd formatowania i wzorów, języki stron, aliasy, podpowiedzi, wyjaśnienia i dystraktory. Tab w ostatniej definicji dodaje kartę. Wiersze można przesuwać, duplikować, odwracać i zaznaczać zbiorczo. Można cofać i ponawiać zmiany.

Szkic zapisuje się w przeglądarce przy zmianie. Zapis serwerowy następuje po około 500 ms bezczynności lub po opuszczeniu pola; można go też wymusić. Niepełne karty zostają w szkicu i poza sesjami nauki. Jeżeli serwer wykryje nowszą wersję, szkic pozostaje na urządzeniu do decyzji.

Rozwiń **Importuj karty**, wklej własny tekst z Quizleta lub wybierz plik. CSV, TSV i pliki tekstowe pozwalają wybrać separator, kodowanie oraz kolumny. Przy XLSX można wybrać arkusz po pierwszym podglądzie. Podgląd pokazuje powtórzenia i niepełne rekordy przed dopisaniem ich do szkicu. Pakiet LBSET zachowuje kolejność, formatowanie, diagramy i media. CSV i TSV przenoszą strony jako tekst.

Na stronie zestawu dostępny jest eksport oraz **Podgląd wydruku A4**. Układ fiszek uwzględnia odwrócenie wzdłuż długiej krawędzi. Drukarka lub przeglądarka odpowiada za sam wydruk i zapis PDF. Arkusz ma oddzielny klucz.

## Multimedia

Po rozwinięciu multimediów pojęcia lub definicji można przesłać obraz, narysować go, wybrać z galerii, ustawić kadr i wpisać opis alternatywny. Nagranie można dodać z pliku albo mikrofonu. Początek i koniec określają fragment odtwarzany z oryginalnego pliku.

Na obrazie można dodać punkt, prostokąt lub wielokąt. Zapisane punkty odnoszą się do wymiarów obrazu. Ćwiczenie pokazuje obszar z pytaniem, pojęcie albo definicję. Ma numerowane przyciski wyboru, wspólne dla klawiatury i dotyku.

Gdy karta ma nagranie, używany jest wskazany fragment. Dla pozostałych kart działa synteza Piper z modelami polskim i angielskim. Aby zainstalować kolejny głos, włóż plik ONNX i jego pasujący plik ONNX.JSON do folderu `voices` w katalogu danych. Nazwa pliku musi zaczynać się od `pl_` albo `en_`. W ustawieniach głosu wpisz nazwę pliku bez rozszerzenia lub zostaw puste pole dla głosu domyślnego. Karty modeli i źródło Piper są dołączone w folderze `voices`.

## Sprawdzenie

Testy obejmują 1000 par z cudzysłowami, nowymi liniami i pustymi definicjami, mapowanie XLSX, konflikt zapisu, zachowanie identyfikatora niepełnej karty i pakiet z obrazem i regionami. Chromium potwierdził zapis edytora, renderowanie LaTeX, diagram po zmianie szerokości widoku oraz kolejność pól w wygenerowanym PDF. Oba modele Piper zwróciły WAV bez pobierania danych w trakcie syntezy. Fizyczna próba na telefonie i wydruk na papierze pozostają otwarte.
