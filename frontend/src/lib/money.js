// Money is always a whole number of paise. No decimal arithmetic is done on it.

const formatter = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });

/** 123456 -> "₹1,234.56" (for display only). */
export function formatRupees(paise) {
  return formatter.format(paise / 100);
}

/** Short labels for chart axes: ₹500, ₹2K, ₹1.5L, ₹2Cr. */
export function compactRupees(paise) {
  const rupees = paise / 100;
  for (const [size, suffix] of [[1e7, "Cr"], [1e5, "L"], [1e3, "K"]]) {
    if (rupees >= size) return `₹${Number((rupees / size).toFixed(2))}${suffix}`;
  }
  return `₹${Number(rupees.toFixed(2))}`;
}

/** Round values for a chart axis, in paise, from zero to at least `largest`. */
export function axisTicks(largest, intervals = 4) {
  const rough = Math.max(largest, 100 * intervals) / intervals;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= rough);
  const ticks = [0];
  while (ticks.length < 2 || ticks.at(-1) < largest) ticks.push(ticks.at(-1) + step);
  return ticks;
}

/**
 * Typed text -> paise, or null if it is not a positive amount.
 * Works on the digits directly: 0.29 * 100 would give 28.999999999999996.
 */
export function parseRupees(text) {
  const match = /^(\d{1,10})(?:\.(\d{1,2}))?$/.exec(String(text).trim().replaceAll(",", ""));
  if (!match) return null;
  const paise = Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0"));
  return paise > 0 ? paise : null;
}

/** 5007 -> "50.07", for putting an amount back into an input box. */
export function toRupeeInput(paise) {
  return `${Math.floor(paise / 100)}.${String(paise % 100).padStart(2, "0")}`;
}

/** Whole-number share of a total; small non-zero parts show as "<1%". */
export function percentOf(part, total) {
  if (!total) return "0%";
  const percent = Math.round((part * 100) / total);
  return percent === 0 && part > 0 ? "<1%" : `${percent}%`;
}
