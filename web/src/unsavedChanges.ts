import { useEffect } from "react";
import { useBlocker } from "react-router-dom";
import { sessionInvalidated } from "./api";

export function useUnsavedChanges(pending: boolean, message: string, searchChanges = false) {
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    pending && !sessionInvalidated && (currentLocation.pathname !== nextLocation.pathname ||
      searchChanges && currentLocation.search !== nextLocation.search));
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    if (window.confirm(message)) blocker.proceed();
    else blocker.reset();
  }, [blocker, message]);

  useEffect(() => {
    if (!pending) return;
    const warn = (event: BeforeUnloadEvent) => {
      if (sessionInvalidated) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [pending]);
}
