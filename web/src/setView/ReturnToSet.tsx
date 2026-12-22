import { Link, useLocation } from "react-router-dom";
import type { Settings } from "../api";
import type { Translate } from "../i18n";
import { setReturnLocation } from "../viewMemory";

export function ReturnToSet({ settings, t }: {settings:Settings;t:Translate}) {
  const {state}=useLocation();
  const key=state?.setReturn;
  const target=setReturnLocation(key,settings.session_context??settings.installation_id);
  return target?<Link to={target} state={{setReturn:key}}>{t("Wróć do zestawu","Back to set")}</Link>:null;
}
