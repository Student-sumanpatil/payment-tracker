import assert from "node:assert/strict";
import test from "node:test";

import { methodNote, quoteHint } from "./categories.js";

test("every method has its own wording", () => {
  const notes = ["USER", "RULE", "MODEL", "LLM", "FALLBACK"].map((m) => methodNote(m, 0.9));
  assert.equal(new Set(notes).size, 5);
});

test("model certainty is rounded down and never shown as 100%", () => {
  assert.equal(methodNote("MODEL", 0.8099), "predicted by the model, 80% sure");
  assert.equal(methodNote("MODEL", 0.9999), "predicted by the model, 99% sure");
  assert.equal(methodNote("MODEL", 1), "predicted by the model, 99% sure");
  assert.equal(methodNote("MODEL", null), "predicted by the model");
});

test("the quote hint is a sentence", () => {
  assert.equal(quoteHint("LLM", null), "Suggested by AI. Change it if it is wrong.");
});
