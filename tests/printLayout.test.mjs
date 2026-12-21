import assert from "node:assert/strict";
import { test } from "node:test";
import { duplexSlot } from "../web/src/printLayout.ts";

test("maps backs to fronts for both flips, including the last partial sheet", () => {
  const sheets = [[1, 2, 3, 4, 5, 6, 7, 8], [9, 10, 11]];
  for (const sheet of sheets) {
    for (const edge of ["long", "short"]) {
      const printed = Array.from({ length: 8 }, (_, position) => sheet[duplexSlot(position, true, edge)]);
      assert.equal(printed.filter(Boolean).length, sheet.length);
      for (let position = 0; position < sheet.length; position++) {
        const reverse = edge === "long" ? position ^ 1 : (3 - Math.floor(position / 2)) * 2 + position % 2;
        assert.equal(printed[reverse], sheet[position]);
      }
    }
  }
});
