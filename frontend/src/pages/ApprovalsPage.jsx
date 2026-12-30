import { useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import CopyButton from "../components/CopyButton.jsx";
import StatusBadge from "../components/StatusBadge.jsx";

const APPROVAL_STATUSES = ["pending", "", "approved", "rejected", "expired"];

function extractToken(rawInput) {
  const trimmed = String(rawInput || "").trim();
  if (!trimmed) return "";
  const match = trimmed.match(/\/approvals\/([^/?#]+)/);
  return match ? decodeURIComponent(match[1]) : trimmed;
}

function ApprovalsPage({ role = null, onOpenRun }) {
  const [approvals, setApprovals] = useState([]);
  const [statusFilter, setStatusFilter] = useState("pending");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [decidedBy, setDecidedBy] = useState("");
  const [comment, setComment] = useState("");
  const [submittingId, setSubmittingId] = useState(null);
  const [decisionError, setDecisionError] = useState(null);
  const [decisionSuccess, setDecisionSuccess] = useState(null);

  // Optional token-based fallback for pasted emailed links
  const [tokenInput, setTokenInput] = useState("");
  const [tokenSubmitting, setTokenSubmitting] = useState(false);

  async function loadApprovals(filter = statusFilter) {
    if (!role) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ limit: "100" });
      if (filter) qs.set("status", filter);
      const data = await apiRequest(`/approvals?${qs.toString()}`);
      setApprovals(data || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadApprovals(statusFilter);
  }, [statusFilter]);

  async function handleRoleDecision(item, decision) {
    setDecisionError(null);
    setDecisionSuccess(null);
    setSubmittingId(item.id);
    try {
      const resp = await apiRequest(
        `/approvals/id/${encodeURIComponent(item.id)}/decision`,
        {
          method: "POST",
          body: JSON.stringify({
            decision,
            decided_by: decidedBy.trim() || null,
            comment: comment.trim() || null,
          }),
        }
      );
      setDecisionSuccess(
        `Decision recorded: ${resp.approval_status}. Run status is now ${resp.run_status}.`
      );
      setComment("");
      await loadApprovals(statusFilter);
    } catch (err) {
      setDecisionError(err.message);
    } finally {
      setSubmittingId(null);
    }
  }

  async function handleTokenDecision(decision) {
    setDecisionError(null);
    setDecisionSuccess(null);
    const token = extractToken(tokenInput);
    if (!token) {
      setDecisionError("Paste a one-time approval URL or token from the email.");
      return;
    }
    setTokenSubmitting(true);
    try {
      const resp = await apiRequest(`/approvals/${encodeURIComponent(token)}/decision`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          decided_by: decidedBy.trim() || null,
          comment: comment.trim() || null,
        }),
      });
      setDecisionSuccess(
        `Decision recorded via token: ${resp.approval_status}. Run status is now ${resp.run_status}.`
      );
      setTokenInput("");
      setComment("");
      await loadApprovals(statusFilter);
    } catch (err) {
      setDecisionError(err.message);
    } finally {
      setTokenSubmitting(false);
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Pending Approvals</h1>
          <p className="page-subtitle">
            Approve or reject pending workflow runs using a manager or admin access key.
          </p>
        </div>
        <div className="toolbar">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter approvals by status"
          >
            {APPROVAL_STATUSES.map((value) => (
              <option key={value || "all"} value={value}>
                {value ? value : "All statuses"}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn"
            onClick={() => loadApprovals(statusFilter)}
            disabled={loading}
          >
            Refresh
          </button>
        </div>
      </div>

      {!role && (
        <div className="alert alert-info">
          Enter your <strong>manager</strong> or <strong>admin</strong> access key in the sidebar to view and decide pending approvals. (Emailed one-time approval links continue working without a key.)
        </div>
      )}
      {decisionError && <div className="alert alert-error">{decisionError}</div>}
      {decisionSuccess && <div className="alert alert-success">{decisionSuccess}</div>}

      <section className="card">
        <div className="card-header">
          <h2>Decision Notes (applied when clicking Approve / Reject)</h2>
        </div>
        <div className="form-grid">
          <label className="field">
            Decided by (optional)
            <input
              type="text"
              value={decidedBy}
              onChange={(e) => setDecidedBy(e.target.value)}
              placeholder="manager@example.com"
            />
          </label>
          <label className="field">
            Comment (optional)
            <input
              type="text"
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Optional note saved to the audit log..."
            />
          </label>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <h2>Approvals ({approvals.length})</h2>
        </div>
        {role && error && (
          <div className="alert alert-error">
            <strong>Unable to load approvals:</strong> {error}
          </div>
        )}
        {loading && <p className="muted">Loading approvals...</p>}
        {role && !loading && !error && approvals.length === 0 && (
          <div className="empty-state">
            <p className="empty-state-title">
              No {statusFilter || ""} approvals found
            </p>
            <p>
              {statusFilter === "pending"
                ? "All approval steps are caught up. Trigger a high-value receipt to create a new one."
                : "Try switching the status filter above to view other approvals."}
            </p>
          </div>
        )}
        {!loading && approvals.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Approval ID</th>
                  <th>Run ID</th>
                  <th>Assigned To</th>
                  <th>Status</th>
                  <th>Expires At</th>
                  <th>Decided By</th>
                  <th>Comment</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {approvals.map((item) => {
                  const busy = submittingId === item.id;
                  return (
                    <tr key={item.id}>
                      <td>
                        <span className="id-cell">
                          <code title={item.id}>{shortValue(item.id, 13)}</code>
                          <CopyButton value={item.id} compact />
                        </span>
                      </td>
                      <td>
                        <span className="id-cell">
                          <button
                            type="button"
                            className="btn-link"
                            onClick={() => onOpenRun(item.run_id)}
                            title={item.run_id}
                          >
                            <code>{shortValue(item.run_id, 13)}</code>
                          </button>
                          <CopyButton value={item.run_id} compact />
                        </span>
                      </td>
                      <td>{item.assigned_to || "—"}</td>
                      <td>
                        <StatusBadge status={item.status} />
                      </td>
                      <td>{formatDate(item.expires_at)}</td>
                      <td>
                        {item.decided_by || "—"}
                        {item.decided_at && (
                          <div className="muted text-sm">
                            {formatDate(item.decided_at)}
                          </div>
                        )}
                      </td>
                      <td>{item.decision_comment || "—"}</td>
                      <td>
                        {item.status === "pending" ? (
                          <div className="row-actions">
                            <button
                              type="button"
                              className="btn btn-sm btn-success"
                              disabled={busy || !role}
                              onClick={() => handleRoleDecision(item, "approve")}
                            >
                              {busy ? "..." : "Approve"}
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-danger"
                              disabled={busy || !role}
                              onClick={() => handleRoleDecision(item, "reject")}
                            >
                              {busy ? "..." : "Reject"}
                            </button>
                          </div>
                        ) : (
                          <span className="muted text-sm">Completed</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card">
        <div className="card-header">
          <div>
            <h2>Or Decide Using an Emailed One-Time Link / Token</h2>
            <p className="page-subtitle">
              Works directly with the single-use expiring token without needing an access key.
            </p>
          </div>
        </div>
        <div className="toolbar">
          <input
            type="text"
            style={{ flex: 1, minWidth: "260px" }}
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder="http://localhost:5173/approvals/... or raw token"
          />
          <button
            type="button"
            className="btn btn-success"
            disabled={tokenSubmitting}
            onClick={() => handleTokenDecision("approve")}
          >
            Approve by token
          </button>
          <button
            type="button"
            className="btn btn-danger"
            disabled={tokenSubmitting}
            onClick={() => handleTokenDecision("reject")}
          >
            Reject by token
          </button>
        </div>
      </section>
    </div>
  );
}

export default ApprovalsPage;
