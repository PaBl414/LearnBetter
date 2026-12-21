const fold=(value:string)=>value.toLowerCase().replaceAll("ł","l").normalize("NFD").replace(/\p{M}/gu,"");
/** Keep the spelling: the server applies the requested case/diacritic matching. */
export const normalizeSetQuery = (value:string) => value.normalize("NFC").trim().replace(/\s+/gu," ");
export function highlightSnippet(text:string,query:string,maxLength=150) {
  const needle=fold(query.trim());
  let normalized="";const offsets:number[]=[];
  let i=0;
  for(const char of text){const part=fold(char);for(let n=0;n<part.length;n++)offsets.push(i);normalized+=part;i+=char.length;}
  const match=needle?normalized.indexOf(needle):-1;
  if(match<0)return {before:text.slice(0,maxLength)+(text.length>maxLength?"…":""),match:"",after:""};
  const start=offsets[match],end=offsets[match+needle.length]??text.length;
  const begin=Math.max(0,start-48),finish=Math.min(text.length,Math.max(end,begin+maxLength));
  return {before:(begin?"…":"")+text.slice(begin,start),match:text.slice(start,end),after:text.slice(end,finish)+(finish<text.length?"…":"")};
}
