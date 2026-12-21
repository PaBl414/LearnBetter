import { ConfirmDialog } from "./accessibility";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, errorMessage, HttpError, resetSession, sessionFetch, sessionNotice } from "./api";
import { fileBase64 } from "./cardMedia";
import type { Translate } from "./i18n";
import { randomUUID } from "./uuid";

type Session = { id: string; label: string; current: boolean; seen: number; expires: number };
type Security = { sessions: Session[]; recovery_expires: number | null };
type Storage = { used: number; limit: number; categories: { media: number; content: number };
  attachments: { digest: string; bytes: number; refs: number; cards: number; material_id?: string | null }[] };
type Recovery = { code: string; expires: number };
type Attachment = {digest:string;bytes:number;refs:number;kind:string;blocked:string|null};
type Release = {count:number;before:number;after:number;released:number;token:string};
type ImportPreview = {sets:number;cards:number;documents:number;attempts:number;media:number;projected:number;limit:number;fits:boolean};
type Login = {ip:string;day:number;count:number;last:number};

const date = (value: number) => new Date(value * 1000).toLocaleString();
const bytes = (value: number) => value.toLocaleString() + " B";

function signOut() {
  try { localStorage.setItem(sessionNotice, randomUUID()); } catch { /* Optional cross-tab signal. */ }
  resetSession(true);
}

