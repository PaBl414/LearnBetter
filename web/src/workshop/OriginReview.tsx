import "./workshop.css";
import { useRef,useState } from "react";
import { Link } from "react-router-dom";
import { api,envelope,canRetryCommand,type Settings } from "../api";
import type { Translate } from "../i18n";
import { codePointOffset } from "./workshopDraft";
type Origin={card_id:string;set_id:string;front:string;set_revision:number;citation_id:string;document_id:string;source_revision:number;document_revision:number;fragment_id:string|null;status:string;quote?:string;start?:number;end?:number};
type Selection={document_id:string;fragment_id:string;document_revision:number;source_revision:number;start:number;end:number};
export function OriginReview({documentId,setId,settings,t,offline}:{documentId?:string;setId?:string;settings:Settings;t:Translate;offline:boolean}){
  const [page,setPage]=useState(1),[data,setData]=useState<{items:Origin[];more:boolean}>(),[busy,setBusy]=useState(false),[message,setMessage]=useState("");
  const [active,setActive]=useState<Origin>(),[doc,setDoc]=useState<{revision:number;source_revision:number;parts:{id:string;unit:number;part:number}[]}>(),[fragment,setFragment]=useState(""),[text,setText]=useState("");
  const [preview,setPreview]=useState<{selection:Selection;text:string}>();
  const area=useRef<HTMLTextAreaElement>(null),attempt=useRef<ReturnType<typeof envelope>|undefined>(undefined);
  async function load(p=page){
    setBusy(true);setMessage("");setActive(undefined);setPreview(undefined);
    try{const params=new URLSearchParams({page:String(p),...(documentId?{document:documentId}:{set_id:setId??""})});setData(await api("workshops/origins?"+params));setPage(p);}
    catch{setMessage(t("Nie udało się sprawdzić cytatów.","Could not check citations."));}finally{setBusy(false);}
  }
  async function choose(part:string,origin=active){if(!origin||!part)return;setBusy(true);setPreview(undefined);
    try{const row=await api<{text:string}>("documents/"+origin.document_id+"/fragments/"+part);setText(row.text);setFragment(part);}
    catch{setMessage(t("Fragment niedostępny.","Fragment unavailable."));}finally{setBusy(false);}}
  async function edit(origin:Origin){setBusy(true);setActive(origin);setPreview(undefined);setDoc(undefined);setText("");setFragment("");attempt.current=undefined;
    try{const d=await api<NonNullable<typeof doc>>("documents/"+origin.document_id);setDoc(d);await choose(origin.fragment_id??d.parts[0]?.id,origin);}
    catch{setMessage(t("Dokument niedostępny.","Document unavailable."));}finally{setBusy(false);}}
  async function inspect(){
    if(!active||!doc||!area.current||!fragment)return;setBusy(true);setMessage("");
    const start=codePointOffset(text,area.current.selectionStart),end=codePointOffset(text,area.current.selectionEnd);
    try{const selection={document_id:active.document_id,fragment_id:fragment,document_revision:doc.revision,source_revision:doc.source_revision,start,end};
      const response=await api<{text:string;reference:Selection}>("workshops/capture",selection);
      const {document_id,fragment_id,document_revision,source_revision,start:a,end:b}=response.reference;
      setPreview({text:response.text,selection:{document_id,fragment_id,document_revision,source_revision,start:a,end:b}});}
    catch{setMessage(t("Zaznacz poprawny fragment aktualnego dokumentu.","Select a valid range in the current document."));}finally{setBusy(false);}
  }
  async function replace(){
    if(!active||!preview)return;setBusy(true);
    const command=attempt.current??=envelope(settings,active.set_revision);
    try{await api("workshops/origins/relink",{...command,card_id:active.card_id,citation_id:active.citation_id,selection:preview.selection});attempt.current=undefined;await load();}
    catch(e){if(!canRetryCommand(e))attempt.current=undefined;setMessage(t("Nie udało się zapisać cytatu. Sprawdź rewizje lub ponów.","Could not save citation. Check revisions or retry."));}finally{setBusy(false);}
  }
  const status=(s:string)=>({exact:t("Zgodny","Exact"),moved:t("Przesunięty","Moved"),ambiguous:t("Kilka wystąpień","Ambiguous"),changed:t("Treść zmieniona","Changed"),missing:t("Brak fragmentu","Missing"),unavailable:t("Niedostępny","Unavailable"),whole:t("Cały fragment","Whole fragment")} as Record<string,string>)[s]??s;
  return <section className="panel catalog-form"><h2>{t("Cytaty do sprawdzenia","Check citations")}</h2><button disabled={offline||busy} onClick={()=>void load()}>{t("Sprawdź cytaty","Check citations")}</button>
    {message&&<p role="status">{message}</p>}
    {data&&<>{data.items.length===0&&<p>{t("Brak cytatów.","No citations.")}</p>}{data.items.map(o=><article key={o.card_id+o.citation_id} className="workshop-parse"><strong>{o.front}</strong><p>{status(o.status)}</p>{o.quote&&<blockquote>{o.quote}</blockquote>}
      {o.status!=="unavailable"&&<div className="form-actions"><Link to={"/documents/"+o.document_id+(o.fragment_id?"#"+o.fragment_id:"")}>{t("Pokaż w dokumencie","Show in document")}</Link><button disabled={offline||busy} onClick={()=>void edit(o)}>{t("Wskaż nowe miejsce","Select new location")}</button></div>}</article>)}
      <div className="form-actions"><button disabled={page<=1||busy} onClick={()=>void load(page-1)}>{t("Wstecz","Previous")}</button><button disabled={!data.more||busy} onClick={()=>void load(page+1)}>{t("Dalej","Next")}</button></div></>}
    {active&&doc&&<fieldset disabled={busy||!!attempt.current} className="catalog-form"><legend>{t("Nowy cytat","New citation")}</legend><select value={fragment} onChange={e=>void choose(e.target.value)}>{doc.parts.map(p=><option key={p.id} value={p.id}>{p.unit+1}.{p.part+1}</option>)}</select><textarea ref={area} readOnly rows={7} value={text}/><button onMouseDown={e=>e.preventDefault()} onClick={()=>void inspect()}>{t("Sprawdź zaznaczenie","Review selection")}</button></fieldset>}
    {preview&&<div className="workshop-diff"><blockquote>{active?.quote}</blockquote><blockquote>{preview.text}</blockquote><button className="primary" disabled={busy||offline} onClick={()=>void replace()}>{t("Zastąp cytat","Replace citation")}</button></div>}
  </section>;
}

