# LernBetter na Windows

## Start i pierwsze parowanie

1. Rozpakuj pełną paczkę Windows x64. Kliknij **Uruchom.cmd**, aby pracować przenośnie z katalogiem `Dane`. Kliknij **Zainstaluj.cmd**, aby zainstalować aplikację. W zainstalowanym folderze otwieraj **LernBetter.cmd**.
2. Na komputerze użyj przycisku **Otwórz LernBetter**. Dla telefonu wybierz adres karty LAN i kliknij **Zastosuj adres**. Telefon i komputer muszą należeć do tej samej sieci lokalnej.
3. Przez **Zapisz certyfikat CA** wyeksportuj publiczny certyfikat. Porównaj jego SHA-256 z odciskiem z panelu. Możesz użyć `certutil -hashfile LernBetter-CA.cer SHA256`.
4. Zaufaj temu CA na wybranym urządzeniu. Na Windows dodaj go do **Zaufanych głównych urzędów certyfikacji** bieżącego użytkownika. Na Androidzie użyj opcji instalacji **certyfikatu CA**. Na iOS zainstaluj profil i włącz zaufanie TLS do tego certyfikatu w ustawieniach zaufania.
5. Otwórz adres lub zeskanuj QR. Zgłoś urządzenie, porównaj sześć cyfr i zatwierdź dostęp w panelu. **Nauka i edycja** pozwala między innymi zmieniać i pobierać zestawy offline.

## Cofnięcie dostępu i usunięcie CA

W panelu zaznacz urządzenie i kliknij **Cofnij dostęp**. Aby usunąć zaufanie, odszukaj certyfikat LernBetter zgodny z odciskiem z panelu. Na Windows otwórz `certmgr.msc` i usuń ten certyfikat z magazynu bieżącego użytkownika. Na Androidzie przejdź do certyfikatów użytkownika. Na iOS usuń odpowiedni profil w ustawieniach **VPN i zarządzanie urządzeniem**.

[Magazyny Windows](https://learn.microsoft.com/windows-server/identity/ad-cs/inspect-certificates-manage-certificate-stores) · [Certyfikaty Android](https://support.google.com/pixelphone/answer/2844832) · [Zaufanie certyfikatu na iOS](https://support.apple.com/102390)

## Import własnego zestawu

W bibliotece otwórz **Nowy zestaw**, a w edytorze wybierz import. Wklej po jednej parze pojęcie i definicja w każdym wierszu, rozdzielone tabulatorem, albo wybierz plik CSV, TSV lub LBSET. Sprawdź podgląd rozpoznanych kolumn i popraw sporne wiersze przed zapisaniem. Własne obrazy i audio dołącz w edytorze.

## Odzyskiwanie i aktualizacja

W panelu wybierz **Odtwórz kopię**, wskaż plik ZIP lub LBK i potwierdź przełączenie biblioteki. Przy pliku LBK potrzebujesz hasła. Na drugim komputerze sparuj urządzenia od nowa.

Przed aktualizacją zamknij panel. Otwórz **Aktualizuj.cmd** i podaj ścieżkę do podpisanej paczki Windows. Skrypt tworzy kopię przed migracją. Polecenie `Aktualizuj.cmd rollback` wraca do poprzedniego wydania i jego danych. **Odinstaluj.cmd** zachowuje katalog `data`.

[Szczegóły kopii i aktualizacji](stage-19.md) · [Zasady dostępu LAN](stage-02.md)
