// Mirrors the locally pinned FSRS scheduler for downloaded reviews.
export type Scheduler = { parameters:number[]; desired_retention:number; maximum_interval:number;
  learning_steps:number[]; relearning_steps:number[] };
export type Memory = {state:number;step:number|null;stability:number|null;difficulty:number|null;due:string;last_review:string|null};
const day = 86400;
const clampDifficulty = (difficulty:number) => Math.min(10, Math.max(1, difficulty));

export function review(config: Scheduler, previous:Memory|undefined, rating:number, second:number):Memory {
  const p=config.parameters;
  const initialDifficulty=(grade:number)=>clampDifficulty(p[4]-Math.exp(p[5]*(grade-1))+1);
  let state=previous?.state ?? 1, step=previous?.step ?? 0;
  let stability=previous?.stability ?? Math.max(.001,p[rating-1]);
  let difficulty=previous?.difficulty ?? initialDifficulty(rating);
  if(previous?.last_review && previous.stability !== null && previous.difficulty !== null) {
    const days=Math.max(0,Math.floor((second-Date.parse(previous.last_review)/1000)/day));
    const decay=-p[20], factor=.9**(1/decay)-1;
    const retained=(1+factor*days/stability)**decay;
    const short=Math.exp(p[17]*(rating-3+p[18]))*stability**(-p[19]);
    stability=Math.max(.001,days===0 ? stability*(rating>=3?Math.max(1,short):short) : rating===1
      ? Math.min(p[11]*difficulty**(-p[12])*((stability+1)**p[13]-1)*Math.exp((1-retained)*p[14]),stability/Math.exp(p[17]*p[18]))
      : stability*(1+Math.exp(p[8])*(11-difficulty)*stability**(-p[9])*
          (Math.exp((1-retained)*p[10])-1)*(rating===2?p[15]:1)*(rating===4?p[16]:1)));
    difficulty=clampDifficulty(p[7]*initialDifficulty(4)+(1-p[7])*(difficulty-(10-difficulty)*p[6]*(rating-3)/9));
  }
  const decay=-p[20], factor=.9**(1/decay)-1;
  const raw=stability/factor*(config.desired_retention**(1/decay)-1);
  const rounded=raw%1===.5 && Math.floor(raw)%2===0 ? Math.floor(raw) : Math.round(raw);
  const interval=day*Math.min(config.maximum_interval,Math.max(1,rounded));
  let delay:number;
  const steps=state===3?config.relearning_steps:config.learning_steps;
  if(state===2) {
    if(rating===1 && config.relearning_steps.length) {state=3;step=0;delay=config.relearning_steps[0];}
    else delay=interval;
  } else if(!steps.length || rating===4 || (rating!==1 && step>=steps.length) || (rating===3 && step+1===steps.length)) {
    state=2; step=0; delay=interval;
  } else if(rating===1) {step=0;delay=steps[0];}
  else if(rating===2) {delay=step===0 ? steps.length===1 ? steps[0]*1.5 : (steps[0]+steps[1])/2 : steps[step];}
  else {step+=1;delay=steps[step];}
  return {state,step:state===2?null:step,stability,difficulty,due:new Date((second+delay)*1000).toISOString(),
    last_review:new Date(second*1000).toISOString()};
}

export type LocalQuestion = {type:string; key:unknown; mode?:string; diacritics?:boolean; maximum:number; language?:string;
  model:string; prompt:string; choices?:{id:string;label?:string;image?:string}[]; image?:import("./cardMedia").Media; audio?:import("./cardMedia").Clip};
const normalize = (value:string, mode:string, marks:boolean) => {
  let text=value.trim().normalize("NFC");
  if(mode!=="literal") text=text.toLowerCase().replace(/[.!?]+$/, "").trimEnd();
  return marks ? text : text.replaceAll("ł","l").replaceAll("Ł","L").normalize("NFD").replace(/\p{M}/gu,"");
};

function decimal(value:string) {
  const [mantissa,exponent="0"]=value.toLowerCase().replace(",",".").replace("−","-").split("e");
  const [whole,fraction=""]=mantissa.split(".");
  return {coefficient:BigInt(whole+fraction), scale:fraction.length-Number(exponent)};
}

function withinTolerance(given:string, rule:{value:string;tolerance:string;relative:boolean}) {
  const absolute=(value:bigint)=>value<0n?-value:value;
  const input=decimal(given);
  const expected=decimal(rule.value);
  const tolerance=decimal(rule.tolerance);
  if(rule.relative) {
    tolerance.coefficient*=absolute(expected.coefficient);
    tolerance.scale+=expected.scale;
  }
  const scale=Math.max(input.scale,expected.scale,tolerance.scale);
  const atScale=(value:ReturnType<typeof decimal>)=>value.coefficient*10n**BigInt(scale-value.scale);
  return absolute(atScale(input)-atScale(expected))<=atScale(tolerance);
}
export function grade(question:LocalQuestion, answer:unknown):{correct:boolean;pending:boolean} {
  const key=question.key;
  let correct=false, pending=false;
  if(["choice","truth","diagram","image-choice"].includes(question.type)) {
    correct=Array.isArray(answer)&&Array.isArray(key)&&answer.length===new Set(answer).size&&answer.length===key.length&&answer.every(item=>key.includes(item));
  } else if(question.type==="formula") {
    correct=typeof answer==="string"&&answer.trim().normalize("NFC")===key;
  } else if(question.type==="number"&&typeof answer==="string") {
    const rule=key as {value:string;unit:string;tolerance:string;relative:boolean};
    const match=answer.trim().normalize("NFC").match(/^([+\-−]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:[eE][+\-]?\d{1,3})?)(?:[ \t\r\n\f\v]*([^ \t\r\n\f\v].*))?$/);
    if(match&&(!match[1].includes(",")||question.language==="pl")) {
      correct=(match[2]??"")===rule.unit&&withinTolerance(match[1],rule);
    }
  } else if(typeof answer==="string"&&answer.trim()) {
    const groups=(key as {answers?:string[][]})?.answers ?? [];
    const mode=question.mode??"strict", marks=question.diacritics??true;
    correct=groups.length===1&&groups[0].some(value=>normalize(answer,mode,marks)===normalize(value,mode,marks));
    pending=!correct&&(mode==="meaning"||question.type==="open");
  }
  return {correct,pending};
}
