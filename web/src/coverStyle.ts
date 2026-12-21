export function coverStyle(id:string) {
  let hash=2166136261;
  for(const char of id) { hash=Math.imul(hash^(char.codePointAt(0)??0),16777619)>>>0; }
  return { color:hash%6, pattern:(hash>>>8)%4 };
}
