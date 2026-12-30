export const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

// Stored strictly in memory (cleared on page reload or clicking Clear)
let _accessKey = "";

export function setAccessKey(key) {
  _accessKey = typeof key === "string" ? key.trim() : "";
}

export function getAccessKey() {
  return _accessKey;
}

export async function apiRequest(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };

  if (_accessKey && !headers["X-API-Key"]) {
    headers["X-API-Key"] = _accessKey;
  }

  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...options,
      headers,
    });
  } catch (err) {
    throw new Error(
      `Cannot reach the API at ${API_URL}. Make sure the backend service is running. (${err.message})`
    );
  }

  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json")
    ? await response.json().catch(() => null)
    : await response.text().catch(() => null);

  if (!response.ok) {
    const message =
      data && typeof data === "object" && data.detail
        ? typeof data.detail === "string"
          ? data.detail
          : JSON.stringify(data.detail)
        : `Request failed (HTTP ${response.status})`;
    throw new Error(message);
  }

  return data;
}

export function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

export function shortValue(value, length = 12) {
  if (!value) return "—";
  const text = String(value);
  return text.length > length ? `${text.slice(0, length)}…` : text;
}
