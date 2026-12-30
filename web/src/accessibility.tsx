import { useEffect, useRef, useState, useId, type ReactNode, type ComponentPropsWithoutRef, type PointerEvent } from "react";

export function isTextEntry(target: EventTarget | null) {
  return target instanceof Element && !!target.closest(
    "input, textarea, select, [role=textbox], [contenteditable]:not([contenteditable=false])");
}

export function useModal() {
  const ref = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  return {
    ref,
    open() {
      if (!ref.current || ref.current.open) return;
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      ref.current.showModal();
      ref.current.querySelector<HTMLElement>("[data-dialog-focus]")?.focus();
    },
    close() { ref.current?.close(); },
    restore(watchRemoval = false) {
      const previous = opener.current;
      opener.current = null;
      const fallback = () => {
        if (document.activeElement === document.body) {
          document.querySelector<HTMLElement>("#page-title,[role=main] h1,main h1")?.focus({preventScroll:true});
        }
      };
      if (previous?.isConnected && (document.activeElement === document.body ||
          ref.current?.contains(document.activeElement))) previous.focus({ preventScroll: true });
      else if (!previous?.isConnected) fallback();
      // A confirmed mutation can remove the opener after its network request finishes.
      // Never steal focus if the user has already moved to another element.
      if (watchRemoval && previous?.isConnected) {
        const observer = new MutationObserver(() => {
          if (!previous.isConnected) { observer.disconnect(); clearTimeout(timeout); fallback(); }
        });
        const timeout = window.setTimeout(() => observer.disconnect(), 15_000);
        observer.observe(document.body, { childList: true, subtree: true });
      }
    },
  };
}

export function Modal({ modal, onClose, ...props }: ComponentPropsWithoutRef<"dialog"> & { modal: ReturnType<typeof useModal> }) {
  return <dialog {...props} ref={modal.ref} onClose={event => {
    if (event.currentTarget.open) return;
    modal.restore();
    onClose?.(event);
  }} />;
}

export function useVisibleEntry() {
  const [keyboard,setKeyboard]=useState(false);
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const mobile=matchMedia("(pointer:coarse)");
    let frame=0;
    const measure = () => {
      const active = document.activeElement;
      const open=mobile.matches && active instanceof HTMLElement && isTextEntry(active) &&
        window.innerHeight - viewport.height > 100;
      setKeyboard(open);
      if (!(active instanceof HTMLElement) || !isTextEntry(active)) return;
      const rect=active.getBoundingClientRect();
      const bottom=viewport.offsetTop+viewport.height-16;
      const top=viewport.offsetTop+12;
      const actions=active.closest("form,.exam-screen")?.querySelector<HTMLElement>(".form-actions .primary");
      const actionRect=actions?.getBoundingClientRect();
      const wantedBottom=actionRect && actionRect.bottom-rect.top<bottom-top ? Math.max(rect.bottom,actionRect.bottom):rect.bottom;
      if(rect.top<top) active.scrollIntoView({block:"start",behavior:"instant"});
      else if(wantedBottom>bottom) window.scrollBy({top:wantedBottom-bottom,behavior:"instant"});
    };
    const ensureVisible=()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(measure);};
    viewport.addEventListener("resize", ensureVisible);
    viewport.addEventListener("scroll", ensureVisible);
    document.addEventListener("focusin", ensureVisible);
    document.addEventListener("focusout", ensureVisible);
    mobile.addEventListener("change",ensureVisible);
    window.addEventListener("resize",ensureVisible);
    return () => {
      cancelAnimationFrame(frame);
      viewport.removeEventListener("resize", ensureVisible);
      viewport.removeEventListener("scroll", ensureVisible);
      document.removeEventListener("focusin", ensureVisible);
      document.removeEventListener("focusout", ensureVisible);
      mobile.removeEventListener("change",ensureVisible);
      window.removeEventListener("resize",ensureVisible);
    };
  }, []);
  return keyboard;
}

