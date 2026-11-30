// The app counts days in India time, whatever the computer's own time zone is.

function indiaParts(date) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(date);
  return Object.fromEntries(parts.map((p) => [p.type, p.value]));
}

/** Today in India as "YYYY-MM-DD". */
export function todayIndia() {
  const { year, month, day } = indiaParts(new Date());
  return `${year}-${month}-${day}`;
}

export const thisMonth = () => todayIndia().slice(0, 7);

const dateTime = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric",
  hour: "numeric", minute: "2-digit",
});

/** A server timestamp, shown in India time. */
export const formatDateTime = (iso) => dateTime.format(new Date(iso));

/** A calendar date such as "2026-11-30": formatted without any time-zone shift. */
export function formatDay(isoDate, options = { day: "numeric", month: "short", year: "numeric" }) {
  return new Intl.DateTimeFormat("en-IN", { ...options, timeZone: "UTC" })
    .format(new Date(`${isoDate}T00:00:00Z`));
}

export const monthName = (month) => formatDay(`${month}-01`, { month: "long", year: "numeric" });
