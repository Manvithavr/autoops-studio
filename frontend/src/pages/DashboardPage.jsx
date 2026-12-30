import { useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import CopyButton from "../components/CopyButton.jsx";
import StatusBadge from "../components/StatusBadge.jsx";

const ALL_STATUSES = [
  "pending",
  "running",
  "waiting_approval",
  "completed",
  "failed",
  "cancelled",
];

function DashboardPage({ role = null, onNavigate, onOpenRun }) {
  const [runs, setRuns] = useState([]);
  const [pendingApprovals, setPendingApprovals] = useState([]);
  const [deadLetters, setDeadLetters] = useState([]);
  const [auditStatus, setAuditStatus] = useState(null);
  const [loading, setLoading] = useState(Boolean(role));
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState(null);

  async function loadDashboard() {
    if (!role) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [runsData, approvalsData, dlData, verifyData] = await Promise.all([
        apiRequest("/runs?limit=200"),
        apiRequest("/approvals?status=pending&limit=200"),
        apiRequest("/dead-letters?resolved=false&limit=200"),
        apiRequest("/audit-log/verify"),
      ]);
      setRuns(runsData || []);
      setPendingApprovals(approvalsData || []);
      setDeadLetters(dlData || []);
      setAuditStatus(verifyData);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleReverify() {
    setVerifying(true);
    setError(null);
    try {
      const data = await apiRequest("/audit-log/verify");
      setAuditStatus(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setVerifying(false);
    }
  }

  useEffect(() => {
    loadDashboard();
  }, []);

  const countsByStatus = ALL_STATUSES.reduce((acc, status) => {
    acc[status] = 0;
    return acc;
  }, {});
  for (const run of runs) {
    countsByStatus[run.status] = (countsByStatus[run.status] || 0) + 1;
  }

  const recentRuns = runs.slice(0, 6);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Dashboard</h1>
          <p className="page-subtitle">
            Live overview of AutoOps Studio runs, approvals, failures, and audit integrity.
          </p>
        </div>
        <div className="toolbar">
          <button type="button" className="btn" onClick={loadDashboard} disabled={loading}>
            {loading ? "Refreshing..." : "Refresh"}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onNavigate("/workflows")}
          >
            New Workflow
          </button>
        </div>
      </div>

      {!role && (
        <div className="alert alert-info">
          Enter your <strong>admin</strong> or <strong>manager</strong> access key in the left sidebar and click <strong>Unlock</strong> to view live dashboard metrics.
        </div>
      )}
      {role && error && (
        <div className="alert alert-error">
          <strong>Could not load dashboard metrics:</strong> {error}
        </div>
      )}

      <div className="kpi-grid">
        <button
          type="button"
          className="kpi-card clickable"
          onClick={() => onNavigate("/runs")}
        >
          <span className="kpi-label">Total Runs</span>
          <span className="kpi-value">{loading ? "—" : runs.length}</span>
          <span className="kpi-hint">Latest 200 workflow executions</span>
        </button>

        <button
          type="button"
          className={`kpi-card clickable ${pendingApprovals.length > 0 ? "kpi-warn" : ""}`}
          onClick={() => onNavigate("/approvals")}
        >
          <span className="kpi-label">Pending Approvals</span>
          <span className="kpi-value">{loading ? "—" : pendingApprovals.length}</span>
          <span className="kpi-hint">
            {pendingApprovals.length === 0
              ? "All caught up"
              : "Awaiting human decision"}
          </span>
        </button>

        <button
          type="button"
          className={`kpi-card clickable ${deadLetters.length > 0 ? "kpi-invalid" : ""}`}
          onClick={() => onNavigate("/dead-letters")}
        >
          <span className="kpi-label">Unresolved Dead Letters</span>
          <span className="kpi-value">{loading ? "—" : deadLetters.length}</span>
          <span className="kpi-hint">
            {deadLetters.length === 0
              ? "No failed jobs queued"
              : "Permanent errors or exhausted retries"}
          </span>
        </button>

        <div
          className={`kpi-card ${
            auditStatus
              ? auditStatus.valid
                ? "kpi-valid"
                : "kpi-invalid"
              : ""
          }`}
        >
          <span className="kpi-label">Audit Hash Chain</span>
          <span className="kpi-value" style={{ fontSize: "22px", marginTop: "0.2rem" }}>
            {auditStatus ? (
              <StatusBadge status={auditStatus.valid ? "valid" : "invalid"} />
            ) : (
              "—"
            )}
          </span>
          <span className="kpi-hint">
            {auditStatus
              ? auditStatus.valid
                ? `${auditStatus.checked_entries} / ${auditStatus.total_entries} entries intact`
                : `Broken at sequence #${auditStatus.broken_at_sequence}`
              : !role
              ? "Unlock with access key"
              : loading
              ? "Checking SHA-256 chain..."
              : "Unavailable — API request failed"}
          </span>
          <div className="toolbar" style={{ marginTop: "0.35rem" }}>
            <button
              type="button"
              className="btn btn-sm"
              onClick={handleReverify}
              disabled={verifying || loading}
            >
              {verifying ? "Verifying..." : "Re-verify"}
            </button>
            <button
              type="button"
              className="btn-link text-sm"
              onClick={() => onNavigate("/audit-log")}
            >
              Open Audit Log
            </button>
          </div>
        </div>
      </div>

      <section className="card">
        <div className="card-header">
          <h2>Runs by Status</h2>
          <button
            type="button"
            className="btn-link text-sm"
            onClick={() => onNavigate("/runs")}
          >
            View all runs
          </button>
        </div>
        <div className="status-breakdown">
          {ALL_STATUSES.map((status) => (
            <button
              key={status}
              type="button"
              className="status-tile"
              onClick={() => onNavigate("/runs", { statusFilter: status })}
            >
              <StatusBadge status={status} />
              <span className="status-tile-count">
                {loading ? "—" : countsByStatus[status]}
              </span>
            </button>
          ))}
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <h2>Recent Runs</h2>
          <button
            type="button"
            className="btn-link text-sm"
            onClick={() => onNavigate("/runs")}
          >
            Open Runs page
          </button>
        </div>

        {loading && <p className="muted">Loading recent runs...</p>}
        {!loading && role && recentRuns.length === 0 && (
          <div className="empty-state">
            <p className="empty-state-title">No runs yet</p>
            <p>Go to Workflows and click “Run workflow” to trigger your first execution.</p>
          </div>
        )}
        {!loading && !role && (
          <div className="empty-state">
            <p className="empty-state-title">Locked</p>
            <p>Enter an access key in the sidebar to view recent runs.</p>
          </div>
        )}
        {!loading && recentRuns.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Run ID</th>
                  <th>Trigger</th>
                  <th>Status</th>
                  <th>Started</th>
                  <th>Completed</th>
                </tr>
              </thead>
              <tbody>
                {recentRuns.map((run) => (
                  <tr
                    key={run.id}
                    className="clickable"
                    onClick={() => onOpenRun(run.id)}
                  >
                    <td>
                      <span className="id-cell">
                        <code title={run.id}>{shortValue(run.id, 13)}</code>
                        <CopyButton value={run.id} compact />
                      </span>
                    </td>
                    <td>{run.trigger_type}</td>
                    <td>
                      <StatusBadge status={run.status} />
                    </td>
                    <td>{formatDate(run.started_at)}</td>
                    <td>{formatDate(run.completed_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export default DashboardPage;
