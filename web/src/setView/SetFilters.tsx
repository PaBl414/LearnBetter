import type { Translate } from "../i18n";
import type { Filter, SearchCriteria } from "./types";

const labels: Record<Filter, [string, string]> = {
  starred: ["Z gwiazdką", "Starred"],
  errors: ["Do poprawy", "Needs practice"],
  due: ["Na dziś", "Due today"],
  new: ["Nowe", "New"],
  has_image: ["Z obrazem", "With image"],
  has_audio: ["Z nagraniem", "With recording"],
  without_written: ["Bez samodzielnego wpisu", "No independent written answer"],
};

const quick: Filter[] = ["starred", "errors", "due", "new"];
const extra: Filter[] = ["has_image", "has_audio", "without_written"];

export function SetFilters({ criteria, facets, onFilter, onSort, onClear, t }: {
  criteria: SearchCriteria; facets?: Record<string, number>; onFilter: (filter: Filter) => void;
  onSort: (sort: SearchCriteria["sort"]) => void; onClear: () => void; t: Translate;
}) {
  function button(key: Filter) {
    return <button type="button" key={key} aria-pressed={!!criteria.filters[key]} onClick={() => onFilter(key)}>
      {t(...labels[key])}{facets?.[key] !== undefined && <> ({facets[key]})</>}
    </button>;
  }
  return <div className="set-filters">
    <div className="form-actions" role="group" aria-label={t("Szybkie filtry", "Quick filters")}>{quick.map(button)}</div>
    <details>
      <summary>{t("Więcej filtrów", "More filters")}
        {extra.filter(key => criteria.filters[key]).map(key => " · " + t(...labels[key]))}
      </summary>
      <div className="form-actions">{extra.map(button)}</div>
    </details>
    <label>{t("Kolejność", "Order")} <select value={criteria.sort}
      onChange={event => onSort(event.target.value as SearchCriteria["sort"])}>
      <option value="original">{t("Jak w zestawie", "Set order")}</option>
      <option value="name">{t("Według pojęcia", "By term")}</option>
      <option value="errors">{t("Według liczby błędów", "By error count")}</option>
    </select></label>
    {Object.values(criteria.filters).some(Boolean) &&
      <button type="button" onClick={onClear}>{t("Wyczyść filtry", "Clear filters")}</button>}
  </div>;
}
