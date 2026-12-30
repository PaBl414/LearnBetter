import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, canRetryCommand, envelope, type Envelope } from "../api";
import type { Translate } from "../i18n";
import { modeLabel, modes, type Frame, type Mode, type Preview, type RecallProps, type Setup } from "./model";

const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

function reason(code: string, t: Translate) {
  const names: Record<string, string> = {
    empty_label: t("Brak nazwy", "Missing name"), empty_description: t("Brak opisu", "Missing description"),
    duplicate_description: t("Powtarzający się opis", "Repeated description"), revealing_description: t("Opis zawiera nazwę", "Description contains the name"),
    invalid_shape: t("Nieprawidłowa figura", "Invalid shape"), outside_frame: t("Poza kadrem", "Outside the frame"),
    unmasked: t("Brak zasłony", "Missing mask"), duplicate_label: t("Powtarzająca się nazwa", "Repeated name"),
    duplicate_position: t("Identyczne położenie", "Identical position"), overlap: t("Figury mogą się nakładać", "Shapes may overlap"),
    too_few_choices: t("Za mało miejsc do wyboru", "Too few choices"),
  };
  return names[code] ?? t("Sprawdź region", "Review the region");
}

export default function RecallSetup({ t, settings, offline }: RecallProps) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const initialMode = params.get("mode") as Mode;
  const [mode, setMode] = useState<Mode>(modes.includes(initialMode) ? initialMode : "name");
  const [frame, setFrame] = useState<Frame>(params.get("frame") === "full" ? "full" : "crop");
  const [marks, setMarks] = useState(params.get("diacritics") !== "0");
  const [count, setCount] = useState<number | null>(null);
  const [selected, setSelected] = useState<string[]>(() => [...new Set((params.get("regions") ?? "").split(",").filter(id => uuid.test(id)))].slice(0, 80));
  const [selection, setSelection] = useState<"all" | "difficult" | "manual">(selected.length ? "manual" : "all");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<(Setup & Envelope & { token: string })>();
  const [notice, setNotice] = useState("");
  const card = params.get("card") ?? "";
  const side = params.get("side") === "back" ? "back" : "front";
  const config: Setup = { card_id: card, side, mode, frame, diacritics: marks, count,
    selection: selection === "difficult" ? "difficult" : "all", region_ids: selection === "manual" && selected.length ? selected : null };
  const enabled = uuid.test(card) && !offline;
  const query = useQuery({ queryKey: ["study", "image-recall", "preview", config], enabled, retry: false, placeholderData: keepPreviousData,
    queryFn: ({ signal }) => api<Preview>("image-recall/preview", config, {}, signal) });
  const data = query.data;
  const editor = data && "/edit/" + data.material_id + "#card-" + card + "-" + side;

  async function start() {
    if (busy || offline || (!pending && (!data?.selected_count || (selection === "manual" && !selected.length)))) return;
    if (!data && !pending) return;
    const body = pending ?? { ...config, ...envelope(settings), token: data!.token };
    setBusy(true);
    setPending(body);
    setNotice("");
    try {
      const session = await api<{ id: string }>("image-recall/start", body);
      navigate("/image-recall/" + session.id);
    } catch (error) {
      if (canRetryCommand(error)) setNotice(t("Oczekiwanie na zapis. Ponów rozpoczęcie po powrocie połączenia.",
        "Waiting for confirmation. Retry starting when the connection returns."));
      else {
        setPending(undefined);
        setNotice(t("Zakres się zmienił. Sprawdź aktualny podgląd.", "The scope changed. Review the refreshed preview."));
        await query.refetch();
      }
    } finally { setBusy(false); }
  }
  if (!uuid.test(card)) return <section className="panel"><h1 id="page-title" tabIndex={-1}>{t("Ucz się z obrazu", "Learn from an image")}</h1>
    <p>{t("Otwórz zestaw i wybierz stronę fiszki z oznaczonym obrazem.", "Open a set and choose a card side with a marked image.")}</p>
    <Link to="/library">{t("Otwórz bibliotekę", "Open library")}</Link></section>;

  return <section className="panel recall-setup">
    <h1 id="page-title" tabIndex={-1}>{t("Ucz się z obrazu", "Learn from an image")}</h1>
    <fieldset className="form-actions" disabled={busy || !!pending}>
      <legend>{t("Ustawienia rundy", "Round settings")}</legend>
      <label>{t("Wariant", "Mode")} <select value={mode} onChange={event => setMode(event.target.value as Mode)}>
        {modes.map(item => <option key={item} value={item}>{modeLabel(item, t)}</option>)}
      </select></label>
      <label>{t("Zakres", "Scope")} <select value={selection} onChange={event => setSelection(event.target.value as typeof selection)}>
        <option value="all">{t("Wszystkie", "All")}</option><option value="difficult">{t("Tylko do poprawy", "Needs work")}</option>
        <option value="manual">{t("Wybierz numery", "Choose numbers")}</option>
      </select></label>
      <label>{t("Liczba pytań", "Number of questions")} <select value={count ?? ""} onChange={event => setCount(Number(event.target.value) || null)}>
        <option value="">{t("Cały zakres", "Full selection")}</option>{[5, 10, 20].map(item => <option key={item} value={item}>{item}</option>)}
      </select></label>
      <label>{t("Widok", "Frame")} <select disabled={mode === "description"} value={frame} onChange={event => setFrame(event.target.value as Frame)}>
        <option value="crop">{t("Kadr fiszki", "Card crop")}</option><option value="full">{t("Pełny obraz", "Full image")}</option>
      </select></label>
      <label><input type="checkbox" checked={marks} onChange={event => setMarks(event.target.checked)} />
        {t("Uwzględniaj znaki diakrytyczne", "Respect diacritics")}</label>
    </fieldset>
    {query.isFetching && <p role="status">{t("Sprawdzam dostępne regiony…", "Checking available regions…")}</p>}
    {query.isError && <p role="alert">{t("Nie można przygotować podglądu. Sprawdź zapis i dostępność obrazu.",
      "Could not prepare the preview. Check that the card was saved and the image is available.")}{" "}
      <button onClick={() => void query.refetch()}>{t("Odśwież", "Refresh")}</button></p>}
    {data && <>
      <p role="status">{t("Dostępne pytania", "Available questions")} · {selection === "manual" && !selected.length ? 0 : data.selected_count}
        {count ? " / " + count : ""}</p>
      {!data.selected_count && <p>{t("Zmień wariant lub zakres. Możesz też wrócić do zwykłej nauki fiszki.",
        "Change the mode or scope, or return to regular card study.")}</p>}
      <details open={selection === "manual" || undefined}>
        <summary>{t("Dostępność regionów", "Region availability")} · {data.eligible_count}</summary>
        <ul className="recall-region-list">{data.regions.map(region => <li key={region.id}>
          {selection === "manual" ? <label><input type="checkbox" checked={selected.includes(region.id)}
            disabled={!!pending || (!!region.reasons.length && !selected.includes(region.id))}
            onChange={event => setSelected(event.target.checked ? [...selected, region.id] : selected.filter(id => id !== region.id))} />
            {t("Obszar ", "Region ") + region.number}</label> : <strong>{t("Obszar ", "Region ") + region.number}</strong>}
          {" · "}{region.reasons.length ? region.reasons.map(item => reason(item, t)).join(", ") :
            region.needs_work ? t("Do poprawy", "Needs work") : t("Dostępny", "Available")}
          {region.warnings.length > 0 && " · " + region.warnings.map(item => reason(item, t)).join(", ")}
          {mode === "description" && region.reasons.length > 0 && settings.role === "edit" && editor &&
            <>{" "}<Link to={editor + "-region-" + region.id}>{t("Popraw opis", "Edit description")}</Link></>}
        </li>)}</ul>
      </details>
      <div className="recall-actions">
        {data.active_session && !pending ? <Link className="button" to={"/image-recall/" + data.active_session}>{t("Wznów otwartą rundę", "Resume open round")}</Link> :
          <button className="primary" type="button" onClick={() => void start()}
            disabled={offline || busy || (!pending && (query.isFetching || query.isPlaceholderData || !data.selected_count || (selection === "manual" && !selected.length)))}>
            {pending ? t("Ponów zapis", "Retry save") : t("Rozpocznij rundę", "Start round")}</button>}
        <Link to={"/material/" + data.material_id}>{t("Wróć do zestawu", "Return to set")}</Link>
        {settings.role === "edit" && editor && <Link to={editor}>{t("Edytuj ilustrację", "Edit illustration")}</Link>}
      </div>
    </>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
