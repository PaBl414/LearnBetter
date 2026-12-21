import { randomUUID } from "./uuid";
import type { Pack } from "./offlineStore";
import { sessionNotice } from "./api";

type Ciphertext = { nonce: Uint8Array<ArrayBuffer>; data: ArrayBuffer };
type Header = { id: string; salt: Uint8Array<ArrayBuffer>; verifier: Ciphertext };
type Stored = { id: string; account: string; revision: number; state: Ciphertext; media: Record<string, Ciphertext> };
type Vault = { account: string; device: string; key: CryptoKey };

const codec = new TextEncoder();
const decoder = new TextDecoder();
let active: Vault | undefined;
let vaultEpoch=0;

window.addEventListener(sessionNotice, () => lockVault());
export const vaultContext = () => active;
export const lockVault = () => { active = undefined; vaultEpoch++; };

async function transaction<T>(names: string | string[], mode: IDBTransactionMode, work: (tx: IDBTransaction, done: (value: T) => void) => void) {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open("lernbetter-private-offline", 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore("headers", { keyPath: "id" });
      request.result.createObjectStore("packs", { keyPath: "id" }).createIndex("account", "account");
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  try {
    return await new Promise<T>((resolve, reject) => {
      let value: T;
      const tx = db.transaction(names, mode);
      tx.oncomplete = () => resolve(value);
      tx.onabort = () => reject(tx.error ?? Error("Pakiet offline zmienił się w innej karcie. Otwórz go ponownie."));
      work(tx, result => { value = result; });
    });
  } finally { db.close(); }
}

function read<T>(store: string, id: string) {
  return transaction<T | undefined>(store, "readonly", (tx, done) => {
    const request = tx.objectStore(store).get(id);
    request.onsuccess = () => done(request.result);
  });
}

async function derive(password: string, salt: Uint8Array<ArrayBuffer>) {
  const input = await crypto.subtle.importKey("raw", codec.encode(password), "PBKDF2", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: 600_000 }, input,
    { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
}

async function seal(key: CryptoKey, label: string, data: BufferSource): Promise<Ciphertext> {
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  return { nonce, data: await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce, additionalData: codec.encode(label) }, key, data) };
}

function unseal(key: CryptoKey, label: string, value: Ciphertext) {
  return crypto.subtle.decrypt({ name: "AES-GCM", iv: value.nonce, additionalData: codec.encode(label) }, key, value.data);
}

export async function unlockVault(account: string | undefined, password: string) {
  const epoch=++vaultEpoch;
  if (!isSecureContext || !crypto.subtle || !("serviceWorker" in navigator)) throw Error("Magazyn wymaga bezpiecznego kontekstu.");
  if (account) {
    let header = await read<Header>("headers", account);
    if (!header) {
      if (password.length < 12) throw Error("Hasło offline musi mieć przynajmniej 12 znaków.");
      const salt = crypto.getRandomValues(new Uint8Array(16));
      const key = await derive(password, salt);
      const device = randomUUID();
      header = { id: account, salt, verifier: await seal(key, account + ":device:v1", codec.encode(device)) };
      await transaction<void>("headers", "readwrite", tx => { tx.objectStore("headers").add(header); });
    }
    const key = await derive(password, header.salt);
    const device = decoder.decode(await unseal(key, account + ":device:v1", header.verifier));
    if(epoch!==vaultEpoch)throw Error("Magazyn został zablokowany.");
    active = { account, device, key };
    return;
  }
  const headers = await transaction<Header[]>("headers", "readonly", (tx, done) => {
    const request = tx.objectStore("headers").getAll();
    request.onsuccess = () => done(request.result);
  });
  for (const header of headers) {
    const key = await derive(password, header.salt);
    try {
      const device = decoder.decode(await unseal(key, header.id + ":device:v1", header.verifier));
      if(epoch!==vaultEpoch)throw Error("Magazyn został zablokowany.");
      active = { account: header.id, device, key };
      return;
    } catch { /* Try the next local vault. */ }
  }
  throw Error("Nie można odblokować pakietów tym hasłem.");
}

function label(row: Stored) {
  return JSON.stringify(["lernbetter-offline-v1", row.account, row.id]);
}

