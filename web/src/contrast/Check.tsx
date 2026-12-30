import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, hasFeature, refreshInterval, useConnectionHealth, type Settings } from "../api";
import { Rich } from "../cardMedia";
import type { Translate } from "../i18n";
import { useSessionCommand } from "../sessionCommand";
import { Note } from "./Note";
import { contrastError, type Feedback } from "./types";

type CheckState = {
  id: string; revision: number; position: number; closed: boolean; can_answer: boolean; contrast_pair: string | null;
  contrast_check: boolean; question: { id: string; prompt: string; language: string } | null;
  results: (Feedback & { id: string; prompt: string; answer: string; card_id: string })[];
  summary: { points: number; confirmed: boolean } | null;
};

export function Check({ id, pair, offline, settings, t }: {
  id: string; pair: string | null; offline: boolean; settings: Settings; t: Translate;
}) {
  const [entry, setEntry] = useState({ position: -1, answer: "" });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const connected = useConnectionHealth();
  const cache = useQueryClient();
  const commands = useSessionCommand();
  const path = "exercises/" + id;
  const query = useQuery({ queryKey: ["study", "contrast", "check", id],
    queryFn: () => api<CheckState>(path), gcTime: 0, retry: false, refetchOnWindowFocus: "always",
    refetchInterval: query => refreshInterval(connected, query.state.data?.closed ? undefined : {}, 10000) });
  const data = query.isError ? undefined : query.data;
  const answer = entry.position === data?.position ? entry.answer : "";
  const pairId = data?.contrast_pair ?? pair;
  const back = pairId ? "/progress/contrast?pair=" + pairId : "/progress/contrast";
  async function send(action: string, values: object = {}) {
    if (!data && !commands.pending.current || busy || offline) return;
    setBusy(true); setMessage("");
    try {
      await commands.send(settings, data?.revision ?? 0, path + "/" + action, action, values, values);
      setEntry({ position: -1, answer: "" });
      await query.refetch();
      void cache.invalidateQueries({ queryKey: ["study"] });
    } catch (error) {
      setMessage(contrastError(error, t));
      if (!commands.pending.current) { setEntry({ position: -1, answer: "" }); void query.refetch(); }
    } finally { setBusy(false); }
  }
  if (!data?.contrast_check && !query.isError && !query.isPending) return <Link to={"/exercise/" + id}>{t("Otwórz ćwiczenie", "Open exercise")}</Link>;
  const result = data?.summary;
  const weak = data?.results.find(item => !item.grade.correct);
  return <section className="panel contrast-panel">
    <Link to={back}>{t("Wróć do pary", "Back to the pair")}</Link>
    <h2>{data?.closed ? t("Wynik sprawdzenia", "Check results") : t("Sprawdzenie bez podpowiedzi", "Check without hints")}</h2>
    {message && <p role="alert">{message}</p>}
    {query.isPending && <p role="status">{t("Ładowanie…", "Loading…")}</p>}
    {query.isError && <p role="alert">{contrastError(query.error, t)}</p>}
    {commands.uncertain && <p role="status">{t("Potwierdzenie nie dotarło.", "Confirmation did not arrive.")}{" "}
      <button disabled={busy || offline} onClick={() => {
        if (commands.uncertain) void send(commands.uncertain.action, commands.uncertain.values);
      }}>{t("Sprawdź i ponów", "Check and retry")}</button></p>}
    {data?.question && <>
      <p>{t("Pytanie", "Question")} {data.position + 1}/2</p>
      <h3 lang={data.question.language}><Rich text={data.question.prompt} /></h3>
      {data.can_answer ? <form className="catalog-form" onSubmit={event => {
        event.preventDefault(); void send("answer", { question_id: data.question?.id, answer });
      }}>
        <label>{t("Twoja odpowiedź", "Your answer")}<input key={data.question.id} autoComplete="off" maxLength={4000}
          value={answer} disabled={busy || !!commands.uncertain} onChange={event => setEntry({ position: data.position, answer: event.target.value })} /></label>
        <button className="primary" disabled={offline || busy || !!commands.uncertain || !answer.trim()}>{t("Zatwierdź odpowiedź", "Submit answer")}</button>
      </form> : <div>
        <p>{t("Sprawdzenie prowadzi inne urządzenie.", "Another device is leading this check.")}</p>
        {hasFeature(settings.capabilities, "exercise_takeover") && <button disabled={offline || busy || !!commands.uncertain}
          onClick={() => void send("takeover")}>{t("Przejmij na tym urządzeniu", "Take over on this device")}</button>}
      </div>}
    </>}
    {data?.closed && !result && <p>{t("Sprawdzenie zostało przerwane.", "The check was interrupted.")}</p>}
    {result && <div className="contrast-stack">
      <strong>{result.points}/2 · {result.confirmed ? t("Rozróżniam", "I can tell them apart") : t("Warto powtórzyć", "Worth revisiting")}</strong>
      <ol>{data?.results.map(item => <li key={item.id}>
        <h3><Rich text={item.prompt} /></h3>
        <p>{t("Twój wpis", "Your answer")} · {item.answer}</p>
        <p>{t("Poprawnie", "Correct answer")} · <Rich text={item.model} /></p>
      </li>)}</ol>
      {pairId && <Note id={pairId} t={t} settings={settings} offline={offline} readonly />}
      {settings.role === "edit" && <Link to={"/exercise/" + id + "?review=1"}>{t("Przejrzyj ocenę", "Review the grade")}</Link>}
      {result.points === 1 && weak && <><p>{t("Powtórz odpowiedź na pytanie", "Review the answer to")} · <Rich text={weak.prompt} /></p>
        <Link to={back + "&focus=" + encodeURIComponent(weak.card_id)}>{t("Porównaj od trudniejszej fiszki", "Start with the difficult card")}</Link></>}
      {result.points === 0 && <Link to={back}>{t("Porównaj jeszcze raz", "Compare again")}</Link>}
      {result.points === 2 && <Link to="/progress/contrast?tab=practice">{t("Do następnej pary", "Next pair")}</Link>}
    </div>}
  </section>;
}
