# Mapa projektu LernBetter

| Ścieżka od głównego katalogu | Odpowiedzialność |
|---|---|
| `/desktop/panel.py`, `/desktop/release_cli.py` | Panel Windows, certyfikat, parowanie, instalacja, kopie i lokalne aktualizacje |
| `/server/app.py`, `/server/service.py` | API HTTPS, WebSocket, pliki interfejsu i kolejki działające w tle |
| `/server/devices.py`, `/server/tls.py`, `/server/network.py` | Role urządzeń, CA i wybór interfejsu LAN |
| `/server/database.py`, `/server/migrations/`, `/server/library.py` | SQLite, migracje, zapisy idempotentne i pliki mediów |
| `/server/catalog.py`, `/server/editor.py`, `/server/transfer.py` | Biblioteka, wyszukiwanie, edycja i wymiana zestawów |
| `/server/questions.py`, `/server/grading.py`, `/server/review_scheduler.py` | Generowanie pytań, oceny i planowanie FSRS |
| `/server/exercises.py`, `/server/learning.py`, `/server/exams.py`, `/server/games.py` | Sesje ćwiczeń, nauki, egzaminów i gier |
| `/server/rooms.py`, `/server/offline.py` | Pokoje i goście, grupy, pakiety offline i konflikty synchronizacji |
| `/server/documents.py`, `/server/document_media.py`, `/server/studio.py`, `/server/ai_runtime.py` | Dokumenty, OCR, transkrypcja i praca lokalnych modeli |
| `/server/backup.py`, `/server/maintenance.py`, `/server/releases.py` | Migawki, retencja, szyfrowanie, podpisy i przełączanie wersji |
| `/web/src/main.tsx`, `/web/src/api.ts`, `/web/src/offlineStore.ts` | Punkty wejścia React, klient API i dane przeglądarki IndexedDB |
| `/web/public/offline-worker.js`, `/web/pair.html` | PWA oraz formularz pierwszego parowania |
| `/packaging/`, `/voices/` | Skrypty dystrybucji, przypięte zależności, binaria, modele i głosy |
| `/prototype/`, `/tests/`, `/docs/` | Makiety LernBetter, testy i dokumentacja etapów |

Żądanie przeglądarki przechodzi przez lokalne HTTPS, sprawdzenie uprawnienia urządzenia i moduł odpowiedniej funkcji. Zapisy zmieniają bibliotekę SQLite w transakcji. Duże pliki są adresowane przez SHA-256, a krótkie zdarzenia odświeżają otwarte ekrany. Odłączona przeglądarka używa zapisanej aplikacji oraz IndexedDB i wysyła zdarzenia po ponownym połączeniu.