export function AccountSettings({ t, offline }: { t: Translate; offline: boolean }) {
  const security = useQuery({ queryKey: ["account-sessions"], queryFn: () => api<Security>("auth/sessions") });
  const storage = useQuery({ queryKey: ["account-storage"], queryFn: () => api<Storage>("account/storage") });
  const [historyOpen,setHistoryOpen]=useState(false);
  const history=useQuery({queryKey:["account-login-history"],queryFn:()=>api<Login[]>("auth/login-history"),enabled:historyOpen});
  const [showIPs,setShowIPs]=useState(false);
  const [kind,setKind]=useState("all"),[minimum,setMinimum]=useState(0),[removable,setRemovable]=useState(false),[page,setPage]=useState(1);
  const [storageOpen,setStorageOpen]=useState(false);
  const attachments=useQuery({queryKey:["account-attachments",kind,minimum,removable,page],enabled:storageOpen,
    queryFn:()=>api<{items:Attachment[];total:number}>("account/attachments?"+new URLSearchParams({kind,minimum:String(minimum),removable:String(removable),page:String(page)}))});
  const [selected,setSelected]=useState<string[]>([]),[release,setRelease]=useState<Release>();
  const [importPreview,setImportPreview]=useState<ImportPreview>();
  const transferForm=useRef<HTMLFormElement>(null), transferOpen=useRef(false);
  const [working, setWorking] = useState(false);
  const [notice, setNotice] = useState("");
  const [recovery, setRecovery] = useState<Recovery>();
  const [deadline,setDeadline]=useState(0),[seconds,setSeconds]=useState(0),[hidden,setHidden]=useState(document.hidden);
  const recoveryOpen=useRef(false),recoveryEpoch=useRef(0);
  const printAllowed=useRef(false);
  useEffect(()=>{
    const tick=()=>{setHidden(document.hidden);const left=Math.max(0,Math.ceil((deadline-Date.now())/1000));setSeconds(left);if(!left)setRecovery(undefined);};
    tick();
    const timer=window.setInterval(tick,1000);
    document.addEventListener("visibilitychange",tick);
    const before=()=>document.body.classList.toggle("print-recovery",printAllowed.current);
    const after=()=>{printAllowed.current=false;document.body.classList.remove("print-recovery");};
    window.addEventListener("beforeprint",before);window.addEventListener("afterprint",after);
    return()=>{clearInterval(timer);document.removeEventListener("visibilitychange",tick);window.removeEventListener("beforeprint",before);window.removeEventListener("afterprint",after);after();};
  },[deadline]);
  const disabled = working || offline;
  const expiration = security.data?.recovery_expires;
  const expiresSoon = expiration && expiration - Date.now() / 1000 < 30 * 86400;

  async function perform(task: () => Promise<void>) {
    setWorking(true);
    setNotice("");
    try { await task(); }
    catch (error) {
      setNotice(errorMessage(error, t) ?? (error instanceof HttpError && error.status === 403
          ? t("Sprawdź aktualne hasło.", "Check your current password.")
          : error instanceof HttpError && (error.status === 409 || error.status === 422) && !/^\d+$/.test(error.message)
            ? error.message : t("Operacja się nie udała.", "The action failed.")));
    } finally { setWorking(false); }
  }

  function passwordForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const password = values.get("password");
    if (password !== values.get("confirmation")) {
      setNotice(t("Nowe hasła muszą być jednakowe.", "The new passwords must match."));
      return;
    }
    const current = values.get("current");
    form.reset();
    void perform(async () => { await api("auth/password", { current, password }); signOut(); });
  }

  function transfer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const password = fields.get("password");
    const file = fields.get("archive");
    const action=(event.nativeEvent as SubmitEvent).submitter?.getAttribute("value");
    const importing = action==="preview"||action==="import";
    if (importing && (!(file instanceof File) || !file.size)) {
      setNotice(t("Najpierw wybierz plik archiwum.", "Select an archive first."));
      return;
    }
    if (importing && file instanceof File && file.size > 64 * 1024 ** 2) {
      setNotice(t("Archiwum może mieć do 64 MiB.", "The archive can be up to 64 MiB."));
      return;
    }
    if(action==="import"&&!importPreview?.fits) return;
    void perform(async () => {
      if (importing && file instanceof File) {
        const payload={password,content:await fileBase64(file)};
        if(action==="preview"){
          const report=await api<ImportPreview>("account/import/preview",payload);
          if(transferOpen.current)setImportPreview(report);
        } else {
          await api("account/import",payload);
          form.reset();setImportPreview(undefined);signOut();
        }
        return;
      }
      const result = await sessionFetch("account/export", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password }) });
      if (!result.ok) {
        const problem = await result.json().catch(() => ({}));
        throw new HttpError(result.status, problem.detail);
      }
      const url = URL.createObjectURL(await result.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "LernBetter-library.lblibrary";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      form.reset();
    });
  }

  return <>
    {expiresSoon && <p>{t("Kod wkrótce wygaśnie. Wygeneruj nowy.", "Your code will expire soon. Generate a new one.")}</p>}
    <details className="panel" onToggle={event=>{recoveryOpen.current=event.currentTarget.open;if(!recoveryOpen.current){recoveryEpoch.current++;setRecovery(undefined);}}}><summary>{t("Hasło i odzyskiwanie konta", "Password and account recovery")}</summary>
      <form className="catalog-form" onSubmit={passwordForm}>
        <label>{t("Aktualne hasło", "Current password")}<input type="password" name="current" required minLength={12} maxLength={128} autoComplete="current-password" /></label>
        <label>{t("Nowe hasło", "New password")}<input type="password" name="password" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
        <label>{t("Powtórz hasło", "Repeat the password")}<input type="password" name="confirmation" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
        <p>{t("Zmiana hasła odłącza wszystkie urządzenia i unieważnia kod odzyskiwania.", "Changing the password signs out all devices and cancels the recovery code.")}</p>
        <button disabled={disabled}>{t("Zmień hasło", "Change password")}</button>
      </form>
      <p>{expiration ? t("Kod ważny do", "Code valid until") + " " + date(expiration)
        : t("Brak aktywnego kodu odzyskiwania.", "There is no active recovery code.")}</p>
      <form className="catalog-form" onSubmit={event => {
        event.preventDefault();
        const form = event.currentTarget;
        const current = new FormData(form).get("current");
        form.reset();
        void perform(async () => {
          const epoch=recoveryEpoch.current;
          const secret=await api<Recovery>("auth/recovery-code", { current });
          if(recoveryOpen.current&&epoch===recoveryEpoch.current){setDeadline(Date.now()+120000);setSeconds(120);setRecovery(secret);}
          void security.refetch();
        });
      }}>
        <label>{t("Potwierdź aktualne hasło", "Confirm your current password")}<input type="password" name="current"
          required minLength={12} maxLength={128} autoComplete="current-password" /></label>
        <button disabled={disabled}>{t("Wygeneruj nowy kod odzyskiwania", "Generate a new recovery code")}</button>
      </form>
      {recovery && seconds>0 && <div>
        <p>{t("Kod zostanie ukryty za","Code will be hidden in")} {seconds}s. {t("Ukrycie nie unieważnia kodu.","Hiding does not revoke the code.")}</p>
        <p>{t("Zapisz kod. Po zamknięciu tego widoku nie zobaczysz go ponownie. Trzymaj go poza urządzeniem.", "Save this code. It will not be shown again after leaving this page. Keep it off this device.")}</p>
        <section className="recovery-print"><p>LernBetter · {t("Kod odzyskiwania", "Recovery code")}</p>
          {!hidden && <code>{recovery.code}</code>}<p>{t("Ważny do", "Valid until")} {date(recovery.expires)}</p>
        </section>
        <div className="form-actions">
          <button type="button" onClick={() => {
            if(hidden||Date.now()>=deadline)return;
            printAllowed.current=true;document.body.classList.add("print-recovery");
            try { window.print(); } finally { printAllowed.current=false;document.body.classList.remove("print-recovery"); }
          }}>{t("Drukuj kod", "Print code")}</button>
          <button type="button" onClick={()=>{if(Date.now()<deadline)setDeadline(Date.now()+120000);}}>{t("Potrzebuję więcej czasu","More time")}</button>
          <button type="button" onClick={() => setRecovery(undefined)}>{t("Ukryj kod", "Hide code")}</button>
        </div>
      </div>}
    </details>
    <details className="panel" id="my-devices"><summary>{t("Moje urządzenia", "My devices")}</summary>
      {security.isError && <p role="alert">{t("Nie można wczytać sesji.", "Could not load sessions.")}</p>}
      <ul>{security.data?.sessions.map(session => <li key={session.id}>
        <strong>{session.current ? t("To urządzenie", "This device") : session.label || t("Inne urządzenie", "Other device")}</strong>
        <p>{t("Ostatnia aktywność", "Last active")} {date(session.seen)} · {t("Ważna do", "Expires")} {date(session.expires)}</p>
        <form className="form-actions" onSubmit={event => {
          event.preventDefault();
          const label = new FormData(event.currentTarget).get("label");
          void perform(async () => { await api("auth/sessions", { action: "label", target: session.id, label }); await security.refetch(); });
        }}>
          <label>{t("Etykieta", "Label")}<input name="label" defaultValue={session.label} maxLength={48} /></label>
          <button disabled={disabled}>{t("Zapisz etykietę", "Save label")}</button>
          {!session.current && <button type="button" disabled={disabled} onClick={() => void perform(async () => {
            await api("auth/sessions", { action: "revoke", target: session.id }); await security.refetch();
          })}>{t("Odłącz", "Sign out")}</button>}
        </form>
      </li>)}</ul>
      <button disabled={disabled || (security.data?.sessions.length ?? 0) <= 1} onClick={() => void perform(async () => {
        await api("auth/sessions", { action: "others" }); await security.refetch();
      })}>{t("Odłącz wszystkie pozostałe urządzenia", "Sign out all other devices")}</button>
    </details>
    <details className="panel" onToggle={event=>{setHistoryOpen(event.currentTarget.open);setShowIPs(false);}}>
      <summary>{t("Historia logowań (30 dni)","Login history (30 days)")}</summary>
      <button onClick={()=>setShowIPs(!showIPs)}>{showIPs?t("Ukryj IP","Hide IP"):t("Pokaż IP","Show IP")}</button>
      <a href="#my-devices" onClick={()=>{const node=document.getElementById("my-devices") as HTMLDetailsElement|null;if(node)node.open=true;}}>{t("Moje urządzenia","My devices")}</a>
      {history.isError&&<p role="alert">{t("Nie można wczytać historii","Could not load history")}</p>}
      <ul>{history.data?.map(row=><li key={row.day+":"+row.ip}>{date(row.last)} · {row.count} {t("logowań","sign-ins")} · {showIPs?row.ip:"••••"}</li>)}</ul>
    </details>
    <details className="panel" onToggle={event => {setStorageOpen(event.currentTarget.open);if(event.currentTarget.open)void storage.refetch();else{setRelease(undefined);setSelected([]);}}}>
      <summary>{t("Miejsce na koncie", "Account storage")}</summary>
      {storage.data && <>
        <p>{bytes(storage.data.used)} / {bytes(storage.data.limit)}</p>
        <p>{t("Treść", "Content")} · {bytes(storage.data.categories.content)} · {t("Załączniki", "Attachments")} · {bytes(storage.data.categories.media)}</p>
        {storage.data.used > storage.data.limit && <p>{t("Możesz się uczyć i usuwać dane. Zapisy zwiększające rozmiar są wstrzymane.", "You can study and delete items. Saves that increase usage are blocked.")}</p>}
        <h3>{t("Załączniki","Attachments")}</h3>
        <div className="form-actions">
          <label>{t("Rodzaj","Type")}<select value={kind} onChange={event=>{setKind(event.target.value);setPage(1);}}>
            {["all","image","audio","document","other"].map((k,i)=><option key={k} value={k}>{[t("Wszystkie","All"),t("Obrazy","Images"),t("Nagrania","Audio"),t("Dokumenty","Documents"),t("Inne","Other")][i]}</option>)}</select></label>
          <label>{t("Minimalny rozmiar (B)","Minimum size (B)")}<input type="number" min={0} value={minimum} onChange={event=>{setMinimum(Math.max(0,Number(event.target.value)||0));setPage(1);}}/></label>
          <label><input type="checkbox" checked={removable} onChange={event=>{setRemovable(event.target.checked);setPage(1);}}/>{t("Można usunąć","Removable")}</label>
        </div>
        <ul>{attachments.data?.items.map(item=><li key={item.digest}><label><input type="checkbox"
          disabled={!!item.blocked||disabled||(!selected.includes(item.digest)&&selected.length>=50)}
          checked={selected.includes(item.digest)} onChange={event=>{setRelease(undefined);setSelected(current=>event.target.checked?[...current,item.digest]:current.filter(id=>id!==item.digest));}}/>
          {bytes(item.bytes)} · {item.refs} {t("odwołania","references")} · {item.kind}
          {item.blocked&&" · "+({card_media:t("Fiszka","Flashcard"),source:t("Dokument","Document"),live_media:t("Pokój LAN","LAN room"),editor_draft:t("Szkic","Draft"),session:t("Aktywna sesja","Active session"),flashcard_player:t("Sesja fiszek","Flashcard session"),studio_item:t("Pracownia","Studio"),studio_job:t("Zadanie Pracowni","Studio job"),offline_pack:t("Pakiet offline","Offline pack")}[item.blocked]??t("Używany","In use"))}</label></li>)}</ul>
        <div className="form-actions"><button disabled={page<=1} onClick={()=>setPage(page-1)}>{t("Wstecz","Previous")}</button>
          <span>{page} / {Math.max(1,Math.ceil((attachments.data?.total??0)/25))}</span>
          <button disabled={page*25>=(attachments.data?.total??0)} onClick={()=>setPage(page+1)}>{t("Dalej","Next")}</button>
          <button disabled={disabled||!selected.length} onClick={()=>void perform(async()=>setRelease(await api<Release>("account/storage/release",{digests:selected})))}>{t("Zwolnij miejsce","Free space")} ({selected.length})</button>
        </div>
        {release&&<ConfirmDialog request={{title:t("Zwolnij miejsce","Free space"),consequence:<p>{release.count} {t("plików","files")} · {bytes(release.before)} → {bytes(release.after)} ({bytes(release.released)})</p>,accept:t("Usuń wybrane pliki","Delete selected files"),cancel:t("Anuluj","Cancel")}} onCancel={()=>setRelease(undefined)} onConfirm={()=>void perform(async()=>{try{await api("account/storage/release",{digests:selected,token:release.token});setSelected([]);}finally{setRelease(undefined);await storage.refetch();await attachments.refetch();}})}/>}
        {attachments.isError&&<p role="alert">{t("Nie można wczytać plików","Could not load files")}</p>}
      </>}
      {storage.isError && <p role="alert">{t("Nie można wczytać zużycia.", "Could not load usage.")}</p>}
    </details>
    <details className="panel" onToggle={event=>{transferOpen.current=event.currentTarget.open;if(!transferOpen.current){transferForm.current?.reset();setImportPreview(undefined);}}}><summary>{t("Przenieś bibliotekę", "Transfer library")}</summary>
      <p>{t("Ustaw osobne hasło archiwum. Wybierz plik tylko podczas wczytywania do pustej biblioteki.",
        "Set a separate archive password. Select a file only when importing into an empty library.")}</p>
      <form ref={transferForm} className="catalog-form" onSubmit={transfer} onChange={()=>setImportPreview(undefined)}>
        <label>{t("Hasło archiwum", "Archive password")}<input name="password" type="password" required minLength={12} maxLength={128}
          autoComplete="off" /></label>
        <label>{t("Wczytaj plik .lblibrary", "Select a .lblibrary file to import")}<input name="archive" type="file" accept=".lblibrary" /></label>
        <div className="form-actions">
          <button value="export" disabled={disabled}>{t("Pobierz zaszyfrowaną kopię", "Download encrypted copy")}</button>
          <button value="preview" disabled={disabled}>{t("Sprawdź archiwum","Preview archive")}</button>
          {importPreview&&<><p>{t("Zestawy","Sets")}: {importPreview.sets} · {t("Fiszki","Cards")}: {importPreview.cards} · {t("Dokumenty","Documents")}: {importPreview.documents} · {t("Próby","Attempts")}: {importPreview.attempts} · {bytes(importPreview.projected)} / {bytes(importPreview.limit)}</p>
          <p>{importPreview.fits?t("Import odłączy wszystkie sesje.","Import signs out all devices."):t("Brak wystarczającego miejsca.","Not enough storage.")}</p>
          <button value="import" disabled={disabled||!importPreview.fits}>{t("Zaimportuj i wyloguj","Import and sign out")}</button></>}
        </div>
      </form>
    </details>
    {notice && <p role="alert">{notice}</p>}
  </>;
}
