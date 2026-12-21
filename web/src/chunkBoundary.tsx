import { Component, type ReactNode } from "react";
import type { Translate } from "./i18n";

type Props = { children: ReactNode; fallback?: ReactNode; t?: Translate };

export class ChunkBoundary extends Component<Props, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() { return { failed: true }; }

  render() {
    if (!this.state.failed) return this.props.children;
    if (this.props.fallback !== undefined) return this.props.fallback;
    const t = this.props.t!;
    return <section className="panel" role="alert">
      <p>{t("Nie udało się otworzyć tego widoku. Jeśli serwer został zaktualizowany, przeładuj stronę.",
        "This view could not be opened. If the server was updated, reload the page.")}</p>
      <button type="button" onClick={() => location.reload()}>{t("Przeładuj stronę", "Reload page")}</button>
    </section>;
  }
}
