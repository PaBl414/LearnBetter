# Etap 02 · Serwer, instalacja i dostęp w LAN

## Instalacja i start

Na Windows użyj pełnego [Pythona 3.12 x64](https://www.python.org/downloads/windows/) z Tcl/Tk. Rozpakuj paczkę do własnego katalogu i otwórz tam PowerShell. Paczka zawiera wszystkie paczki Python wymagane przez ten etap, z przypiętymi wersjami i SHA-256. Instalator aplikacji używa lokalnego katalogu paczek i działa bez dostępu do PyPI.

```powershell
.\packaging\setup.ps1
.\packaging\start.ps1
```

Jeśli polecenie `py -3.12` nie znajduje Pythona, podaj jego pełną ścieżkę jako `-Python`. Dane dostępu i certyfikatu trafiają domyślnie do `%LOCALAPPDATA%\LernBetter`. Opcja `-DataDir` pozwala wybrać osobny katalog do testów.

## Pierwsze parowanie

1. Panel startuje na `https://127.0.0.1:8443`. Aby dołączyć telefon, wybierz adres aktywnej karty LAN i kliknij **Zastosuj adres**. Panel pokaże nowy adres, kod QR i odcisk CA. Klient na tym komputerze również wchodzi wtedy pod adres LAN.
2. Użyj **Zapisz certyfikat CA**, skopiuj plik `LernBetter-CA.cer` na każde urządzenie i porównaj jego SHA-256 z odciskiem w panelu. W PowerShell sprawdzisz plik poleceniem `Get-FileHash .\LernBetter-CA.cer -Algorithm SHA256`. Odcisk w panelu zapisano z dwukropkami między bajtami.
3. Na Windows dodaj certyfikat do zaufanych głównych urzędów certyfikacji bieżącego użytkownika. Na Androidzie użyj opcji instalacji certyfikatu CA w ustawieniach zabezpieczeń. Na iPhonie po zainstalowaniu profilu przejdź do **Ustawienia → Ogólne → To urządzenie → Ustawienia zaufania certyfikatów** i włącz pełne zaufanie dla LernBetter. W razie zmiany zdania usuń ten profil lub certyfikat z odpowiedniego magazynu urządzenia. [Pomoc Apple](https://support.apple.com/en-us/102390)
4. Otwórz adres albo zeskanuj QR. Po wysłaniu prośby porównaj sześć cyfr w przeglądarce z kodem w panelu i zatwierdź **Nauka** lub **Nauka i edycja**. Sprawdź makiety. W sekcji **Sprawdź dźwięk** można przetestować uprawnienie mikrofonu lub odtworzyć wybrany plik lokalnie.
5. Cofnięcie dostępu następuje w panelu Windows. Połączenie WSS jest zamykane, a kolejne odczyty wymagają parowania. Po zmianie adresu panel wystawia nowy certyfikat serwera z tym samym CA i pokazuje nowy QR. Przeglądarka potrzebuje parowania pod nowym adresem, ponieważ jej ciasteczka są związane z hostem.

## Zapora i diagnostyka

Panel nasłuchuje na wybranym IPv4. Aplikacja przyjmuje żądania z odpowiadającej mu podsieci i sprawdza Host oraz Origin. Jeśli telefon nie otwiera strony, sprawdź, czy telefon korzysta z tej samej prywatnej sieci, czy router nie izoluje urządzeń i czy zapora dopuszcza port 8443 dla tego adresu. W przypadku zajętego portu panel zgłasza błąd. Ostrzeżenie o certyfikacie zwykle wymaga sprawdzenia adresu, daty systemowej lub zaufania do CA.

Regułę dodaj ręcznie z PowerShell administratora tylko wtedy, gdy jest potrzebna. Poniższe wartości odpowiadają karcie wykrytej podczas próby. Podstaw nazwę interfejsu, adres, podsieć i pełną ścieżkę do Pythona z `.venv` swojej instalacji. Reguła obowiązuje tylko w profilu prywatnym. Po zmianie adresu usuń poprzednią regułę i ponownie dopasuj parametry. [Dokumentacja zapory Windows](https://learn.microsoft.com/powershell/module/netsecurity/new-netfirewallrule)

```powershell
New-NetFirewallRule -Name LernBetter-8443 -DisplayName 'LernBetter HTTPS LAN' `
    -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8443 `
    -Profile Private -InterfaceAlias 'Ethernet' -LocalAddress '192.168.1.10' `
    -RemoteAddress '192.168.1.0/24' -Program 'C:\projekty\LernBetter\.venv\Scripts\python.exe'
```

Regułę usuniesz poleceniem `Remove-NetFirewallRule -Name LernBetter-8443`. Na Windows program `.venv\Scripts\python.exe` może być przekierowaniem do Pythona bazowego. Jeśli reguła dla środowiska nie pasuje do procesu nasłuchującego, sprawdź ścieżkę procesu lub odczytaj ją przez `.\.venv\Scripts\python.exe -c "import sys; print(sys._base_executable)"` i zaktualizuj parametr `-Program`.

## Zachowanie i próby

- Serwer FastAPI z Uvicorn podaje strony, CSS, JS, API i WSS z tego samego adresu. Panel Tk działa w tej samej aplikacji Windows, a zgody i odwołanie dostępu są operacjami lokalnymi. Kod prośby jest ważny trzy minuty. Losowy token uprawnienia jest przechowywany w bazie w postaci skrótu. Uprawnienie wygasa po 30 dniach.
- Prywatny klucz CA jest chroniony przez Windows DPAPI. Klucz certyfikatu serwera jest generowany na każdy start nasłuchu i ładowany do TLS przed usunięciem tymczasowego PEM. Przechowuj katalog danych na dysku przypisanym do własnego profilu Windows. Usunięcie bazy dostępu oznacza utratę dotychczasowego CA i zgód.
- Makiety udostępniają przykładowy materiał. API weryfikuje uprawnienie edycji, a przykładowy edytor makiet nie zapisuje danych na serwerze. Import audio w tym przyroście jest lokalnym odsłuchem. Biblioteka trwałych materiałów, wgrywanie mediów i pokoje mają osobne etapy.
- Test integracyjny korzysta z prawdziwego gniazda HTTPS i sprawdza m.in. oba poziomy dostępu, poufność plików, zaufanie CA klienta, utrzymanie zgody po restarcie i rozłączenie WSS. Na docelowym komputerze sprawdzono nasłuch także na prywatnym IPv4. Osobna próba Chromium zaliczyła formularz parowania, WSS, bezpieczny kontekst i wejście do chronionej makiety bez żądań poza loopback. Konto piaskownicy zwróciło błąd DPAPI, więc test serwera podstawia przejściową ochronę klucza tylko w izolowanym katalogu testowym. Wbudowany w środowisko Tcl/Tk również nie uruchomił okna. Właściwy panel, DPAPI na koncie właściciela, fizyczny telefon i próba bez WAN wymagają ręcznego odbioru.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p stage_02_server.py -v
```

Do odbioru bez WAN uruchom panel, sparuj telefon, a potem odłącz internet routera, zachowując działającą sieć lokalną. Na komputerze i telefonie odśwież stronę, wejdź w makiety i sprawdź cofnięcie dostępu do telefonu przy otwartej stronie. Plik certyfikatu oraz zaporę trzeba skonfigurować tylko na wyraźną decyzję użytkownika.
