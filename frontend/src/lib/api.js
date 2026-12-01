// One place for every call to the backend.

const TOKEN_KEY = "tracker.token";

// sessionStorage is separate for each tab, so two demo users can be logged in
// side by side. The token is gone when the tab closes.
export const session = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (token) => sessionStorage.setItem(TOKEN_KEY, token),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

let onSignedOut = () => {};
export function setSignedOutHandler(handler) {
  onSignedOut = handler;
}

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }

  /** True when the request may or may not have been carried out. */
  get outcomeUnknown() {
    return this.status === 0 || this.status >= 500;
  }
}

async function toError(response, tokenUsed) {
  let data = null;
  try {
    data = await response.json();
  } catch {
    // no JSON body, for example when the API is not running
  }
  // The AI features answer 503 with a message that the user should see.
  if (!data || (response.status >= 500 && !data.code?.startsWith("AI_"))) {
    return new ApiError(response.status, "SERVER_ERROR",
      "The server did not answer properly. Check that the API is running.");
  }
  let message = data.message || data.detail || "The request failed";
  if (data.code === "VALIDATION_ERROR") {
    message = data.errors
      .map((e) => `${e.field.replace(/^(body|query)\./, "")}: ${e.message}`)
      .join("; ");
  }
  // The login expired: forget the token and show the login page.
  if (data.code === "INVALID_TOKEN" && tokenUsed === session.get()) {
    session.clear();
    onSignedOut();
  }
  return new ApiError(response.status, data.code, message, data.details);
}

async function send(path, { method = "GET", body, form, headers = {} } = {}) {
  const token = session.get();
  const allHeaders = { ...headers };
  if (token) allHeaders.Authorization = `Bearer ${token}`;
  let payload;
  if (form) {
    payload = new URLSearchParams(form);
  } else if (body !== undefined) {
    allHeaders["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(`/api${path}`, { method, headers: allHeaders, body: payload });
  } catch {
    throw new ApiError(0, "NETWORK", "Cannot reach the server. Check your connection.");
  }
  if (!response.ok) throw await toError(response, token);
  return response;
}

export async function api(path, options) {
  const response = await send(path, options);
  if (response.status === 204) return null;
  try {
    return await response.json();
  } catch {
    throw new ApiError(0, "NETWORK", "The answer from the server was cut off.");
  }
}

/** Download a file. A plain link cannot send the login token, so fetch it first. */
export async function download(path, filename) {
  const response = await send(path);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Build "?a=1&b=2", leaving out empty values. */
export function query(params) {
  const search = new URLSearchParams(
    Object.entries(params).filter(([, value]) => value !== "" && value != null),
  ).toString();
  return search ? `?${search}` : "";
}
