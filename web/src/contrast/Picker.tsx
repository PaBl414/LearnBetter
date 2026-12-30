import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, type Settings } from "../api";
import type { Side } from "../cardMedia";
import type { Translate } from "../i18n";
import { useSessionCommand } from "../sessionCommand";
import type { CardResult, RowsResult, SetOverview } from "../setView/types";
import { Comparison } from "./Comparison";
import { contrastError, directional, type Preview, type Reference } from "./types";

type Props = { t: Translate; settings: Settings; offline: boolean; initialSet: string; initialIds: string[];
  initialRevisions: number[]; initialDirection: Side; suggested: boolean; open: (id: string) => void };
type Choice = { id: string; label: string };
type Request = { set_id: string; cards: Reference[]; direction: Side };
type Catalog = { items: { id: string; title: string; card_count: number }[]; page_count: number };

export function Picker({ t, settings, offline, initialSet, initialIds, initialDirection, initialRevisions, suggested, open }: Props) {
  const [set, setSet] = useState(initialSet);
  const [side, setSide] = useState(initialDirection);
  const [selected, setSelected] = useState<Choice[]>(initialIds.map((id, index) => ({ id, label: String(index + 1) })));
  const [browsing, setBrowsing] = useState(!initialIds.length);
  const [catalogSearch, setCatalogSearch] = useState("");
  const [catalogPage, setCatalogPage] = useState(1);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [preview, setPreview] = useState<{ response: Preview; input: Request; origin: "manual" | "suggested" }>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState(false);
  const commands = useSessionCommand();
  const path = "catalog/set/" + set;
  const catalog = useQuery({ queryKey: ["library", "contrast-sets", catalogSearch, catalogPage],
    enabled: browsing && !set, queryFn: () => api<Catalog>("catalog?" + new URLSearchParams({
      kind: "set", q: catalogSearch, page: String(catalogPage), sort: "title",
    })) });
  const material = useQuery({ queryKey: ["library", "contrast-set", set], enabled: Boolean(set && browsing),
    queryFn: () => api<SetOverview>(path + "/overview") });
  const rows = useQuery({ queryKey: ["library", "contrast-picker", set, search, page, side, material.data?.revision],
    enabled: Boolean(browsing && material.data && material.data.card_count >= 2 && !material.data.archived_at && !material.data.trashed_at),
    queryFn: ({ signal }) => api<RowsResult>(path + "/rows", { q: search, page, direction: side, revision: material.data?.revision },
      undefined, signal), gcTime: 0 });
  function chooseSet(id: string) {
    setSet(id); setSelected([]); setSearch(""); setPage(1); setPreview(undefined); setFailed(false);
  }
  function changeSide(direction: Side) {
    setSide(direction); setPreview(undefined); setFailed(false); setMessage("");
  }
  async function inspect() {
    if (busy || offline || selected.length !== 2) return;
    setBusy(true); setFailed(false); setMessage(""); setPreview(undefined);
    try {
      const original = set === initialSet && selected.every((card, index) => card.id === initialIds[index]);
      const revisions = original && initialRevisions.length === 2 ? initialRevisions :
        await Promise.all(selected.map(card => api<CardResult>(path + "/cards/" + card.id).then(result => result.card.knowledge_revision)));
      const input = { set_id: set, direction: side, cards: selected.map((card, index) => ({ id: card.id, revision: revisions[index] })) };
      const response = await api<Preview>("contrast/preview", input);
      if (response.id) { open(response.id); return; }
      setPreview({ response, input, origin: suggested && original && side === initialDirection ? "suggested" : "manual" });
    } catch (error) {
      setFailed(true);
      setMessage(contrastError(error, t));
    } finally { setBusy(false); }
  }
  async function save() {
    if (!preview || busy || offline) return;
    setBusy(true); setMessage("");
    try {
      const body = { ...preview.input, token: preview.response.token, origin: preview.origin };
      const { result } = await commands.send<{ id: string }>(settings, 0, "contrast/pairs", "save", body, body);
      open(result.id);
    } catch (error) {
      setMessage(contrastError(error, t));
      if (!commands.pending.current) { setFailed(true); setPreview(undefined); }
    } finally { setBusy(false); }
  }
  return <section className="panel contrast-panel" aria-busy={busy}>
    <h2>{t("Wybierz dwie fiszki", "Choose two flashcards")}</h2>
    {!set && <div className="catalog-form">
      <label>{t("Szukaj zestawu", "Find a set")}<input value={catalogSearch} maxLength={100}
        onChange={event => { setCatalogSearch(event.target.value); setCatalogPage(1); }} /></label>
      {catalog.isError && <p role="alert">{contrastError(catalog.error, t)}</p>}
      {catalog.isSuccess && !catalog.data.items.length && <Link to="/library">{t("Wróć do biblioteki", "Back to the library")}</Link>}
      <ul className="contrast-list">{catalog.data?.items.map(item => <li key={item.id}>
        {item.card_count >= 2 ? <button onClick={() => chooseSet(item.id)}>{item.title}</button> :
          <Link to={"/material/" + item.id}>{item.title} · {t("Potrzebne dwie fiszki", "Two flashcards needed")}</Link>}
      </li>)}</ul>
      <Paging page={catalogPage} count={catalog.data?.page_count ?? 0} move={setCatalogPage} t={t} />
    </div>}
    {set && <>
      {material.data && <p>{material.data.title}</p>}
      <div className="form-actions">
        <button disabled={busy || !!commands.uncertain} onClick={() => { chooseSet(""); setBrowsing(true); }}>{t("Zmień zestaw", "Change set")}</button>
        {!browsing && <button disabled={busy || !!commands.uncertain} onClick={() => setBrowsing(true)}>{t("Zmień fiszki", "Change flashcards")}</button>}
      </div>
      <label className="catalog-form">{t("Kierunek", "Direction")}<select disabled={busy || !!commands.uncertain} value={side}
        onChange={event => changeSide(event.target.value === "front" ? "front" : "back")}>
        <option value="back">{directional("back", t)}</option><option value="front">{directional("front", t)}</option>
      </select></label>
      {material.isError && <p role="alert">{contrastError(material.error, t)}</p>}
      {material.data && (material.data.card_count < 2 || material.data.archived_at || material.data.trashed_at) ?
        <p><Link to={"/material/" + set}>{t("Wróć do zestawu", "Back to the set")}</Link></p> : browsing && <>
          <label className="catalog-form">{t("Szukaj fiszki", "Find a flashcard")}<input value={search} maxLength={100}
            onChange={event => { setSearch(event.target.value); setPage(1); }} /></label>
          {!!selected.length && <ul className="contrast-selected">{selected.map(card => <li key={card.id}><button
            disabled={busy || !!commands.uncertain} onClick={() => {
              setSelected(selected.filter(item => item.id !== card.id)); setPreview(undefined); setFailed(false);
            }}>{t("Usuń z wyboru", "Remove from selection")} · {card.label}</button></li>)}</ul>}
          {rows.isError && <p role="alert">{contrastError(rows.error, t)}</p>}
          <ul className="contrast-list">{rows.data?.items.map(card => {
            const checked = selected.some(item => item.id === card.id);
            const label = (side === "front" ? card.back : card.front).map(part => part.text).join("");
            return <li key={card.id}><label><input type="checkbox" checked={checked}
              disabled={busy || !!commands.uncertain || !checked && selected.length === 2} onChange={() => {
                setSelected(checked ? selected.filter(item => item.id !== card.id) : [...selected, { id: card.id, label }]);
                setPreview(undefined); setFailed(false);
              }} /> {label}</label></li>;
          })}</ul>
          <Paging page={rows.data?.page ?? page} count={rows.data?.page_count ?? 0} move={setPage} t={t} />
        </>}
      {message && <p role="alert">{message}</p>}
      {failed && settings.role === "edit" && <div className="form-actions">{selected.map((card, index) =>
        <Link key={card.id} to={"/material/" + set + "#card-" + card.id}>{t("Sprawdź fiszkę", "Inspect flashcard")} {index + 1}</Link>)}</div>}
      {!preview && <button className="primary" disabled={selected.length !== 2 || busy || offline} onClick={() => void inspect()}>
        {t("Sprawdź parę", "Preview pair")}</button>}
    </>}
    {preview?.response.cards && <>
      <Comparison cards={preview.response.cards} direction={side} settings={settings} t={t} />
      <button className="primary" disabled={busy || offline} onClick={() => void save()}>
        {commands.uncertain ? t("Ponów zapis", "Retry save") : t("Otwórz parę", "Open pair")}</button>
    </>}
  </section>;
}

export function Paging({ page, count, move, t }: { page: number; count: number; move: (page: number) => void; t: Translate }) {
  if (count < 2) return null;
  return <div className="form-actions">
    <button disabled={page <= 1} onClick={() => move(page - 1)}>{t("Poprzednia", "Previous")}</button>
    <span>{page} / {count}</span>
    <button disabled={page >= count} onClick={() => move(page + 1)}>{t("Następna", "Next")}</button>
  </div>;
}
