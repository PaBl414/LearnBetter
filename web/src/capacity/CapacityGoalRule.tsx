import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, canRetryCommand, envelope, errorMessage, type Settings } from "../api";
import type { Translate } from "../i18n";
import { capacityKey, capacityPath, previewCapacity, type Profile, type Preview } from "./api";

export default function CapacityGoalRule({ id, profile, settings, disabled, t }: {
  id: string; profile: Profile; settings: Settings; disabled: boolean; t: Translate;
}) {
  const client = useQueryClient();
  const [choice, setChoice] = useState<boolean>();
  const [preview, setPreview] = useState<Preview>();
  const [command, setCommand] = useState<ReturnType<typeof envelope>>();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<unknown>();
  const info = profile.goals[id];
  if (!info) return null;
  const after = preview?.goal_changes[id]?.after;
  async function review() {
    if (choice === undefined || busy) return;
    setBusy(true); setFailure(undefined);
    try {
      const current = await client.fetchQuery({ queryKey: capacityKey, queryFn: () => api<Profile>(capacityPath) });
      setPreview(await previewCapacity(current, { goal_rule: { goal_id: id, last_day_allowed: choice } }));
    } catch (error) { setFailure(error); }
    finally { setBusy(false); }
  }
  async function confirm() {
    if (!preview || choice === undefined || busy) return;
    const attempt = command ?? envelope(settings, preview.current.revision);
    setCommand(attempt); setBusy(true); setFailure(undefined);
    try {
      await api(capacityPath, { ...attempt, ...preview.proposed, token: preview.token,
        goal_rule: { goal_id: id, last_day_allowed: choice } });
      setChoice(undefined); setPreview(undefined); setCommand(undefined);
      for (const key of [capacityKey, ["study", "week"], ["study", "today"]]) void client.invalidateQueries({ queryKey: key });
    } catch (error) {
      setFailure(error);
      if (!canRetryCommand(error)) {
        setCommand(undefined); setPreview(undefined);
        void client.invalidateQueries({ queryKey: capacityKey });
      }
    } finally { setBusy(false); }
  }
  return <section className="capacity-goal-rule">
    <label className="capacity-toggle"><input type="checkbox" checked={choice ?? info.last_day_allowed} disabled={disabled || busy || !!preview}
      onChange={event => { setChoice(event.target.checked); setFailure(undefined); }} />{
      t("W dniu sprawdzianu mogę się jeszcze uczyć", "I can still study on the day of the exam")}</label>
    <p>{t("Ostatni dostępny dzień", "Last available day")} · {info.last_day ?? (
      info.unavailable_reason === "deadline_passed" ? t("termin minął", "deadline passed") :
      info.unavailable_reason === "exam_day_excluded" ? t("dzień sprawdzianu jest wyłączony", "exam day excluded") :
      t("budżet i dni celu nie mają wspólnego terminu", "no shared day in the budget and goal schedule"))}</p>
    {after && <p role="status">{t("Po zmianie", "After the change")} · {after.last_day ?? t("brak dostępnego dnia", "no available day")}</p>}
    {failure != null && <p role="alert">{errorMessage(failure, t) ?? t("Sprawdź połączenie i spróbuj ponownie.", "Check the connection and try again.")}</p>}
    {choice !== undefined && <div className="form-actions">
      <button type="button" disabled={disabled || busy} onClick={() => void (preview ? confirm() : review())}>
        {preview ? command ? t("Ponów zapis", "Retry save") : t("Potwierdź zmianę", "Confirm change") :
          t("Sprawdź podgląd", "Review change")}
      </button>
      <button type="button" disabled={busy} onClick={() => {
        setChoice(undefined); setPreview(undefined); setFailure(undefined); setCommand(undefined);
      }}>{t("Anuluj zmianę dnia", "Cancel exam day change")}</button>
    </div>}
  </section>;
}
