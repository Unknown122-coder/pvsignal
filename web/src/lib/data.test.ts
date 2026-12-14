import assert from "node:assert/strict";
import { test } from "node:test";
import { cumulative, eventBucket, fnv1a, fromChangePoints } from "./data.ts";

test("fnv1a matches publish.fnv1a and the reference vectors", () => {
  assert.equal(fnv1a(""), 0x811c9dc5);
  assert.equal(fnv1a("a"), 0xe40c292c);
  assert.equal(fnv1a("foobar"), 0xbf9cf968);
  assert.equal(eventBucket("nausea"), String(fnv1a("nausea") % 512).padStart(3, "0"));
});

test("series helpers", () => {
  assert.deepEqual(fromChangePoints([[1, 2], [3, 5]], 5), [0, 2, 2, 5, 5]);
  assert.deepEqual(cumulative([0, 2, 0, 3]), [0, 2, 2, 5]);
});
