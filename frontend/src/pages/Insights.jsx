import { useRef, useState } from "react";

import { useNotifications } from "../components/notifications.jsx";
import { Card, ErrorNotice, Notice } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { monthName, thisMonth } from "../lib/dates.js";
import { useLoad } from "../lib/hooks.js";
import { formatRupees } from "../lib/money.js";

const EXAMPLES = [
  "How much did I spend on food last month?",
  "Which category cost the most this month?",
  "What was my biggest expense this year?",
  "Show my cash spending by category",
];

export default function Insights() {
  const [month, setMonth] = useState(thisMonth);
  const { latestId } = useNotifications(); // new activity reloads the figures
  const summary = useLoad(() => api(`/insights/summary?month=${month}`), [month, latestId]);

  return (
    <>
      <div className="page-head">
        <h1>Insights</h1>
        <label className="inline">
          Summary month
          <input type="month" value={month} max={thisMonth()}
            onChange={(e) => /^20\d\d-(0[1-9]|1[0-2])$/.test(e.target.value)
              && setMonth(e.target.value)} />
        </label>
      </div>
      <div className="grid">
        <Summary month={month} summary={summary} />
        <Ask aiAvailable={summary.data?.ai_available} />
      </div>
    </>
  );
}

function Summary({ month, summary }) {
  const [writing, setWriting] = useState(false);
  const [result, setResult] = useState(null); // { month, note, error } of the last request
  const { data, error, loading, reload } = summary;
  const current = data?.month === month && !loading;
  const last = result?.month === month ? result : null;

  async function write() {
    setWriting(true);
    setResult(null);
    try {
      const written = await api(`/insights/summary?month=${month}`, { method: "POST" });
      setResult({ month, note: written.note });
      reload(); // the saved AI wording now comes back with fresh figures
    } catch (failure) {
      setResult({ month, error: failure });
    } finally {
      setWriting(false);
    }
  }

  return (
    <Card title={`Summary of ${monthName(month)}`} busy={loading && Boolean(data)}
      actions={(
        <button type="button" className="secondary small" onClick={write}
          disabled={writing || !current || !data.ai_available || data.written_by === "AI"
            || !data.total_paise}>
          {writing ? "Writing…" : "Write with AI"}
        </button>
      )}>
      <ErrorNotice error={error || last?.error} />
      <Notice kind="warning">{last?.note}</Notice>
      {!data && loading && <p>Loading…</p>}
      {data?.month === month && (
        <>
          <p className="chip" data-testid="written-by">
            {data.written_by === "AI" ? "Written by AI · check it against the figures"
              : "Written by the app"}
          </p>
          <div className="summary-text" data-testid="summary">
            {data.sentences.map((sentence) => <p key={sentence}>{sentence}</p>)}
          </div>
          {data.categories.length > 0 && (
            <div className="table-wrap">
              <table>
                <caption className="sr-only">Figures behind the summary</caption>
                <thead>
                  <tr>
                    <th>Category</th>
                    <th className="num">{shortPeriod(data.period)}</th>
                    <th className="num">{shortPeriod(data.previous_period)}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.categories.map((c) => (
                    <tr key={c.name}>
                      <td>{c.name}</td>
                      <td className="num">{formatRupees(c.amount_paise)}</td>
                      <td className="num">{formatRupees(c.previous_amount_paise)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <th scope="row">Total</th>
                    <td className="num">{formatRupees(data.total_paise)}</td>
                    <td className="num">{formatRupees(data.previous_total_paise)}</td>
                  </tr>
                </tfoot>
              </table>
              <span className="hint">
                The earlier total also counts categories with no spending now.
              </span>
            </div>
          )}
          <span className="hint">
            {data.ai_available
              ? "“Write with AI” sends this month’s totals and budgets to Google. Names, "
                + "shops and descriptions are not sent."
              : "AI writing is off. Add GEMINI_API_KEY to the .env file to switch it on."}
          </span>
        </>
      )}
    </Card>
  );
}

/** "1 to 15 November 2026" -> "1 to 15 Nov 2026", so that table headings stay short. */
const shortPeriod = (period) => period.replace(/([A-Z][a-z]{2})[a-z]+(?= \d{4})/, "$1");

function Ask({ aiAvailable }) {
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [reply, setReply] = useState(null);
  const [error, setError] = useState(null);
  const busy = useRef(false); // blocks a second request before the screen updates

  async function ask(text) {
    if (busy.current || text.trim().length < 3) return;
    busy.current = true;
    setAsking(true);
    setReply(null);
    setError(null);
    try {
      setReply({
        question: text,
        ...await api("/insights/ask", { method: "POST", body: { question: text } }),
      });
    } catch (failure) {
      setError(failure);
    } finally {
      busy.current = false;
      setAsking(false);
    }
  }

  const off = aiAvailable === false;
  return (
    <Card title="Ask about your spending">
      {off && (
        <Notice>
          This needs AI. Add GEMINI_API_KEY to the .env file and restart the API.
        </Notice>
      )}
      <form onSubmit={(e) => {
        e.preventDefault();
        ask(question);
      }}>
        <label className="field">
          <span className="field-label">Your question</span>
          <input value={question} maxLength={200} minLength={3} required
            placeholder={EXAMPLES[0]} onChange={(e) => setQuestion(e.target.value)} />
        </label>
        <div className="row row-end">
          <button type="submit" disabled={asking || off}>{asking ? "Asking…" : "Ask"}</button>
        </div>
      </form>
      <ul className="examples" aria-label="Example questions">
        {EXAMPLES.map((example) => (
          <li key={example}>
            <button type="button" className="secondary small" disabled={asking || off}
              onClick={() => {
                setQuestion(example);
                ask(example);
              }}>
              {example}
            </button>
          </li>
        ))}
      </ul>
      <ErrorNotice error={error} />
      <div aria-live="polite">
        {reply && (
          <div className="answer" data-testid="answer">
            <p className="hint">You asked: {reply.question}</p>
            <p className="answer-text">{reply.answer}</p>
            {reply.rows.length > 0 && (
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Category</th><th className="num">Amount</th></tr></thead>
                  <tbody>
                    {reply.rows.map((row) => (
                      <tr key={row.label}>
                        <td>{row.label}</td>
                        <td className="num">{formatRupees(row.amount_paise)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {reply.understood && (
              <p className="hint" data-testid="understood">Read as: {reply.understood}</p>
            )}
          </div>
        )}
      </div>
      <span className="hint">
        Your question is sent to Google so that it can be understood. Your records are not:
        the app itself does the search and the sums. Check the “Read as” line.
      </span>
    </Card>
  );
}