async function unpack(row: Stored, vault: Vault) {
  const pack = JSON.parse(decoder.decode(await unseal(vault.key, label(row) + ":state:" + row.revision, row.state))) as Pack;
  if (pack.id !== row.id || pack.owner !== vault.account) throw Error("Pakiet należy do innego konta.");
  pack.blobs = Object.fromEntries(await Promise.all(Object.entries(row.media).map(async ([digest, value]) => [
    digest, new Blob([await unseal(vault.key, label(row) + ":media:" + digest, value)]),
  ])));
  if (active !== vault) throw Error("Magazyn offline został zablokowany.");
  pack.vaultRevision = row.revision;
  return pack;
}

export async function vaultPacks() {
  const vault = active;
  if (!vault) return [];
  const rows = await transaction<Stored[]>("packs", "readonly", (tx, done) => {
    const request = tx.objectStore("packs").index("account").getAll(vault.account);
    request.onsuccess = () => done(request.result);
  });
  return Promise.all(rows.map(row => unpack(row, vault)));
}

export async function vaultWrite(pack: Pack, update?: (latest: Pack) => void) {
  const vault = active;
  if (!vault || pack.owner !== vault.account) throw Error("Odblokuj pakiet właściwego konta.");
  const previous = update ? await read<Stored>("packs", pack.id) : undefined;
  if (update && !previous) throw Error("Pakiet offline został usunięty.");
  const latest = previous ? await unpack(previous, vault) : pack;
  update?.(latest);
  const row: Stored = { id: latest.id, account: vault.account, revision: (previous?.revision ?? 0) + 1,
    state: await seal(vault.key, JSON.stringify(["lernbetter-offline-v1", vault.account, latest.id]) +
      ":state:" + ((previous?.revision ?? 0) + 1), codec.encode(JSON.stringify({ ...latest, blobs: {} }))),
    media: previous?.media ?? {} };
  if (!previous) row.media = Object.fromEntries(await Promise.all(Object.entries(latest.blobs).map(async ([digest, file]) => [
    digest, await seal(vault.key, label(row) + ":media:" + digest, await file.arrayBuffer()),
  ])));
  await transaction<void>("packs", "readwrite", tx => {
    const store = tx.objectStore("packs");
    const request = store.get(row.id);
    request.onsuccess = () => {
      if (active !== vault || request.result?.revision !== previous?.revision) tx.abort();
      else store.put(row);
    };
  });
  latest.vaultRevision = row.revision;
  return latest;
}

export async function vaultRemove(id: string, revision?: number) {
  const vault = active;
  const account = vault?.account;
  await transaction<void>("packs", "readwrite", tx => {
    const store = tx.objectStore("packs");
    const request = store.get(id);
    request.onsuccess = () => { if (active !== vault || !account || request.result?.account !== account || (revision !== undefined && request.result?.revision !== revision)) tx.abort(); else store.delete(id); };
  });
}

type LogoutSnapshot = { account: string; header: Header; versions: [string,number][] };
const orderedVersions=(rows:Stored[]):[string,number][]=>rows.map(row=>[row.id,row.revision] as [string,number]).sort((a,b)=>a[0].localeCompare(b[0]));
export async function offlineLogoutSnapshot(account: string): Promise<LogoutSnapshot | null> {
  if (!isSecureContext || !("indexedDB" in window)) return null;
  return transaction<LogoutSnapshot|null>(["headers","packs"],"readonly",(tx,done)=>{
    const header=tx.objectStore("headers").get(account);
    header.onsuccess=()=>{
      if(!header.result){done(null);return;}
      const rows=tx.objectStore("packs").index("account").getAll(account);
      rows.onsuccess=()=>done({account,header:header.result,versions:orderedVersions(rows.result)});
    };
  });
}
const sameBytes=(a:Uint8Array,b:Uint8Array)=>a.length===b.length&&a.every((value,index)=>value===b[index]);
export async function removeLogoutSnapshot(snapshot:LogoutSnapshot) {
  await transaction<void>(["headers","packs"],"readwrite",tx=>{
    const headers=tx.objectStore("headers"),packs=tx.objectStore("packs");
    const header=headers.get(snapshot.account);
    header.onsuccess=()=>{
      const current=header.result as Header|undefined;
      if(!current||!sameBytes(current.salt,snapshot.header.salt)||!sameBytes(current.verifier.nonce,snapshot.header.verifier.nonce)){
        tx.abort();return;
      }
      const rows=packs.index("account").getAll(snapshot.account);
      rows.onsuccess=()=>{
        if(JSON.stringify(orderedVersions(rows.result))!==JSON.stringify(snapshot.versions)){tx.abort();return;}
        for(const [id] of snapshot.versions)packs.delete(id);
        headers.delete(snapshot.account);
      };
    };
  });
}
