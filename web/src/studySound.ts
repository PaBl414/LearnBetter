import { useEffect, useRef } from "react";
import type { Settings } from "./api";
let playingUntil=0;
const played = new Set<string>();
const audioBusy=()=>Array.from(document.querySelectorAll("audio,video")).some(node=>!(node as HTMLMediaElement).paused && !(node as HTMLMediaElement).ended) || Boolean(window.speechSynthesis?.speaking);
export function useStudySound(settings:Settings, allowed=true) {
  const context=useRef<AudioContext|null>(null);
  const nodes=useRef(new Set<OscillatorNode>());
  const preparedAt=useRef(0);
  function stop(){for(const node of nodes.current){try{node.stop();node.disconnect();}catch{/* Already ended. */}}nodes.current.clear();}
  const enabled=allowed&&(settings.local.study_sounds??settings.global.study_sounds)===true;
  const volume=settings.local.volume??settings.global.volume;
  const permitted=useRef(false);permitted.current=enabled&&volume>0;
  const liveVolume=useRef(volume);liveVolume.current=volume;
  useEffect(()=>{
    const hide=()=>{if(document.hidden)stop();};
    document.addEventListener("visibilitychange",hide);
    return ()=>{document.removeEventListener("visibilitychange",hide);stop();void context.current?.close().catch(()=>undefined);context.current=null;};
  },[]);
  useEffect(()=>{if(!enabled||volume===0){stop();void context.current?.suspend().catch(()=>undefined);}},[enabled,volume]);
  function prepare(){
    if(!permitted.current||document.hidden||audioBusy())return;
    preparedAt.current=performance.now();
    try{context.current??=new AudioContext();if(context.current.state==="suspended")void context.current.resume().catch(()=>undefined);}catch{/* Optional feedback. */}
  }
  function play(id:string,round=false,wrong=false){
    if(played.has(id))return;played.add(id);
    if(played.size>1000)played.delete(played.values().next().value!);
    const audio=context.current;
    if(!permitted.current||!audio||audio.state!=="running"||document.hidden||audioBusy()||performance.now()<playingUntil||performance.now()-preparedAt.current>2500)return;
    const frequencies=wrong?[440,392]:round?[523.25,659.25,783.99]:[587.33,783.99];
    const spacing=round?.073:.050,duration=round?.12:.082;
    playingUntil=performance.now()+1000*(duration+spacing*(frequencies.length-1));
    try{frequencies.forEach((frequency,i)=>{
      const start=audio.currentTime+i*spacing, oscillator=audio.createOscillator(),gain=audio.createGain();
      oscillator.type="sine";oscillator.frequency.value=frequency;
      gain.gain.setValueAtTime(.0001,start);gain.gain.linearRampToValueAtTime(.045*Math.min(100,liveVolume.current)/100,start+.012);
      gain.gain.exponentialRampToValueAtTime(.0001,start+duration);
      oscillator.connect(gain).connect(audio.destination);nodes.current.add(oscillator);oscillator.onended=()=>{nodes.current.delete(oscillator);oscillator.disconnect();gain.disconnect();};oscillator.start(start);oscillator.stop(start+duration);
    });}catch{/* Audio does not affect a saved answer. */}
  }
  return {prepare,play};
}
