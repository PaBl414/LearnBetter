type Event = {id:string;sequence:number};
type Outcome = Event & {status:string};

// A server acknowledgement is authoritative only for a matching event in this batch.
export function acknowledgeBatch<E extends Event,O extends Outcome>(queue:E[],previous:O[],batch:E[],reply:O[]) {
  const expected=new Map(batch.map(item=>[item.id,item.sequence]));
  const accepted=new Map<string,O>();
  for(const item of reply) {
    if(expected.get(item.id)===item.sequence && typeof item.status==="string" && item.status.length) {
      accepted.set(item.id,item);
    }
  }
  const outcomes=new Map([...previous,...accepted.values()].map(item=>[item.id,item]));
  return {events:queue.filter(item=>accepted.get(item.id)?.sequence!==item.sequence),
    outcomes:[...outcomes.values()],confirmed:accepted.size,complete:accepted.size===batch.length};
}
