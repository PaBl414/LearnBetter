# Mapa projektu LernBetter

| Ścieżka od głównego katalogu | Odpowiedzialność |
|---|---|
| `/desktop/launch.py`, `/desktop/panel.py`, `/desktop/release_cli.py` | Program startowy i panel Windows/Linux, konfiguracja adresu i portu, konta, kopie i aktualizacje |
| `/desktop/backup_controls.py`, `/desktop/legacy_import_dialog.py` | Okna kopii zapasowych, harmonogram kopii i wybór zestawów do importu ze starszej biblioteki |
| `/server/account_app.py`, `/server/accounts.py` | Rejestracja i sesje oraz kierowanie żądania do prywatnej biblioteki zalogowanego konta |
| `/server/app.py`, `/server/service.py`, `/server/change_feed.py` | API, nasłuch HTTP dla kont, statyczny interfejs i powiadomienia WebSocket po zapisie |
| `/server/app_lifespan.py`, `/server/account_library_routes.py` | Start i zamykanie zadań w tle oraz API limitów miejsca, załączników i zaszyfrowanych archiwów kont |
| `/server/network.py`, `/server/devices.py`, `/server/tls.py` | Wybór interfejsu LAN oraz role i certyfikaty starszego trybu HTTPS |
| `/server/database.py`, `/server/library.py`, `/server/private_media.py`, `/server/quota.py` | SQLCipher w trybie kont, migracje, transakcje, szyfrowane media i limity |
| `/server/catalog.py`, `/server/editor.py`, `/server/transfer.py` | Biblioteka, wyszukiwanie, edycja i wymiana zestawów |
| `/server/questions.py`, `/server/grading.py`, `/server/review_scheduler.py` | Generowanie pytań, oceny i planowanie FSRS |
| `/server/exercises.py`, `/server/learning.py`, `/server/exams.py`, `/server/games.py` | Sesje ćwiczeń, nauki, egzaminów i gier |
| `/server/rooms.py`, `/server/offline.py` | Pokoje i goście, grupy, pakiety offline i konflikty synchronizacji |
| `/server/documents.py`, `/server/document_media.py`, `/server/studio.py`, `/server/ai_runtime.py` | Dokumenty, OCR, transkrypcja i praca lokalnych modeli |
| `/server/account_backup.py`, `/server/maintenance.py`, `/server/releases.py` | Kopie kont, migawki, retencja, szyfrowanie, podpisy i przełączanie wersji |
| `/web/src/main.tsx`, `/web/src/api.ts`, `/web/src/offlineStore.ts` | Punkty wejścia React, klient API i dane przeglądarki IndexedDB |
| `/web/src/navigation.tsx`, `/web/src/featureAccess.tsx`, `/web/src/pageStatus.tsx` | Nawigacja, dostępność modułów i komunikaty ładowania lub błędu |
| `/web/src/materialPages.tsx`, `/web/src/notifications.tsx` | Strona główna, podgląd zestawu, sesja fiszek z biblioteki i powiadomienia |
| `/web/login.html`, `/web/portal.js` | Ekran rejestracji, logowania i odzyskiwania konta |
| `/web/public/offline-worker.js`, `/web/pair.html` | PWA i formularz parowania w starszym trybie |
| `/packaging/setup.ps1`, `/packaging/setup.sh`, `/packaging/start.ps1`, `/packaging/start.sh` | Instalacja zależności i uruchamianie projektu ze źródeł na Windows i Linuksie |
| `/packaging/build_release.py`, `/packaging/portable/`, `/packaging/installed/` | Budowanie podpisanej paczki Windows i skrypty dystrybucji |
| `/packaging/ai-tools/`, `/packaging/media-tools/`, `/voices/` | Narzędzia, modele i głosy do pracy lokalnej |
| `/prototype/`, `/tests/`, `/docs/` | Makiety LernBetter, testy i dokumentacja etapów |

W trybie kont przeglądarka otwiera adres HTTP wyświetlony w panelu. Serwer odczytuje sesję z ciasteczka i wybiera bazę SQLCipher zalogowanego konta. Po zatwierdzeniu transakcji WebSocket sygnalizuje otwartym kartom potrzebę odświeżenia. Dostępność modułów i odnośniki do etapów zawiera [stan projektu](status.md).
