import assert from "node:assert/strict";
import test from "node:test";
import { failureCode, failureText, saveState } from "../web/api-errors.mjs";

test("the six recoverable errors offer distinct advice in both languages", () => {
  const examples = [
    [0, undefined, "LAN", "LAN"],
    [401, "session_expired", "Zaloguj", "Sign in"],
    [409, "editor_revision", "Porównaj", "Compare"],
    [507, "server_disk_full", "Zwolnij", "Free up"],
    [413, "account_quota", "administrator", "administrator"],
    [503, "server_busy", "Odczekaj", "Wait"],
  ];
  for (const [status, code, plAction, enAction] of examples) {
    const type = failureCode(status, code);
    assert.ok(failureText(type, pl => pl).includes(plAction));
    assert.ok(failureText(type, (_, en) => en).includes(enAction));
  }
  assert.match(saveState(failureCode(0), (_, en) => en), /not confirmed/);
  assert.match(saveState(failureCode(413, "account_quota"), (_, en) => en), /rejected/);
  assert.equal(failureText("C:\\private\\card: stack trace", pl => pl), undefined);
});
