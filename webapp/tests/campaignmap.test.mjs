// The campaign map's drawer (js/campaignmap.mjs), shared by the board's
// campaign page and the game's win screen: its pure parts.

import assert from "node:assert/strict";
import test from "node:test";

import { dotSpots, fillFor, frame, nodeClasses, PAD } from "../js/campaignmap.mjs";

test("a node is its holder's colour, or the unclaimed grey", () => {
  assert.equal(fillFor(200), "hsl(200 70% 58%)");
  assert.equal(fillFor(0), "hsl(0 70% 58%)");
  assert.equal(fillFor(null), "#3a3f55");
  assert.equal(fillFor(undefined), "#3a3f55");
});

test("kind, holder and marks become classes", () => {
  assert.equal(nodeClasses({ kind: "field", hue: null, marks: ["open"] }), "node field neutral open");
  assert.equal(nodeClasses({ kind: "home", hue: 12, marks: ["moved", "selected"] }), "node home moved selected");
});

test("the view box frames every node, padded", () => {
  assert.deepEqual(frame([{ x: 100, y: 50 }, { x: 300, y: 10 }]), [100 - PAD, 10 - PAD, 200 + 2 * PAD, 40 + 2 * PAD]);
});

test("passage dots sit in an arc centred over the node, clear of it and inside the frame", () => {
  const node = { x: 0, y: 0, r: 28 };
  assert.deepEqual(dotSpots(node, 0), []);
  const [one] = dotSpots(node, 1);
  assert.ok(Math.abs(one.x) < 1e-9 && one.y < -node.r);           // straight above
  const three = dotSpots(node, 3);
  assert.ok(Math.abs(three[0].x + three[2].x) < 1e-9);              // symmetric
  for (const { x, y } of dotSpots(node, 6)) {
    assert.ok(Math.hypot(x, y) - 6 > node.r + 6);                   // outside the ring
    assert.ok(Math.hypot(x, y) + 6 <= PAD + 1e-9);                  // the biggest node's dots still framed
  }
});
