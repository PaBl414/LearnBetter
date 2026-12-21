import { useState } from "react";
import { useQuery,useQueryClient } from "@tanstack/react-query";
import { api,envelope,type Settings } from "./api";
import type { Translate } from "./i18n";

type Profile={id:string;name:string;options:Record<string,unknown>};
export function SessionProfiles({mode,settings,t,options,apply,disabled}:{mode:string;settings:Settings;t:Translate;options:Record<string,unknown>;apply:(options:Record<string,unknown>)=>void;disabled:boolean}){
  const key=["study","profiles",mode], query=useQueryClient();
  const profiles=useQuery({queryKey:key,queryFn:()=>api<Profile[]>("progress/profiles/"+mode)});
  const [name,setName]=useState("");const [message,setMessage]=useState("");const [busy,setBusy]=useState(false);
  async function save(remove?:string){setBusy(true);setMessage("");try{const result=await api<Profile[]>("progress/profiles/"+mode,{...envelope(settings),name,options:remove?{}:options,remove:remove??null});query.setQueryData(key,result);setName("");}catch{setMessage(t("Nie można zapisać profilu. Sprawdź ustawienia i limit ośmiu profili.","Could not save profile. Check settings and the eight-profile limit."));}finally{setBusy(false);}}
  return <details><summary>{t("Profile ustawień","Settings profiles")}</summary>
    {profiles.isError&&<button type="button" onClick={()=>void profiles.refetch()}>{t("Ponów odczyt","Retry loading")}</button>}
    {profiles.data?.map(profile=><div key={profile.id} className="form-actions"><button type="button" disabled={disabled||busy} onClick={()=>apply(profile.options)}>{t("Wczytaj","Load")} · {profile.name}</button><button type="button" disabled={disabled||busy} onClick={()=>void save(profile.id)}>{t("Usuń","Delete")}</button></div>)}
    <label>{t("Nazwa profilu","Profile name")}<input value={name} maxLength={40} onChange={event=>setName(event.target.value)}/></label>
    <button type="button" disabled={disabled||busy||!name.trim()||(profiles.data?.length??0)>=8} onClick={()=>void save()}>{t("Zapisz jako profil","Save as profile")}</button>{message&&<p role="alert">{message}</p>}
  </details>;
}
