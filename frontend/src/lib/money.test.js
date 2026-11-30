import assert from "node:assert/strict";
import { test } from "node:test";

import {
  axisTicks, compactRupees, formatRupees, parseRupees, percentOf, toRupeeInput,
} from "./money.js";

test("typed rupees become exact paise", () => {
  assert.equal(parseRupees("250"), 25000);
  assert.equal(parseRupees("0.29"), 29);
  assert.equal(parseRupees("1.1"), 110);
  assert.equal(parseRupees(" 1,00,000.07 "), 10000007);
});

test("every paise value survives a round trip", () => {
  for (let paise = 1; paise <= 100_000; paise += 1) {
    assert.equal(parseRupees(toRupeeInput(paise)), paise);
  }
});

test("anything that is not a positive amount is rejected", () => {
  for (const bad of ["", "0", "0.00", "-5", "1.234", "1e3", ".5", "5.", "abc", "12345678901"]) {
    assert.equal(parseRupees(bad), null, bad);
  }
});

test("display formats", () => {
  assert.equal(formatRupees(12345678), "₹1,23,456.78");
  assert.equal(compactRupees(50000), "₹500");
  assert.equal(compactRupees(250000), "₹2.5K");
  assert.equal(compactRupees(15000000), "₹1.5L");
  assert.equal(percentOf(1, 1000), "<1%");
  assert.equal(percentOf(1, 3), "33%");
  assert.equal(percentOf(0, 0), "0%");
});

test("chart axes use round values that cover the data", () => {
  assert.deepEqual(axisTicks(368150), [0, 100000, 200000, 300000, 400000]);
  assert.deepEqual(axisTicks(100000), [0, 25000, 50000, 75000, 100000]);
  assert.deepEqual(axisTicks(0), [0, 100]);
  assert.equal(compactRupees(125000), "₹1.25K");
  for (const largest of [1, 99, 101, 5007, 999999, 123456789]) {
    const ticks = axisTicks(largest);
    assert.ok(ticks.at(-1) >= largest && ticks.length <= 6, String(largest));
  }
});
