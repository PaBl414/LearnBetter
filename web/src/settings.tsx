import { lockVault, offlineLogoutSnapshot, removeLogoutSnapshot, vaultContext, vaultPacks } from "./offlineVault";
import { SaveStatus } from "./pageStatus";
import { AccountSettings } from "./accountSettings";
import { randomUUID } from "./uuid";
import { Fragment, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { sessionFetch, resetSession, sessionNotice, api, envelope, HttpError, type Preferences, type Settings } from "./api";
import type { Translate } from "./i18n";

type Value = Preferences[keyof Preferences];
type Draft = Partial<Record<keyof Preferences, Value | null>>;
type Choice = [Value, string, string];
type Field = { key: keyof Preferences; pl: string; en: string; options?: Choice[]; type?: "check" | "text" | "volume" };
const numberOptions = (values: number[], unit: string): Choice[] =>
  values.map(value => [value, value + unit, value + unit]);

const groups: [string, string, Field[]][] = [
  ["Wygląd i język", "Appearance and language", [
    { key: "theme", pl: "Motyw", en: "Theme", options: [["system", "Systemowy", "System"], ["light", "Jasny", "Light"], ["dark", "Ciemny", "Dark"]] },
    { key: "language", pl: "Język", en: "Language", options: [["pl", "Polski", "Polish"], ["en", "Angielski", "English"]] },
  ]],
  ["Dostępność", "Accessibility", [
    { key: "text_size", pl: "Rozmiar tekstu", en: "Text size", options: numberOptions([100, 110, 125, 150, 175, 200], "%") },
    { key: "letter_spacing", pl: "Odstęp liter", en: "Letter spacing", options: numberOptions([0, 2, 4, 6], "%") },
    { key: "line_spacing", pl: "Odstęp wierszy", en: "Line spacing", options: numberOptions([150, 175, 200], "%") },
    { key: "reduce_motion", pl: "Ogranicz animacje", en: "Reduce motion", type: "check" },
    { key: "high_contrast", pl: "Wysoki kontrast", en: "High contrast", type: "check" },
    { key: "hide_time", pl: "Ukryj czas", en: "Hide time", type: "check" },
    { key: "hide_streak", pl: "Ukryj serie", en: "Hide streaks", type: "check" },
    { key: "letter_shortcuts", pl: "Skróty literowe", en: "Letter shortcuts", type: "check" },
  ]],
  ["Dźwięk", "Audio", [
    { key: "study_sounds", pl:"Dźwięki nauki", en:"Study sounds", type:"check" },
    { key: "volume", pl: "Głośność", en: "Volume", type: "volume" },
    { key: "front_voice", pl: "Głos pojęcia", en: "Front voice", type: "text" },
    { key: "back_voice", pl: "Głos definicji", en: "Back voice", type: "text" },
    { key: "front_speed", pl: "Tempo pojęcia", en: "Front speed", options: numberOptions([75, 100, 125, 150], "%") },
    { key: "back_speed", pl: "Tempo definicji", en: "Back speed", options: numberOptions([75, 100, 125, 150], "%") },
  ]],
];
const appearanceKeys: (keyof Preferences)[] = ["theme","text_size","letter_spacing","line_spacing","high_contrast","reduce_motion"];
const localFields = new Set(["text_size", "letter_spacing", "line_spacing", "reduce_motion",
  "high_contrast", "hide_time", "hide_streak", "volume", "study_sounds", "letter_shortcuts"]);

function PreferenceField({ field, value, change, clear, disabled, t }: {
  field: Field; value: Value; change: (value: Value) => void; clear?: () => void; disabled: boolean; t: Translate;
}) {
  const title = t(field.pl, field.en);
  return <div className="preference">
    <label>
      <span>{title}</span>
      {field.options ? <select disabled={disabled} value={String(value)} onChange={event => {
        const match = field.options?.find(option => String(option[0]) === event.target.value);
        if (match) change(match[0]);
      }}>{field.options.map(([key, pl, en]) => <option key={String(key)} value={String(key)}>{t(pl, en)}</option>)}</select>
        : field.type === "check" ? <input disabled={disabled} type="checkbox" checked={Boolean(value)} onChange={event => change(event.target.checked)} />
        : field.type === "volume" ? <input disabled={disabled} type="number" min="0" max="100" required value={Number(value)} onChange={event => change(event.target.valueAsNumber)} />
        : <input disabled={disabled} maxLength={80} value={String(value)} onChange={event => change(event.target.value)} />}
    </label>
    {clear && <button className="subtle" disabled={disabled} type="button" onClick={clear}>{t("Użyj globalnego", "Use global")}</button>}
  </div>;
}

function VoiceOptions({ side, value, speed, disabled, change, t }: {
  side: "front" | "back"; value: string; speed: number; disabled: boolean; change: (voice: string) => void; t: Translate;
}) {
  const models = useQuery({ queryKey: ["voices"], queryFn: () => api<Record<string, string[]>>("media/voices") });
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const clip = useRef<HTMLAudioElement>(null);
  const path = useRef<string | undefined>(undefined);
  useEffect(() => () => { if (path.current) URL.revokeObjectURL(path.current); }, []);
  const available = Object.values(models.data ?? {}).flat();
  async function sample(language: "pl" | "en") {
    setBusy(true); setNotice("");
    try {
      const voices = models.data?.[language] ?? [];
      if (!voices.length) return;
      const response = await sessionFetch("media/speech", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({
          language, speed, voice: voices.includes(value) ? value : "",
          text: language === "pl" ? "To jest przykładowe nagranie w LernBetter." : "This is a LernBetter voice sample.",
        }) });
      if (!response.ok || !clip.current) throw Error();
      const blob = await response.blob();
      if (!clip.current) return;
      if (path.current) URL.revokeObjectURL(path.current);
      path.current = URL.createObjectURL(blob);
      clip.current.src = path.current;
      await clip.current.play();
    } catch { setNotice(t("Nie udało się odtworzyć próbki.", "Could not play the sample.")); }
    finally { setBusy(false); }
  }
  return <div className="preference">
    <label>{side === "front" ? t("Głos pojęcia", "Term voice") : t("Głos definicji", "Definition voice")}
      <select value={value} disabled={disabled || models.isPending} onChange={event => change(event.target.value)}>
        <option value="">{t("Automatycznie według języka", "Automatic by language")}</option>
        {value && !available.includes(value) && <option value={value} disabled>{value} · {t("niedostępny", "unavailable")}</option>}
        {(["pl", "en"] as const).map(language => <optgroup key={language} label={language.toUpperCase()}>
          {(models.data?.[language] ?? []).map(voice => <option value={voice} key={voice}>{voice}</option>)}
        </optgroup>)}
      </select>
    </label>
    <div className="form-actions">{(["pl", "en"] as const).map(language => <button type="button" key={language}
      disabled={disabled || busy || !models.data?.[language]?.length} onClick={() => void sample(language)}>
      {t("Odsłuch", "Preview")} {language.toUpperCase()}
    </button>)}</div>
    <audio ref={clip} preload="none" />
    {notice && <p role="status">{notice}</p>}
  </div>;
}

