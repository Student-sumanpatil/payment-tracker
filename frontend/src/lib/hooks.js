import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Load data and reload it when `deps` change. The previous data stays on screen
 * while loading, and a slow old answer can never replace a newer one.
 */
export function useLoad(load, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let current = true;
    setState((s) => ({ ...s, loading: true }));
    load().then(
      (data) => current && setState({ data, error: null, loading: false }),
      (error) => current && setState((s) => ({ ...s, error, loading: false })),
    );
    return () => {
      current = false;
    };
  }, [...deps, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { ...state, reload };
}

function randomKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  // randomUUID is missing when the page is opened over plain http on a network.
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),
    (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/**
 * One Idempotency-Key per intended money movement.
 *
 * Asking again for the same details returns the same key, so a retry after a
 * lost connection cannot move money twice. Call done() once the server has
 * saved a result, so that the next payment gets a new key.
 */
export function useIdempotencyKey() {
  const saved = useRef(null);
  const keyFor = useCallback((intent) => {
    const fingerprint = JSON.stringify(intent);
    if (saved.current?.fingerprint !== fingerprint) {
      saved.current = { fingerprint, key: randomKey() };
    }
    return saved.current.key;
  }, []);
  const done = useCallback(() => {
    saved.current = null;
  }, []);
  return { keyFor, done };
}
