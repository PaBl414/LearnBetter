const messages = {
  set_view_changed: ["Widok zestawu zmienił się. Wczytaj aktualne fiszki.","The set view changed. Load the latest cards."],
  lesson_changed: ["Zmieniono zakres lub postępy. Sprawdź nowy plan.","Scope or progress changed. Review the new plan."],
  capacity_changed: ["Budżet nauki się zmienił. Sprawdź nowy podgląd przed zapisem.", "The study budget changed. Review a new preview before saving."],
  capacity_invalid_day: ["Wybierz prawidłową datę.", "Choose a valid date."],
  capacity_invalid_range: ["Wybierz maksymalnie 31 kolejnych dni bez powtarzania dat.", "Choose up to 31 consecutive days without repeating dates."],
  capacity_past_day: ["Data już minęła. Zmień zakres i sprawdź nowy podgląd.", "That date has passed. Update the range and review a new preview."],
  capacity_exception_limit: ["Budżet może zawierać do 366 wyjątków dat.", "The budget can contain up to 366 date exceptions."],
  capacity_invalid_cap: ["Razem ze zmierzonym czasem limit dnia przekracza 720 minut.", "With measured study time, the daily limit exceeds 720 minutes."],
  contrast_changed: ["Treść albo stan pary się zmieniły. Odczytaj aktualne dane.", "The content or pair state changed. Reload the current data."],
  contrast_ineligible: ["Fiszki się zmieniły lub zestaw jest niedostępny.", "The flashcards changed or the set is unavailable."],
  contrast_ambiguous: ["Wybierz fiszki z różnymi pytaniami i jednoznacznymi odpowiedziami. Sprawdź również aliasy.", "Choose cards with distinct prompts and unambiguous answers. Check their aliases too."],
  contrast_locked: ["Trwa przerwa przed sprawdzeniem pary.", "The break before the pair check is in progress."],
  contrast_closed: ["Sprawdzenie zostało przerwane lub wygasło. Wróć do pary.", "The check was interrupted or expired. Return to the pair."],
  contrast_early: ["Przerwa jeszcze trwa. Termin jest widoczny przy parze.", "The break is still in progress. See the pair for its due time."],
  contrast_confirm: ["Potwierdź usunięcie wskazówki.", "Confirm deletion of the memory note."],
  contrast_answer_required: ["Wpisz odpowiedź lub wybierz jedną z opcji.", "Enter an answer or choose one option."],
  lan_unreachable: [
    "Brak połączenia z serwerem. Sprawdź, czy jesteś w tej samej sieci lokalnej (LAN) i czy serwer działa.",
    "Cannot reach the server. Check that you are on the same local network (LAN) and that the server is running."
  ],
  session_expired: [
    "Sesja wygasła lub została zakończona. Zaloguj się ponownie.",
    "Your session expired or was ended. Sign in again."
  ],
  editor_revision: [
    "Zestaw zmienił się na serwerze. Porównaj wersje przed zapisaniem.",
    "The set changed on the server. Compare both versions before saving."
  ],
  revision_conflict: [
    "Stan danych zmienił się na serwerze. Wczytaj aktualny stan i sprawdź swoje zmiany przed ponowieniem.",
    "The data changed on the server. Load the latest version and review your changes before retrying."
  ],
  server_disk_full: [
    "Brakuje miejsca na dysku serwera. Zwolnij miejsce lub poproś o to administratora, a potem ponów próbę.",
    "The server disk is full. Free up disk space or ask the administrator, then try again."
  ],
  account_quota: [
    "Osiągnięto limit miejsca na koncie. Usuń zbędne pliki lub poproś administratora o większy limit i ponów próbę.",
    "Your account storage limit has been reached. Remove unused files or ask the administrator to raise the limit, then try again."
  ],
  server_busy: [
    "Serwer jest chwilowo zajęty. Odczekaj kilka sekund i ponów próbę.",
    "The server is temporarily busy. Wait a few seconds and try again."
  ],
  rate_limited: [
    "Wysłano zbyt wiele prób. Odczekaj chwilę przed ponowieniem.",
    "Too many attempts. Wait a moment before trying again."
  ],
  request_too_large: [
    "Wysłane dane są za duże. Zmniejsz plik lub zakres danych i spróbuj ponownie.",
    "The request is too large. Use a smaller file or send less data and try again."
  ]
};

export function failureCode(status, code) {
  if (Object.hasOwn(messages, code)) return code;
  return ({ 0: "lan_unreachable", 401: "session_expired", 409: "revision_conflict",
    413: "request_too_large", 429: "rate_limited", 503: "server_busy", 507: "server_disk_full" })[status];
}

export function failureText(code, t) {
  return Object.hasOwn(messages, code) ? t(...messages[code]) : undefined;
}

export function saveState(code, t) {
  return code === "lan_unreachable" || code === "session_expired" || code === "server_busy"
    ? t("Zapis na serwerze nie został potwierdzony.", "The server has not confirmed the save.")
    : t("Serwer odrzucił ten zapis.", "The server rejected this save.");
}

export const portalLanguageKey = "lernbetter.interface-language";
export const expiredSessionKey = "lernbetter.expired-session";
