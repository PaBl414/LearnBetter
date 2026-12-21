import { useEffect, useRef } from "react";
import type { Translate } from "../i18n";

export function SelectionBar({ count, outside, outsideFailed, missing, checking, reviewFailed, reviewRequired, showingSelected,
  pageIds, selected, matched, disabled, onPage, onAll, onShow, onClear, onRemoveOutside, onAccept, onRetry, onRefresh,
  onCancel, selecting, t }: {
  count: number; outside?: number; outsideFailed: boolean; missing: number; checking: boolean; reviewFailed: boolean;
  reviewRequired: boolean;
  showingSelected: boolean; pageIds: string[]; selected: Set<string>; matched: number; disabled: boolean;
  onPage: (checked: boolean) => void; onAll: () => void; onShow: () => void; onClear: () => void;
  onRemoveOutside: () => void; onAccept: () => void; onRetry: () => void; onRefresh: () => void;
  onCancel: () => void; selecting: boolean; t: Translate;
}) {
  const pageControl = useRef<HTMLInputElement>(null);
  const onPageCount = pageIds.filter(id => selected.has(id)).length;
  useEffect(() => {
    if (pageControl.current) pageControl.current.indeterminate = onPageCount > 0 && onPageCount < pageIds.length;
  }, [onPageCount, pageIds.length]);
  return <div className="set-selection">
    <div className="form-actions">
      {!showingSelected && <>
        <label className="set-page-select">
          <input ref={pageControl} type="checkbox" checked={pageIds.length > 0 && onPageCount === pageIds.length}
            disabled={disabled || !pageIds.length} onChange={event => onPage(event.target.checked)} />
          {t("Zaznacz stronę", "Select page")}
        </label>
        <button disabled={disabled || !matched} onClick={onAll}>{t("Zaznacz wszystkie wyniki", "Select all results")} ({matched})</button>
      </>}
      {count > 0 && <>
        <button disabled={disabled} onClick={onShow}>{showingSelected ? t("Wróć do wyników", "Back to results") : t("Pokaż zaznaczone", "Show selected")}</button>
        <button disabled={disabled} onClick={onClear}>{t("Wyczyść wybór", "Clear selection")}</button>
        <button disabled={disabled || reviewRequired || !outside} onClick={onRemoveOutside}>{t("Usuń z wyboru niewidoczne", "Remove cards outside results")}</button>
      </>}
      {selecting && <button onClick={onCancel}>{t("Anuluj zmianę wyboru", "Cancel selection change")}</button>}
    </div>
    {count > 0 && <p role="status">{t("Wybrane fiszki", "Selected cards")}: {count}
      {outside === undefined ? " · " + (outsideFailed ? t("Nie udało się sprawdzić zakresu.", "Could not check the scope.") :
        t("Sprawdzam zakres…", "Checking the scope…")) : " · " + t("Poza filtrem", "Outside results") + ": " + outside}
    </p>}
    {count > 0 && outsideFailed && <button disabled={disabled} onClick={onRetry}>{t("Ponów sprawdzanie zakresu", "Retry scope check")}</button>}
    {checking && <p role="status">{t("Sprawdzam dostępność zaznaczonych fiszek…", "Checking selected cards…")}</p>}
    {reviewFailed && <button disabled={disabled} onClick={onRefresh}>{t("Odśwież zestaw i sprawdź dostępność", "Reload the set and check availability")}</button>}
    {missing > 0 && <div role="status" className="form-actions">
      <span>{t("Niedostępne fiszki w wyborze", "Unavailable selected cards")}: {missing}</span>
      <button disabled={disabled} onClick={onAccept}>{t("Przyjmij nowy zakres", "Accept updated selection")}</button>
    </div>}
  </div>;
}
