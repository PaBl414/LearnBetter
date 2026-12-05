# Etap 14A · Import dokumentów i fiszki

Wejdź w **Dokumenty** i dodaj TXT, Markdown, PDF, DOCX lub PPTX. Import zachowuje oryginalny plik. Do dodawania, edycji i publikowania potrzeba uprawnienia **Nauka i edycja**. Opublikowane dokumenty pojawiają się w bibliotece i wynikach wyszukiwania.

- PDF ma podgląd strony i osobny tekst do edycji. Strona bez tekstu jest oznaczona i można przepisać jej treść z podglądu.
- DOCX i PPTX pozwalają porównać tekst z ekstrakcji z wersją poprawioną. Układ dokumentu jest dostępny w pobranym oryginale. Slajdy zachowują kolejność prezentacji.
- **Zapisz fragment** zachowuje poprawki. Zaznacz tekst, użyj **Zaznaczenie do pojęcia** lub **Zaznaczenie do definicji**, dodaj fiszki i utwórz z nich zestaw.
- Kolejka obsługuje anulowanie i wznowienie. PDF i PPTX kontynuują od pierwszej niezapisanej strony lub slajdu. Jeden uszkodzony plik nie zatrzymuje kolejnych zadań.

Limit pliku to 32 MiB, a dla TXT i Markdown 2 MiB. Pliki tekstowe obsługują UTF-8 oraz UTF-16 z BOM. PDF i PPTX do 1500 stron lub slajdów. Rozpakowane składniki Open XML mają wspólny limit 128 MiB.

Aktualizacja wymaga pakietów PDFium i Pillow zawartych w paczce. Zainstaluj zależności zgodnie z [instrukcją uruchomienia na Windowsie](stage-09.md). Migracja `0010_documents` dodaje kolejkę dokumentów i powiązania fiszek ze źródłami.

## Druga część etapu 14

[Zdjęcia, OCR PL/EN, kadrowanie, mikrofon, transkrypcja i odsłuch fragmentów](stage-14b.md).