export function SettingsPage({ settings, t, offline }: { settings: Settings; t: Translate; offline: boolean }) {
  const [logoutReview,setLogoutReview]=useState<{snapshot:Awaited<ReturnType<typeof offlineLogoutSnapshot>>; description:string}>();
  const [logoutError,setLogoutError]=useState("");
  const logoutLock=useRef(false);
  const [scope, setScope] = useState<"global" | "local">("global");
  const [drafts, setDrafts] = useState<Record<"global" | "local", Draft>>({ global: {}, local: {} });
  const [bases, setBases] = useState<Partial<Record<"global" | "local", number>>>({});
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<"saved" | "conflict" | "error" | undefined>();
  const [pending, setPending] = useState<{ key: string; command: ReturnType<typeof envelope> }>();
  const query = useQueryClient();
  const draft = drafts[scope];
  const readonly = scope === "global" && settings.role !== "edit";
  const revision = scope === "global" ? settings.global_revision : settings.local_revision;

  function change(key: keyof Preferences, value: Value | null) {
    setBases(previous => ({ ...previous, [scope]: previous[scope] ?? revision }));
    setDrafts(previous => ({ ...previous, [scope]: { ...previous[scope], [key]: value } }));
    setStatus(undefined);
  }
  const previewValue=(key:keyof Preferences)=>scope==="global" ? drafts.global[key]??settings.global[key] :
    drafts.local[key]===null ? settings.global[key] : drafts.local[key]??settings.local[key]??settings.global[key];
  const previewTheme=previewValue("theme")==="system"?(matchMedia("(prefers-color-scheme:dark)").matches?"dark":"light"):String(previewValue("theme"));
  function resetAppearance(){
    setDrafts(previous=>({...previous,[scope]:Object.fromEntries(Object.entries(previous[scope]).filter(([key])=>!appearanceKeys.includes(key as keyof Preferences)))}));
    if(Object.keys(draft).every(key=>appearanceKeys.includes(key as keyof Preferences)))setBases(previous=>({...previous,[scope]:undefined}));
    setStatus(undefined);
  }
  async function save() {
    setBusy(true);
    setStatus(undefined);
    const base = status === "conflict" ? revision : bases[scope] ?? revision;
    const key = JSON.stringify([scope, base, draft]);
    const command = pending?.key === key ? pending.command : envelope(settings, base);
    setPending({ key, command });
    try {
      const updated = await api<Settings>("preferences/" + scope, { ...command, values: draft });
      query.setQueryData(["preferences"], updated);
      void query.invalidateQueries({ queryKey: ["preferences"] });
      setDrafts(previous => ({ ...previous, [scope]: {} }));
      setBases(previous => ({ ...previous, [scope]: undefined }));
      setPending(undefined);
      setStatus("saved");
    } catch (error) {
      if (error instanceof HttpError && error.status === 409) {
        setStatus("conflict");
        void query.invalidateQueries({ queryKey: ["preferences"] });
      } else setStatus("error");
    } finally { setBusy(false); }
  }

  async function logout(remove=false){
    if(logoutLock.current)return;
    logoutLock.current=true;setLogoutError("");
    try{
      const result=await sessionFetch("auth/logout",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
      if(!result.ok)throw Error();
      lockVault();
      let kept=false;
      if(remove&&logoutReview?.snapshot){
        try{await removeLogoutSnapshot(logoutReview.snapshot);}catch{kept=true;}
      }
      // Only remove unencrypted drafts for the authenticated account.
      try{for(const key of Object.keys(localStorage))if(key.startsWith("lernbetter/editor/"+settings.installation_id+"/")||key.startsWith("lernbetter.exam."+settings.installation_id+"."))localStorage.removeItem(key);}catch{/* Optional recovery storage. */}
      if(kept)window.alert(t("Pakiety zmieniły się podczas wylogowania. Zachowano zaszyfrowaną kopię.","Packs changed during sign-out. The encrypted copy was kept."));
      resetSession(true);
    }catch{
      lockVault();
      setLogoutError(t("Zablokowano pakiety lokalne. Nie potwierdzono wylogowania na serwerze. Ponów po połączeniu.","Local packs locked. Server sign-out was not confirmed. Retry when connected."));
    }finally{logoutLock.current=false;}
  }
  async function requestLogout(){
    if(!settings.session_context||!isSecureContext){await logout();return;}
    try{
      const snapshot=await offlineLogoutSnapshot(settings.installation_id);
      if(!snapshot){await logout();return;}
      let description=t("Pakiety są zablokowane. Nie udało się sprawdzić niewysłanych zmian.","Packs are locked. Unsynced changes could not be checked.");
      if(vaultContext()?.account===settings.installation_id){
        const packs=await vaultPacks();
        const count=packs.reduce((sum,pack)=>sum+pack.events.filter(event=>!pack.outcomes.some(outcome=>outcome.id===event.id)).length,0);
        description=t("Pakiety","Packs")+": "+packs.length+" · "+t("Niewysłane zdarzenia","Unsynced events")+": "+count;
      }
      setLogoutReview({snapshot,description});
    }catch{setLogoutReview({snapshot:null,description:t("Nie udało się sprawdzić lokalnych pakietów.","Could not inspect local packs.")});}
  }
  return <>
    <h1 id="page-title" tabIndex={-1}>{t("Ustawienia", "Settings")}</h1>
    <button type="button" onClick={()=>void requestLogout()}>{t("Wyloguj się", "Sign out")}</button>
    {logoutError&&<p role="alert">{logoutError}</p>}
    {logoutReview&&<section className="panel" aria-label={t("Wylogowanie","Sign out")}>
      <p>{logoutReview.description}</p>
      <div className="form-actions"><button className="primary" onClick={()=>void logout()}>{t("Wyloguj i zablokuj pakiety","Sign out and lock packs")}</button>
      <Link to="/offline">{t("Najpierw synchronizuj","Sync first")}</Link>
      {logoutReview.snapshot&&<button onClick={()=>{if(window.confirm(t("Usunąć lokalną kopię po wylogowaniu? Niewysłane odpowiedzi mogą przepaść.","Delete the local copy after sign-out? Unsynced answers may be lost.")))void logout(true);}}>{t("Usuń lokalną kopię po wylogowaniu","Delete local copy after sign-out")}</button>}
      <button onClick={()=>setLogoutReview(undefined)}>{t("Anuluj","Cancel")}</button></div>
    </section>}
    <div className="segmented" aria-label={t("Zakres ustawień", "Settings scope")}>
      <button aria-pressed={scope === "global"} disabled={busy} onClick={() => { setScope("global"); setStatus(undefined); }}>{t("Globalne", "Global")}</button>
      <button aria-pressed={scope === "local"} disabled={busy} onClick={() => { setScope("local"); setStatus(undefined); }}>{t("To urządzenie", "This device")}</button>
    </div>
    {readonly && <p>{t("Zmiany globalne wymagają dostępu do edycji.", "Global changes require edit access.")}</p>}
    <form onSubmit={event => { event.preventDefault(); void save(); }}>
      <div className="panel settings-sections">{groups.map(([pl, en, fields]) => {
        const visible = scope === "local" ? fields.filter(field => localFields.has(field.key)) : fields;
        return visible.length > 0 && <Fragment key={pl}><fieldset className="settings-group">
          <legend>{t(pl, en)}</legend>
          {visible.map(field => {
            const override = scope === "local" ? settings.local[field.key] : undefined;
            const edited = draft[field.key];
            const value = edited === null ? settings.global[field.key] : edited ?? override ?? settings.global[field.key];
            if (field.key === "front_voice" || field.key === "back_voice") {
              const side = field.key === "front_voice" ? "front" : "back";
              const speedKey = side === "front" ? "front_speed" : "back_speed";
              return <VoiceOptions key={field.key} side={side} value={String(value)} t={t}
                speed={Number(draft[speedKey] ?? settings.global[speedKey])}
                disabled={readonly || busy || offline} change={voice => change(field.key, voice)} />;
            }
            return <PreferenceField key={field.key} field={field} t={t} value={value}
              disabled={readonly || busy} change={value => change(field.key, value)}
              clear={scope === "local" && (edited !== undefined ? edited !== null : override !== undefined)
                ? () => change(field.key, null) : undefined} />;
          })}
        </fieldset>{pl==="Dostępność"&&<section className="appearance-preview-panel">
        <div className="title-row"><h2>{t("Podgląd wyglądu","Appearance preview")}</h2><button type="button" disabled={readonly||busy||!appearanceKeys.some(key=>key in draft)} onClick={resetAppearance}>{t("Przywróć zapisany wygląd","Restore saved appearance")}</button></div>
        <div className="appearance-preview" data-preview-theme={previewTheme} data-preview-contrast={Boolean(previewValue("high_contrast"))} data-preview-motion={Boolean(previewValue("reduce_motion"))}
          style={{fontSize:Number(previewValue("text_size"))/(settings.local.text_size??settings.global.text_size)+"rem",letterSpacing:Number(previewValue("letter_spacing"))/100+"em",lineHeight:Number(previewValue("line_spacing"))/100}}>
          <strong>{t("Przykładowa fiszka","Example card")}</strong><p>{t("Stolica Polski","Capital of Poland")}</p><div className="preview-definition">{t("Warszawa","Warsaw")}</div>
          <div className="form-actions"><span className="preview-button">{t("Dalej","Next")}</span><span className="preview-correct">✓ {t("Poprawna odpowiedź","Correct answer")}</span></div>
        </div>
      </section>}</Fragment>;
      })}</div>
      <div className="form-actions">
        <button className="primary" disabled={busy || offline || readonly || !Object.keys(draft).length}>
          {busy ? t("Zapisuję…", "Saving…") : status === "conflict" ? t("Zapisz mój szkic", "Save my draft") : t("Zapisz ustawienia", "Save settings")}
        </button>
        <SaveStatus t={t} phase={status==="error"?"unknown":status}/>
      </div>
    </form>
    <details className="panel"><summary>{t("Instalacja modeli głosu", "Install voice models")}</summary>
      <p>{t("Uruchom odpowiednie polecenie w katalogu LernBetter na komputerze z serwerem. Pobieranie modeli jest ręczne.",
        "Run the command in the LernBetter directory on the server computer. Models are downloaded manually.")}</p>
      <p>Windows</p><pre>{".\\.venv\\Scripts\\python.exe -m piper.download_voices --download-dir voices pl_PL-gosia-medium en_US-ljspeech-medium"}</pre>
      <p>Linux</p><pre>.venv-linux/bin/python -m piper.download_voices --download-dir voices pl_PL-gosia-medium en_US-ljspeech-medium</pre>
    </details>
    {!!settings.session_context && <AccountSettings t={t} offline={offline} />}
    <p><Link to="/notifications">{t("Powiadomienia", "Notifications")}</Link> · <a href="/diagnostics">{t("Diagnostyka dźwięku", "Audio diagnostics")}</a></p>
  </>;
}
