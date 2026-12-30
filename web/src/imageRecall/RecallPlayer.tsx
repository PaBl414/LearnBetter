import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, canRetryCommand, envelope, type HttpError } from "../api";
import { useConfirm } from "../accessibility";
import RecallMap from "./RecallMap";
import RegionList from "./RegionList";
import RecallResult from "./RecallResult";
import { modeLabel, setupLink, type Action, type Payload, type RecallProps, type RecallSession } from "./model";

export default function RecallPlayer({ id, t, settings, offline }: RecallProps & { id: string }) {
  const client = useQueryClient();
  const confirm = useConfirm();
  const key = ["study", "image-recall", "session", id];
  const path = "image-recall/sessions/" + id;
  const query = useQuery({ queryKey: key, queryFn: ({ signal }) => api<RecallSession>(path, undefined, {}, signal),
    refetchOnWindowFocus: true });
  const pending = useRef<{ action: Action; body: Payload; before: RecallSession } | null>(null);
  const session = pending.current?.before ?? query.data;
  const question = session?.question;
  const feedback = session?.feedback;
  const [text, setText] = useState("");
  const [choice, setChoice] = useState<string>();
  const [focused, setFocused] = useState<string>();
  const [overlap, setOverlap] = useState<string[]>([]);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const flight = useRef(false);
  const focus = useRef<HTMLHeadingElement>(null);
  const choiceHeading = useRef<HTMLHeadingElement>(null);
  const textBox = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!session) return;
    if (!pending.current) {
      setText("");
      setChoice(undefined);
      setOverlap([]);
      setFocused(undefined);
    }
  }, [session?.step]);
  useEffect(() => {
    if (session?.phase === "feedback" || session?.phase === "retry") focus.current?.focus();
    if (session?.phase === "question" && session.step > 1 && session.mode !== "locate" && session.leading && !pending.current) {
      textBox.current?.focus({ preventScroll: true });
    }
  }, [session?.phase, session?.step, session?.mode, session?.leading]);

  async function send(action: Action, fields?: Omit<Payload, "operation_id" | "installation_id" | "base_revision">) {
    if (!session || flight.current || offline) return;
    if (pending.current && pending.current.action !== action) return;
    const operation = pending.current ?? { action, body: { ...envelope(settings, session.revision), ...fields }, before: session };
    pending.current = operation;
    flight.current = true;
    setBusy(true);
    setWaiting(true);
    setNotice("");
    try {
      await api(path + "/" + operation.action, operation.body);
      const refreshed = await api<RecallSession>(path);
      pending.current = null;
      client.setQueryData(key, refreshed);
      setWaiting(false);
      if (refreshed.step !== session.step) {
        setText(""); setChoice(undefined); setOverlap([]); setFocused(undefined);
      }
    } catch (error) {
      if (canRetryCommand(error)) {
        setNotice(t("Oczekiwanie na zapis. Po powrocie połączenia ponów tę samą operację.",
          "Waiting for confirmation. Retry the same operation when the connection returns."));
      } else {
        const stale = (error as HttpError).code === "image_recall_stale";
        pending.current = null;
        setWaiting(false);
        setNotice(stale ? t("Materiał się zmienił. Przygotuj nową rundę.", "The material changed. Prepare a new round.") :
          t("Stan rundy się zmienił. Sprawdź bieżący krok.", "The round changed. Check the current step."));
        await query.refetch();
      }
    } finally { flight.current = false; setBusy(false); }
  }

  if (!session) return <section className="panel"><h1 id="page-title" tabIndex={-1}>{t("Nauka z obrazu", "Image recall")}</h1>
    {query.isError ? <p role="alert">{t("Nie można otworzyć rundy.", "Could not open the round.")}{" "}
      <button onClick={() => void query.refetch()}>{t("Ponów", "Retry")}</button>{" "}<Link to="/library">{t("Biblioteka", "Library")}</Link></p> :
      <p role="status">{t("Ładowanie rundy…", "Loading round…")}</p>}
  </section>;
  if (session.status === "finished" && !waiting) return <RecallResult session={session} t={t} />;
  if (session.status === "stale" && !waiting) return <section className="panel">
    <h1 id="page-title" tabIndex={-1}>{t("Materiał się zmienił", "The material changed")}</h1>
    <p>{t("Sprawdź aktualny obraz i regiony przed następną rundą.", "Review the current image and regions before the next round.")}</p>
    <Link to={setupLink(session.card_id, session.side, { mode: session.mode, frame: session.frame_option, diacritics: session.diacritics })}>
      {t("Przygotuj nową rundę", "Prepare a new round")}</Link>
  </section>;

  const canAct = session.leading && !offline && !busy && !waiting;
  const locating = session.mode === "locate";
  const selecting = locating && session.phase === "question" && canAct;
  const regions = session.geometry ?? [];
  const options = regions.filter(region => question?.choices.includes(region.id));
  const active = question?.active ?? undefined;
  const displayed = feedback ? feedback.selected ?? active : choice ?? active;
  const numberOf = (region?: string | null) => regions.find(item => item.id === region)?.number;
  const selectedNumber = numberOf(feedback?.selected);
  const correctNumber = numberOf(feedback?.correct_id);
  const firstText = t("Pierwsze próby", "First attempts") + " " + session.totals.first_hits + "/" + session.totals.first_total;

  function select(id: string) {
    setChoice(id);
    setOverlap([]);
  }
  async function finish() {
    if (!await confirm.ask({ title: t("Zakończyć rundę?", "Finish the round?"),
      consequence: t("Podsumowanie uwzględni już zapisane odpowiedzi.", "The summary will include recorded answers."),
      accept: t("Zakończ rundę", "Finish round"), cancel: t("Kontynuuj", "Continue") })) return;
    await send("finish");
  }
  return <section className="panel recall-player">
    {confirm.dialog}
    <h1 id="page-title" tabIndex={-1}>{modeLabel(session.mode, t)}</h1>
    <p>{firstText}{session.totals.retry_total > 0 &&
      " · " + t("Poprawione", "Repaired") + " " + session.totals.retry_hits + "/" + session.totals.retry_total}</p>
    <div className="recall-columns">
      {session.image && session.mode !== "description" &&
        <RecallMap image={session.image} frame={session.frame} regions={regions} t={t} selected={displayed} focused={focused}
          masked correct={feedback?.correct_id} revealed={feedback?.correct_id}
          statuses={feedback?.selected && feedback.selected !== feedback.correct_id ? { [feedback.selected]: "your-choice" } : undefined}
          choose={selecting ? ids => {
            const available = ids.filter(value => options.some(option => option.id === value));
            if (available.length === 1) select(available[0]);
            if (available.length > 1) { setOverlap(available); requestAnimationFrame(() => choiceHeading.current?.focus()); }
          } : undefined} />}
      <div>
        {!session.leading && <p role="status">{t("Rundę prowadzi inne logowanie. Możesz ją przejąć na tym urządzeniu.",
          "Another sign-in leads this round. You can take over on this device.")}{" "}
          <button type="button" disabled={offline || waiting || busy} onClick={() => void send("takeover")}>{t("Przejmij rundę", "Take over")}</button></p>}
        {session.phase === "retry" && <div>
          <h2 tabIndex={-1} ref={focus}>{t("Popraw błędy", "Retry mistakes")}</h2>
          <button type="button" disabled={!canAct} onClick={() => void send("next")}>{t("Rozpocznij poprawki", "Start retries")}</button>
        </div>}
        {question && <>
          <p>{session.retry ? t("Poprawka", "Retry") : t("Pytanie", "Question")} · {session.step}</p>
          <h2>{session.mode === "name" ? t("Nazwij obszar ", "Name region ") + question.number :
            locating ? t("Gdzie jest ", "Where is ") + question.prompt + "?" : question.prompt}</h2>
          {question.hint && <p role="status">{t("Pierwsza litera", "First letter")} · {question.hint}</p>}
          {session.phase === "question" && <form onSubmit={event => {
            event.preventDefault();
            if (!canAct || (locating ? !choice : !text.trim())) return;
            void send("answer", { step: session.step, ...(locating ? { choice } : { text }) });
          }}>
            {locating ? <>
              {overlap.length > 0 && <div className="recall-overlap">
                <h3 ref={choiceHeading} tabIndex={-1}>{t("Wybierz obszar na wspólnej granicy", "Choose a region at the shared boundary")}</h3>
                <RegionList regions={options.filter(item => overlap.includes(item.id))} t={t} choose={select} focus={setFocused} selected={choice} />
              </div>}
              <RegionList regions={options} t={t} selected={choice} focus={setFocused} choose={id => { if (selecting) select(id); }} />
            </> : <label className="recall-answer">{t("Twoja odpowiedź", "Your answer")}
              <input ref={textBox} type="text" enterKeyHint="done" autoComplete="off" autoCorrect="off" spellCheck={false}
                maxLength={512} value={text} readOnly={!canAct} onChange={event => setText(event.target.value)} />
            </label>}
            <div className="recall-actions">
              <button type="submit" className="primary" disabled={!canAct || (locating ? !choice : !text.trim())}>
                {t("Zatwierdź", "Submit")}</button>
              <button type="button" disabled={!canAct} onClick={() => void send("answer", { step: session.step, forgot: true })}>
                {t("Nie pamiętam", "I don't remember")}</button>
              <button type="button" disabled={!canAct || !question.can_hint || question.help_used}
                onClick={() => void send("hint")}>{t("Podpowiedź", "Hint")}</button>
            </div>
          </form>}
          {feedback && <>
            <h3 ref={focus} tabIndex={-1}>{feedback.correct ? (feedback.helped ? t("Trafienie z pomocą", "Correct with help") :
              t("Trafienie", "Correct")) : t("Brak trafienia", "Miss")}</h3>
            {locating && selectedNumber && selectedNumber !== correctNumber &&
              <p>{t("Twój wybór", "Your choice")} · {selectedNumber}</p>}
            <p>{locating ? t("Właściwe miejsce", "Correct region") + " · " + correctNumber : t("Odpowiedź", "Answer")} · {feedback.label}</p>
            <button type="button" className="primary" disabled={!canAct} onClick={() => void send("next")}>{t("Dalej", "Continue")}</button>
          </>}
        </>}
        {notice && <p role="status">{notice}</p>}
        {waiting && busy && <p role="status">{t("Oczekiwanie na zapis…", "Waiting for confirmation…")}</p>}
        {waiting && !busy && <button type="button" disabled={offline}
          onClick={() => { if (pending.current) void send(pending.current.action); }}>{t("Ponów zapis", "Retry save")}</button>}
        <div className="recall-actions">
          <button type="button" disabled={!canAct} onClick={() => void finish()}>{t("Zakończ rundę", "Finish round")}</button>
          <Link to={session.material_id ? "/material/" + session.material_id : "/library"}>{t("Wróć później", "Return later")}</Link>
        </div>
      </div>
    </div>
  </section>;
}