export function useCardSwipe(enabled:boolean, move:(step:number)=>void) {
  const start=useRef<{x:number;y:number;id:number}|null>(null);
  const suppress=useRef(false);
  const clear=()=>{start.current=null;};
  useEffect(()=>{
    const cancel=()=>{if(start.current)suppress.current=true;clear();};
    const hide=()=>{if(document.hidden)cancel();};
    window.addEventListener("blur",cancel);document.addEventListener("visibilitychange",hide);
    if(!enabled)cancel();
    return()=>{cancel();window.removeEventListener("blur",cancel);document.removeEventListener("visibilitychange",hide);};
  },[enabled]);
  return {
    onPointerDown(event:PointerEvent<HTMLButtonElement>) {
      if(!event.isPrimary){suppress.current=true;clear();return;}
      suppress.current=false;
      if(!enabled || event.pointerType==="mouse" || event.button!==0 || event.clientX<24 || event.clientX>innerWidth-24 ||
        !getSelection()?.isCollapsed) return;
      let target=event.target as Element|null;
      while(target && target!==event.currentTarget) {
        if(target.matches("a,input,select,textarea,button,audio,video,[contenteditable]") ||
          (target.scrollWidth>target.clientWidth+4 && /auto|scroll/.test(getComputedStyle(target).overflowX))) return;
        target=target.parentElement;
      }
      start.current={x:event.clientX,y:event.clientY,id:event.pointerId};
      event.currentTarget.setPointerCapture(event.pointerId);
    },
    onPointerMove(event:PointerEvent<HTMLButtonElement>) {
      const point=start.current;
      if(!point || point.id!==event.pointerId)return;
      if(Math.hypot(event.clientX-point.x,event.clientY-point.y)>10)suppress.current=true;
    },
    onPointerUp(event:PointerEvent<HTMLButtonElement>) {
      const point=start.current;clear();
      if(!point || point.id!==event.pointerId || !enabled || !getSelection()?.isCollapsed)return;
      const x=event.clientX-point.x,y=event.clientY-point.y;
      if(Math.abs(x)>=Math.max(48,Math.min(96,event.currentTarget.clientWidth*.22)) && Math.abs(x)>=1.4*Math.abs(y)){suppress.current=true;try{sessionStorage.setItem("lernbetter.swipe-hint","seen");}catch{/* Optional hint. */}move(x<0?1:-1);}
    },
    onPointerCancel(){if(start.current)suppress.current=true;clear();},
    onLostPointerCapture(){if(start.current)suppress.current=true;clear();},
    consumeClick(detail:number){const blocked=detail!==0&&suppress.current;suppress.current=false;return blocked;},
  };
}


type Confirmation = {title:string; consequence:ReactNode; accept:string; cancel:string};
export function ConfirmDialog({request,onConfirm,onCancel,extra}: {request:Confirmation;onConfirm:()=>void;onCancel:()=>void;extra?:ReactNode}) {
  const modal=useModal();
  const heading=useId(), description=useId();
  const done=useRef(false);
  useEffect(()=>{modal.open();return()=>{modal.close();modal.restore();};},[]);
  const finish=(accept:boolean)=>{
    if(done.current)return;
    done.current=true;
    modal.close();
    modal.restore(accept);
    if(accept)onConfirm();else onCancel();
  };
  return <Modal modal={modal} aria-labelledby={heading} aria-describedby={description} onClose={()=>finish(false)}>
    <h2 id={heading}>{request.title}</h2><div id={description}>{request.consequence}</div>
    <div className="form-actions"><button type="button" data-dialog-focus onClick={()=>finish(false)}>{request.cancel}</button>
      {extra}<button type="button" onClick={()=>finish(true)}>{request.accept}</button></div>
  </Modal>;
}
export function useConfirm() {
  const [request,setRequest]=useState<Confirmation>();
  const pending=useRef<((value:boolean)=>void)|null>(null);
  useEffect(()=>()=>{pending.current?.(false);pending.current=null;},[]);
  function ask(value:Confirmation) {
    if(pending.current)return Promise.resolve(false);
    return new Promise<boolean>(resolve=>{pending.current=resolve;setRequest(value);});
  }
  function finish(value:boolean) {
    const resolve=pending.current;pending.current=null;setRequest(undefined);resolve?.(value);
  }
  return {ask,dialog:request&&<ConfirmDialog request={request} onConfirm={()=>finish(true)} onCancel={()=>finish(false)}/>};
}
