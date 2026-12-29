import { Fragment, useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import StatusBadge from "../components/StatusBadge.jsx";

function AuditLogPage() {
  const [entries, setEntries] = useState([]);
  const [entityTypeFilter, setEntityTypeFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [expandedId, setExpandedId] = useState(null);

  const [verifying, setVerifying] = useState(false);
  const [verifyResult, setVerifyResult] = useState(null);
  const [verifyError, setVerifyError] = useState(null);

  async function loadEntries(entityType = entityTypeFilter) {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ limit: "200" });
      if (entityType) qs.set("entity_type", entityType);
      const data = await apiRequest(`/audit-log?${qs.toString()}`);
      setEntries(data || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleVerify() {
    setVerifying(true);
    setVerifyError(null);
    try {
      const data = await apiRequest("/audit-log/verify");
      setVerifyResult(data);
    } catch (err) {
      setVerifyError(err.message);
      setVerifyResult(null);
    } finally {
      setVerifying(false);
    }
  }

  useEffect(() => {
    loadEntries(entityTypeFilter);
  }, [entityTypeFilter]);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Audit Log</h1>
          <p className="page-subtitle">
            Append-only SHA-256 hash-chained audit trail across all runs and decisions.
          </p>
        </div>
        <div className="toolbar">
          <select
            value={entityTypeFilter}
            onChange={(e) => setEntityTypeFilter(e.target.value)}
            aria-label="Filter audit log by entity type"
          >
            <option value="">All entities</option>
            <option value="run">run</option>
            <option value="step_run">step_run</option>
            <option value="approval">approval</option>
            <option value="workflow">workflow</option>
          </select>
          <button
            type="button"
            className="btn"
            onClick={() => loadEntries(entityTypeFilter)}
            disabled={loading}
          >
            Refresh
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleVerify}
            disabled={verifying}
          >
            {verifying ? "Verifying..." : "Verify Hash Chain"}
          </button>
        </div>
      </div>

      {verifyError && <div className="alert alert-error">{verifyError}</div>}
      {verifyResult && (
        <div
          className={`alert ${verifyResult.valid ? "alert-success" : "alert-error"}`}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <StatusBadge status={verifyResult.valid ? "valid" : "invalid"} />
            <strong>
              {verifyResult.valid
                ? `Hash chain intact (${verifyResult.checked_entries} / ${verifyResult.total_entries} entries verified).`
                : `Tampering detected at sequence #${verifyResult.broken_at_sequence}!`}
            </strong>
          </div>
          {!verifyResult.valid && (
            <div style={{ marginTop: "0.5rem", fontSize: "12.5px" }}>
              <div>
                <strong>Reason:</strong> {verifyResult.reason}
              </div>
              {verifyResult.broken_at_id && (
                <div>
                  <strong>Entry ID:</strong> <code>{verifyResult.broken_at_id}</code>
                </div>
              )}
              {verifyResult.expected_hash && (
                <div>
                  <strong>Expected hash:</strong>{" "}
                  <code>{verifyResult.expected_hash}</code>
                </div>
              )}
              {verifyResult.actual_hash && (
                <div>
                  <strong>Actual hash:</strong>{" "}
                  <code>{verifyResult.actual_hash}</code>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <section className="card">
        <h2>Entries ({entries.length})</h2>
        {error && <div className="alert alert-error">{error}</div>}
        {loading && <p>Loading audit log...</p>}
        {!loading && !error && entries.length === 0 && (
          <p className="empty-state">No audit log entries recorded yet.</p>
        )}
        {!loading && entries.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Seq</th>
                  <th>Action</th>
                  <th>Entity</th>
                  <th>Actor</th>
                  <th>Prev Hash</th>
                  <th>Entry Hash</th>
                  <th>Timestamp</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => (
                  <Fragment key={entry.id}>
                    <tr>
                      <td>
                        <strong>#{entry.sequence}</strong>
                      </td>
                      <td>
                        <code>{entry.action}</code>
                      </td>
                      <td>
                        {entry.entity_type}
                        {entry.entity_id && (
                          <div style={{ fontSize: "11.5px", color: "#64748b" }}>
                            <code title={entry.entity_id}>
                              {shortValue(entry.entity_id, 10)}
                            </code>
                          </div>
                        )}
                      </td>
                      <td>{entry.actor || "—"}</td>
                      <td>
                        <code title={entry.prev_hash}>
                          {shortValue(entry.prev_hash, 10)}
                        </code>
                      </td>
                      <td>
                        <code title={entry.entry_hash}>
                          {shortValue(entry.entry_hash, 10)}
                        </code>
                      </td>
                      <td>{formatDate(entry.created_at)}</td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() =>
                            setExpandedId((cur) =>
                              cur === entry.id ? null : entry.id
                            )
                          }
                        >
                          {expandedId === entry.id ? "Hide" : "View"}
                        </button>
                      </td>
                    </tr>
                    {expandedId === entry.id && (
                      <tr>
                        <td colSpan={8}>
                          <div style={{ fontSize: "12px", marginBottom: "0.35rem" }}>
                            <div>
                              <strong>ID:</strong> <code>{entry.id}</code>
                            </div>
                            <div>
                              <strong>prev_hash:</strong>{" "}
                              <code>{entry.prev_hash}</code>
                            </div>
                            <div>
                              <strong>entry_hash:</strong>{" "}
                              <code>{entry.entry_hash}</code>
                            </div>
                          </div>
                          <pre className="json-box">
                            {JSON.stringify(entry.details, null, 2)}
                          </pre>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export default AuditLogPage;
