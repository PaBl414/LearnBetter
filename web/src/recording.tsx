import { randomUUID } from "./uuid";
import { useEffect, useRef, useState } from "react";
import { api, sessionFetch } from "./api";
import type { Translate } from "./i18n";

export type MediaLanguage = "auto" | "pl" | "en";
type Draft = { id: string; installation: string; extension: "webm" | "m4a"; language: MediaLanguage; created: number };
type Chunk = { id: string; index: number; blob: Blob };
type Upload = { id: string | null; next: number };
const maxBytes = 32 * 1024 * 1024;
const chunkBytes = 1024 * 1024;
let storage: Promise<IDBDatabase> | undefined;

function openStorage() {
  storage ??= new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open("lernbetter-recordings", 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore("drafts", { keyPath: "id" });
      request.result.createObjectStore("chunks", { keyPath: ["id", "index"] }).createIndex("draft", "id");
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  return storage;
}

async function transaction<T>(names: string | string[], mode: IDBTransactionMode, action: (tx: IDBTransaction) => IDBRequest<T>) {
  const database = await openStorage();
  return new Promise<T>((resolve, reject) => {
    const tx = database.transaction(names, mode);
    const result = action(tx);
    tx.oncomplete = () => resolve(result.result);
    tx.onabort = () => reject(tx.error);
  });
}

const chunksOf = (id: string) => transaction<Chunk[]>("chunks", "readonly", tx =>
  tx.objectStore("chunks").index("draft").getAll(id));
const route = (id: string) => "documents/recordings/" + id;

async function sendChunk(chunk: Chunk) {
  const response = await sessionFetch(route(chunk.id) + "/chunks/" + chunk.index, {
    method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: chunk.blob,
  });
  if (!response.ok) throw Error("Recording chunk upload failed");
}

export function LanguageSelect({ value, change, t }: { value: MediaLanguage; change: (value: MediaLanguage) => void; t: Translate }) {
  return <label>{t("Język odczytu", "Reading language")}<select value={value}
    onChange={event => change(event.target.value as MediaLanguage)}>
    <option value="auto">{t("Automatyczny", "Automatic")}</option>
    <option value="pl">{t("Polski", "Polish")}</option>
    <option value="en">{t("Angielski", "English")}</option>
  </select></label>;
}

export function Recorder({ installation, offline, onSaved, t, privateMode = false }: {
  installation: string; offline: boolean; onSaved: (id: string) => void; t: Translate;
  privateMode?: boolean;
}) {
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [state, setState] = useState<"idle" | "starting" | "recording" | "paused" | "stopping">("idle");
  const [saving, setSaving] = useState(false);
  const [language, setLanguage] = useState<MediaLanguage>("auto");
  const [message, setMessage] = useState("");
  const recorder = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const mounted = useRef(false);
  const upload = useRef<Promise<void>>(Promise.resolve());
  const failed = useRef(false);
  const privateDrafts = useRef(new Map<string, { draft: Draft; chunks: Chunk[] }>());

  async function refresh() {
    const records = privateMode ? [...privateDrafts.current.values()].map(item => item.draft) :
      await transaction<Draft[]>("drafts", "readonly", tx => tx.objectStore("drafts").getAll());
    if (mounted.current) setDrafts(records.filter(draft => draft.installation === installation).sort((a, b) => b.created - a.created));
  }

  useEffect(() => {
    mounted.current = true;
    void refresh().catch(() => setMessage(t("Pamięć nagrań w przeglądarce jest niedostępna.", "Browser recording storage is unavailable.")));
    return () => {
      mounted.current = false;
      if (recorder.current && recorder.current.state !== "inactive") recorder.current.stop();
      streamRef.current?.getTracks().forEach(track => track.stop());
    };
  }, [installation, privateMode]);

  function stop() {
    if (recorder.current?.state === "inactive" || !recorder.current) return;
    setState("stopping");
    recorder.current.stop();
  }

  async function start() {
    setState("starting");
    setMessage("");
    try {
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") throw Error();
      let limit = maxBytes;
      if (privateMode) {
        const storage = await api<{ limit: number; used: number }>("account/storage");
        limit = Math.min(maxBytes, storage.limit - storage.used - 4096);
        if (limit < chunkBytes) {
          setState("idle");
          setMessage(t("Za mało miejsca na nagranie na koncie.", "The account has too little space for a recording."));
          return;
        }
      }
      const type = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find(item => MediaRecorder.isTypeSupported(item));
      if (!type) throw Error();
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      if (!mounted.current) { stream.getTracks().forEach(track => track.stop()); return; }
      const current = new MediaRecorder(stream, { mimeType: type, audioBitsPerSecond: 64000 });
      const draft: Draft = { id: randomUUID(), installation, language, created: Date.now(),
        extension: type.startsWith("audio/webm") ? "webm" : "m4a" };
      if (privateMode) privateDrafts.current.set(draft.id, { draft, chunks: [] });
      else await transaction("drafts", "readwrite", tx => tx.objectStore("drafts").put(draft));
      if (!mounted.current) { stream.getTracks().forEach(track => track.stop()); return; }
      recorder.current = current;
      failed.current = offline;
      upload.current = Promise.resolve();
      let writes = Promise.resolve();
      let index = 0;
      let bytes = 0;
      let localFailure = false;
      current.ondataavailable = ({ data }) => {
        if (!data.size || localFailure) return;
        if (bytes + data.size > limit || index + Math.ceil(data.size / chunkBytes) > 4096) {
          setMessage(t("Osiągnięto limit nagrania. Możesz wysłać dotychczasowe partie.", "Recording limit reached. You can upload the saved chunks."));
          stop();
          return;
        }
        bytes += data.size;
        for (let offset = 0; offset < data.size; offset += chunkBytes) {
          const chunk: Chunk = { id: draft.id, index: index++, blob: data.slice(offset, offset + chunkBytes) };
          writes = writes.then(async () => {
            if (localFailure) return;
            if (privateMode) privateDrafts.current.get(draft.id)?.chunks.push(chunk);
            else await transaction("chunks", "readwrite", tx => tx.objectStore("chunks").put(chunk));
            upload.current = upload.current.then(async () => {
              if (failed.current) return;
              if (chunk.index === 0) await api(route(draft.id) + "/start", { extension: draft.extension, language: draft.language });
              await sendChunk(chunk);
            }).catch(() => {
              failed.current = true;
              if (mounted.current) setMessage(t("Wysyłanie przerwane. Zapisane partie można wysłać ponownie.",
                "Upload interrupted. Saved chunks can be uploaded again."));
            });
          }).catch(() => {
            localFailure = true;
            if (mounted.current) {
              setMessage(t("Brak miejsca na dalszy zapis nagrania.", "No space for additional recording data."));
              stop();
            }
          });
        }
      };
      current.onstop = () => {
        void writes.then(async () => {
          stream.getTracks().forEach(track => track.stop());
          if (recorder.current === current) recorder.current = null;
          if (mounted.current) {
            setState("idle");
            await refresh();
          }
        }).catch(() => setMessage(t("Nie można odczytać zapisu nagrania.", "Could not read the saved recording.")));
      };
      function interrupted() {
        if (!mounted.current || recorder.current !== current) return;
        setMessage(t("Mikrofon przerwany. Możesz wysłać zapisane partie.", "Microphone interrupted. You can upload the saved chunks."));
        stop();
      }
      current.onerror = interrupted;
      stream.getAudioTracks().forEach(track => track.addEventListener("ended", interrupted));
      current.start(2000);
      setState("recording");
    } catch {
      streamRef.current?.getTracks().forEach(track => track.stop());
      if (mounted.current) {
        setState("idle");
        setMessage(t("Nie można rozpocząć nagrywania. Sprawdź dostęp do mikrofonu i pamięci przeglądarki.",
          "Could not start recording. Check microphone and browser storage access."));
      }
    }
  }

  async function forget(draft: Draft) {
    if (privateMode) {
      privateDrafts.current.delete(draft.id);
      await refresh();
      return;
    }
    await transaction(["drafts", "chunks"], "readwrite", tx => {
      tx.objectStore("chunks").delete(IDBKeyRange.bound([draft.id, 0], [draft.id, 4096]));
      return tx.objectStore("drafts").delete(draft.id);
    });
    await refresh();
  }

  async function save(draft: Draft) {
    setSaving(true);
    setMessage("");
    try {
      await upload.current;
      const chunks = privateMode ? (privateDrafts.current.get(draft.id)?.chunks ?? []) : await chunksOf(draft.id);
      if (!chunks.length) {
        await forget(draft);
        setMessage(t("Nagranie nie zawiera dźwięku.", "The recording contains no audio."));
        return;
      }
      const server = await api<Upload>(route(draft.id) + "/start", { extension: draft.extension, language: draft.language });
      for (const chunk of server.id ? [] : chunks.slice(server.next)) await sendChunk(chunk);
      const result = server.id ? { id: server.id } :
        await api<{ id: string }>(route(draft.id) + "/finish", { count: chunks.length });
      await forget(draft);
      onSaved(result.id);
    } catch {
      setMessage(t("Nie udało się wysłać nagrania. Partie są zapisane w przeglądarce.", "Recording upload failed. Chunks are saved in the browser."));
    } finally { setSaving(false); }
  }

  return <section className="panel catalog-form">
    <h2>{t("Notatka z mikrofonu", "Microphone note")}</h2>
    {privateMode && <p>{t("Pozostaw kartę otwartą do końca przesyłania nagrania.", "Keep this tab open until the recording upload finishes.")}</p>}
    <fieldset className="document-options" disabled={state !== "idle" || saving}>
      <LanguageSelect value={language} change={setLanguage} t={t} />
    </fieldset>
    <div className="form-actions">
      {state === "idle" && <button type="button" disabled={saving || privateMode && offline} onClick={() => void start()}>{t("Nagraj", "Record")}</button>}
      {state === "recording" && <button type="button" onClick={() => {
        recorder.current?.requestData(); recorder.current?.pause(); setState("paused");
      }}>{t("Pauza", "Pause")}</button>}
      {state === "paused" && <button type="button" onClick={() => {
        recorder.current?.resume(); setState("recording");
      }}>{t("Wznów nagrywanie", "Resume recording")}</button>}
      {(state === "recording" || state === "paused") && <button type="button" onClick={stop}>{t("Zakończ nagranie", "Stop recording")}</button>}
    </div>
    {state === "recording" && <p role="status">{t("Nagrywanie…", "Recording…")}</p>}
    {message && <p role="status">{message}</p>}
    {state === "idle" && drafts.map(draft => <div key={draft.id} className="form-actions">
      <span>{new Date(draft.created).toLocaleString()}</span>
      <button type="button" disabled={offline || saving} onClick={() => void save(draft)}>{t("Wyślij nagranie", "Upload recording")}</button>
    </div>)}
  </section>;
}
