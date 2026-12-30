import { Fragment, useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import CopyButton from "../components/CopyButton.jsx";
import StatusBadge from "../components/StatusBadge.jsx";

function AuditLogPage({ role = null }) {
  const [entries, setEntries] = useState([]);
  const [entityTypeFilter, setEntityTypeFilter] = useState("");
  const [loading, setLoading] = useState(Boolean(role));
  const [error, setError] = useState(null);
  const [expandedId, setExpandedId] = useState(null);

  const [verifying, setVerifying] = useState(false);
  const [verifyResult, setVerifyResult] = useState(null);
  const [verifyError, setVerifyError] = useState(null);

  async function loadEntries(entityType = entityTypeFilter) {
    if (!role) {
      setLoading(false);
      return;
    }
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
            Append-only SHA-256 hash-chained audit trail protected by PostgreSQL immutability triggers.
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
            <option value="dead_letter">dead_letter</option>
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

      {verifyError && (
        <div className="alert alert-error">
          <strong>Verification request failed:</strong> {verifyError}
        </div>
      )}
      {verifyResult && (
        <div
          className={`alert ${verifyResult.valid ? "alert-success" : "alert-error"}`}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "0.55rem", flexWrap: "wrap" }}>
            <StatusBadge status={verifyResult.valid ? "valid" : "invalid"} />
            <strong>
              {verifyResult.valid
                ? `Hash chain intact (${verifyResult.checked_entries} / ${verifyResult.total_entries} entries verified).`
                : `Tampering detected at sequence #${verifyResult.broken_at_sequence}!`}
            </strong>
          </div>
          {!verifyResult.valid && (
            <div style={{ marginTop: "0.55rem", fontSize: "12.5px", display: "grid", gap: "0.25rem" }}>
              <div>
                <strong>Reason:</strong> {verifyResult.reason}
              </div>
              {verifyResult.broken_at_id && (
                <div className="id-cell">
                  <strong>Entry ID:</strong> <code>{verifyResult.broken_at_id}</code>
                  <CopyButton value={verifyResult.broken_at_id} compact />
                </div>
              )}
              {verifyResult.expected_hash && (
                <div className="id-cell">
                  <strong>Expected hash:</strong>{" "}
                  <code>{verifyResult.expected_hash}</code>
                  <CopyButton value={verifyResult.expected_hash} compact />
                </div>
              )}
              {verifyResult.actual_hash && (
                <div className="id-cell">
                  <strong>Actual hash:</strong>{" "}
                  <code>{verifyResult.actual_hash}</code>
                  <CopyButton value={verifyResult.actual_hash} compact />
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <section className="card">
        <div className="card-header">
          <h2>Entries ({entries.length})</h2>
        </div>
        {!role && (
          <div className="alert alert-info">
            Enter your <strong>admin</strong> or <strong>manager</strong> access key in the sidebar to view and verify the audit log.
          </div>
        )}
        {role && error && (
          <div className="alert alert-error">
            <strong>Unable to load audit log:</strong> {error}
          </div>
        )}
        {loading && <p className="muted">Loading audit log...</p>}
        {role && !loading && !error && entries.length === 0 && (
          <div className="empty-state">
            <p className="empty-state-title">No audit entries recorded yet</p>
            <p>Trigger a workflow run to populate the hash-chained audit trail.</p>
          </div>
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
                          <div className="id-cell text-sm muted">
                            <code title={entry.entity_id}>
                              {shortValue(entry.entity_id, 10)}
                            </code>
                            <CopyButton value={entry.entity_id} compact />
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
                          <div style={{ fontSize: "12px", display: "grid", gap: "0.3rem", marginBottom: "0.45rem" }}>
                            <div className="id-cell">
                              <strong>ID:</strong> <code>{entry.id}</code>
                              <CopyButton value={entry.id} compact />
                            </div>
                            <div className="id-cell">
                              <strong>prev_hash:</strong>{" "}
                              <code>{entry.prev_hash}</code>
                              <CopyButton value={entry.prev_hash} compact />
                            </div>
                            <div className="id-cell">
                              <strong>entry_hash:</strong>{" "}
                              <code>{entry.entry_hash}</code>
                              <CopyButton value={entry.entry_hash} compact />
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
