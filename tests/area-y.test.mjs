import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import ts from "../web/node_modules/typescript/lib/typescript.js";

const source = readFileSync(new URL("../web/src/imageRecall/geometry.ts", import.meta.url), "utf8");
const { viewBox, imagePointFromScreen, hitRegions, validGeometry, containsPoint } = await import(
  "data:text/javascript;base64," + Buffer.from(ts.transpile(source, { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext })).toString("base64"));

globalThis.DOMPoint = class {
  constructor(x, y) { this.x = x; this.y = y; }
  matrixTransform(matrix) { return matrix.map(this.x, this.y); }
};

function transform(scale, tx, ty, rotate) {
  return {
    map: (x, y) => rotate ? { x: -y * scale + tx, y: x * scale + ty } : { x: x * scale + tx, y: y * scale + ty },
    inverse: () => ({ map: (x, y) => rotate ? { x: (y - ty) / scale, y: (tx - x) / scale } :
      { x: (x - tx) / scale, y: (y - ty) / scale } }),
  };
}

test("normalized coordinates round-trip under crop, scroll, zoom, and rotation", () => {
  const size = { width: 1600, height: 900 }, crop = [.25, .10, .75, .70];
  assert.equal(viewBox(size, crop), "400 90 800 540");
  for (const zoom of [1, 2, 3]) for (const rotate of [false, true]) {
    const matrix = transform(zoom, -311, 275, rotate);
    const group = { getScreenCTM: () => matrix };
    const points = [[.25, .1], [.25, .7], [.75, .1], [.75, .7],
      ...Array.from({ length: 100 }, (_, i) => [.25 + ((i * 19) % 97) / 198, .1 + ((i * 43) % 97) / 165])];
    for (const [x, y] of points) {
      const screen = matrix.map(x * size.width, y * size.height);
      const picked = imagePointFromScreen(group, size, crop, screen.x, screen.y);
      assert.ok(picked);
      assert.ok(Math.abs((picked[0] - x) * size.width) < 1 && Math.abs((picked[1] - y) * size.height) < 1);
    }
    assert.equal(imagePointFromScreen(group, size, crop, ...Object.values(matrix.map(399, 90))), undefined);
  }
  assert.equal(imagePointFromScreen({ getScreenCTM: () => null }, size, crop, 1, 1), undefined);
  assert.equal(imagePointFromScreen({ getScreenCTM: () => transform(0, 0, 0) }, size, crop, 1, 1), undefined);
});

test("valid regions exclude crossing figures and handle concavity and reversed corners", () => {
  const concave = [[0, 0], [1, 0], [.35, .5], [1, 1], [0, 1]];
  assert.ok(validGeometry("polygon", concave));
  assert.equal(containsPoint(concave, [.75, .5]), false);
  assert.equal(containsPoint(concave, [.1, .5]), true);
  assert.equal(validGeometry("polygon", [[0, 0], [1, 1], [0, 1], [1, 0]]), false);
  assert.ok(validGeometry("rect", [[.9, .8], [.1, .1]]));
  assert.equal(validGeometry("rect", [[.2, .8], [.2, .1]]), false);
});

test("logical geometry and pixel tolerances detect both regions at a shared boundary", () => {
  const size = { width: 800, height: 400 };
  const matrix = transform(2, 0, 0);
  const a = { shape: "rect", points: [[0, 0], [.5, 1]] };
  const b = { shape: "rect", points: [[.5, 0], [1, 1]] };
  const point = { shape: "point", points: [[.5, .5]] };
  assert.deepEqual(hitRegions([a, b], [.5, .5], [800, 400], size, matrix), [a, b]);
  assert.deepEqual(hitRegions([point], [.5, .52], [800, 422], size, matrix), [point]);
  assert.deepEqual(hitRegions([point], [.5, .55], [800, 423], size, matrix), []);
});
