import { Fragment, useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import CopyButton from "../components/CopyButton.jsx";
import StatusBadge from "../components/StatusBadge.jsx";

function DeadLettersPage({ role = null, onOpenRun }) {
  const [items, setItems] = useState([]);
  const [resolvedFilter, setResolvedFilter] = useState("false");
  const [loading, setLoading] = useState(Boolean(role));
  const [error, setError] = useState(null);
  const [expandedId, setExpandedId] = useState(null);

  const [resolutionNote, setResolutionNote] = useState("");
  const [resolvingId, setResolvingId] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [actionSuccess, setActionSuccess] = useState(null);

  async function loadDeadLetters(filter = resolvedFilter) {
    if (!role) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ limit: "100" });
      if (filter === "true" || filter === "false") {
        qs.set("resolved", filter);
      }
      const data = await apiRequest(`/dead-letters?${qs.toString()}`);
      setItems(data || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadDeadLetters(resolvedFilter);
  }, [resolvedFilter]);

  async function handleResolve(dl) {
    setActionError(null);
    setActionSuccess(null);
    setResolvingId(dl.id);
    try {
      const trimmedNote = resolutionNote.trim();
      await apiRequest(`/dead-letters/${encodeURIComponent(dl.id)}/resolve`, {
        method: "POST",
        body: JSON.stringify({ note: trimmedNote || null }),
      });
      setActionSuccess(
        `Dead letter ${shortValue(dl.id, 13)} marked as resolved and recorded in the audit log.`
      );
      setResolutionNote("");
      if (expandedId === dl.id) setExpandedId(null);
      await loadDeadLetters(resolvedFilter);
    } catch (err) {
      setActionError(err.message);
    } finally {
      setResolvingId(null);
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Dead Letters</h1>
          <p className="page-subtitle">
            Failed jobs that exhausted exponential backoff retries or hit permanent errors.
          </p>
        </div>
        <div className="toolbar">
          <select
            value={resolvedFilter}
            onChange={(e) => setResolvedFilter(e.target.value)}
            aria-label="Filter dead letters"
          >
            <option value="false">Unresolved</option>
            <option value="true">Resolved</option>
            <option value="all">All</option>
          </select>
          <button
            type="button"
            className="btn"
            onClick={() => loadDeadLetters(resolvedFilter)}
            disabled={loading}
          >
            Refresh
          </button>
        </div>
      </div>

      {actionError && <div className="alert alert-error">{actionError}</div>}
      {actionSuccess && <div className="alert alert-success">{actionSuccess}</div>}

      {role && resolvedFilter !== "true" && (
        <section className="card">
          <div className="card-header">
            <h2>Resolution Note (optional)</h2>
          </div>
          <label className="field">
            Note recorded in the audit log when clicking “Mark as resolved”
            <input
              type="text"
              value={resolutionNote}
              onChange={(e) => setResolutionNote(e.target.value)}
              placeholder="e.g., Old test failure, fixed"
            />
          </label>
        </section>
      )}

      <section className="card">
        <div className="card-header">
          <h2>Dead Letter Entries ({items.length})</h2>
        </div>
        {!role && (
          <div className="alert alert-info">
            Enter your <strong>admin</strong> or <strong>manager</strong> access key in the sidebar to view dead letters.
          </div>
        )}
        {role && error && (
          <div className="alert alert-error">
            <strong>Unable to load dead letters:</strong> {error}
          </div>
        )}
        {loading && <p className="muted">Loading dead letters...</p>}
        {role && !loading && !error && items.length === 0 && (
          <div className="empty-state">
            <p className="empty-state-title">No dead letters found</p>
            <p>
              {resolvedFilter === "false"
                ? "Everything is running cleanly with no unresolved failures."
                : "Try switching the filter to view other entries."}
            </p>
          </div>
        )}
        {!loading && items.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Task</th>
                  <th>Run ID</th>
                  <th>Retries</th>
                  <th>Error</th>
                  <th>Status</th>
                  <th>Created</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((dl) => {
                  const busy = resolvingId === dl.id;
                  return (
                    <Fragment key={dl.id}>
                      <tr>
                        <td>
                          <code>{dl.task_name}</code>
                        </td>
                        <td>
                          {dl.run_id ? (
                            <span className="id-cell">
                              <button
                                type="button"
                                className="btn-link"
                                onClick={() => onOpenRun(dl.run_id)}
                                title={dl.run_id}
                              >
                                <code>{shortValue(dl.run_id, 13)}</code>
                              </button>
                              <CopyButton value={dl.run_id} compact />
                            </span>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td>{dl.retry_count}</td>
                        <td className="error-cell">{dl.error_message}</td>
                        <td>
                          <StatusBadge
                            status={dl.resolved ? "resolved" : "unresolved"}
                          />
                          {dl.resolved_at && (
                            <div className="muted text-sm">
                              {formatDate(dl.resolved_at)}
                            </div>
                          )}
                        </td>
                        <td>{formatDate(dl.created_at)}</td>
                        <td>
                          <div className="row-actions">
                            {!dl.resolved && (
                              <button
                                type="button"
                                className="btn btn-sm btn-success"
                                disabled={busy || !role}
                                onClick={() => handleResolve(dl)}
                              >
                                {busy ? "Resolving..." : "Mark as resolved"}
                              </button>
                            )}
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() =>
                                setExpandedId((cur) => (cur === dl.id ? null : dl.id))
                              }
                            >
                              {expandedId === dl.id ? "Hide" : "Inspect"}
                            </button>
                          </div>
                        </td>
                      </tr>
                      {expandedId === dl.id && (
                        <tr>
                          <td colSpan={7}>
                            <div className="meta-row" style={{ marginBottom: "0.4rem" }}>
                              <span className="id-cell">
                                <strong>Dead Letter ID:</strong> <code>{dl.id}</code>
                                <CopyButton value={dl.id} compact />
                              </span>
                              {dl.run_id && (
                                <span className="id-cell">
                                  <strong>Run ID:</strong> <code>{dl.run_id}</code>
                                  <CopyButton value={dl.run_id} compact />
                                </span>
                              )}
                            </div>
                            <strong>Payload</strong>
                            <pre className="json-box">
                              {JSON.stringify(dl.payload, null, 2)}
                            </pre>
                            {dl.traceback && (
                              <>
                                <strong style={{ display: "block", marginTop: "0.75rem" }}>
                                  Traceback
                                </strong>
                                <pre className="json-box">{dl.traceback}</pre>
                              </>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export default DeadLettersPage;
