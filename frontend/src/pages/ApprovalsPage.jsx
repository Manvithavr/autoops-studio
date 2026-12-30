import { useEffect, useRef, useState } from "react";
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

function ApprovalsPage({ onOpenRun }) {
  const [approvals, setApprovals] = useState([]);
  const [statusFilter, setStatusFilter] = useState("pending");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Decision panel state (calls existing POST /approvals/{token}/decision without backend changes)
  const [activeApproval, setActiveApproval] = useState(null);
  const [tokenInput, setTokenInput] = useState("");
  const [decidedBy, setDecidedBy] = useState("");
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [decisionError, setDecisionError] = useState(null);
  const [decisionSuccess, setDecisionSuccess] = useState(null);
  const decisionCardRef = useRef(null);
  const tokenInputRef = useRef(null);

  async function loadApprovals(filter = statusFilter) {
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

  function openDecisionPanel(item) {
    setActiveApproval(item);
    setDecidedBy(item.assigned_to || "");
    setComment("");
    setTokenInput("");
    setDecisionError(null);
    setDecisionSuccess(null);
    if (decisionCardRef.current) {
      decisionCardRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    window.setTimeout(() => {
      if (tokenInputRef.current) tokenInputRef.current.focus();
    }, 150);
  }

  async function submitDecision(decision) {
    setDecisionError(null);
    setDecisionSuccess(null);

    const token = extractToken(tokenInput);
    if (!token) {
      setDecisionError(
        "Paste the one-time approval link or token from the email (for security, tokens are not returned by GET /approvals)."
      );
      return;
    }

    setSubmitting(true);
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
        `Decision recorded: ${resp.approval_status}. Run status is now ${resp.run_status}.`
      );
      setTokenInput("");
      setComment("");
      setActiveApproval(null);
      await loadApprovals(statusFilter);
    } catch (err) {
      setDecisionError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Pending Approvals</h1>
          <p className="page-subtitle">
            Review approval requests waiting for a human decision and record Approve or Reject actions.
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

      {decisionSuccess && <div className="alert alert-success">{decisionSuccess}</div>}

      <section className="card" ref={decisionCardRef}>
        <div className="card-header">
          <div>
            <h2>
              {activeApproval
                ? `Decide Approval (${shortValue(activeApproval.id, 13)})`
                : "Submit Approval Decision"}
            </h2>
            <p className="page-subtitle">
              Paste the one-time approval URL or token from Mailpit / email, add an optional comment, and click Approve or Reject.
            </p>
          </div>
          {activeApproval && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setActiveApproval(null)}
            >
              Clear selection
            </button>
          )}
        </div>

        {decisionError && <div className="alert alert-error">{decisionError}</div>}

        <div className="form-grid">
          <label className="field">
            Approval link or token
            <input
              ref={tokenInputRef}
              type="text"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="http://localhost:5173/approvals/... or raw token"
            />
          </label>
          <label className="field">
            Decided by (optional)
            <input
              type="text"
              value={decidedBy}
              onChange={(e) => setDecidedBy(e.target.value)}
              placeholder="manager@example.com"
            />
          </label>
        </div>

        <label className="field">
          Comment (optional)
          <textarea
            rows={2}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Add an optional note saved to the audit log..."
          />
        </label>

        <div className="toolbar" style={{ marginTop: "0.85rem" }}>
          <button
            type="button"
            className="btn btn-success"
            disabled={submitting}
            onClick={() => submitDecision("approve")}
          >
            {submitting ? "Submitting..." : "Approve"}
          </button>
          <button
            type="button"
            className="btn btn-danger"
            disabled={submitting}
            onClick={() => submitDecision("reject")}
          >
            {submitting ? "Submitting..." : "Reject"}
          </button>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <h2>Approvals ({approvals.length})</h2>
        </div>
        {error && (
          <div className="alert alert-error">
            <strong>Unable to load approvals:</strong> {error}
          </div>
        )}
        {loading && <p className="muted">Loading approvals...</p>}
        {!loading && !error && approvals.length === 0 && (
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
                {approvals.map((item) => (
                  <tr
                    key={item.id}
                    className={activeApproval?.id === item.id ? "selected-row" : ""}
                  >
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
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          onClick={() => openDecisionPanel(item)}
                        >
                          Approve / Reject
                        </button>
                      ) : (
                        <span className="muted text-sm">Completed</span>
                      )}
                    </td>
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

export default ApprovalsPage;
