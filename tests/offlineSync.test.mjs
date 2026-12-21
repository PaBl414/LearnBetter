import assert from "node:assert/strict";
import { test } from "node:test";
import { acknowledgeBatch } from "../web/src/offlineSync.ts";
const event = n => ({id:"event-"+n,sequence:n});
const outcome = n => ({...event(n),status:"recorded"});
test("durably acknowledge a batch without dropping concurrent events",()=>{
  const queue=Array.from({length:46},(_,i)=>event(i+1));
  const batch=queue.slice(0,20);
  const first=acknowledgeBatch(queue,[],batch,batch.map(e=>({...e,status:"recorded"})));
  assert.equal(first.confirmed,20);
  assert.deepEqual(first.events,queue.slice(20));
  const retried=acknowledgeBatch(first.events,first.outcomes,batch,batch.map(e=>({...e,status:"recorded"})));
  assert.equal(retried.outcomes.length,20);
  assert.deepEqual(retried.events,first.events);
});
test("reject acknowledgements for another sequence or unrequested event",()=>{
  const batch=[event(1),event(2)];
  const result=acknowledgeBatch([...batch,event(3)],[],batch,[outcome(1),{...outcome(2),sequence:9},outcome(3)]);
  assert.equal(result.complete,false);
  assert.deepEqual(result.events,[event(2),event(3)]);
  assert.deepEqual(result.outcomes,[outcome(1)]);
});
