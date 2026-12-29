import { useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import StatusBadge from "../components/StatusBadge.jsx";

const APPROVAL_STATUSES = ["pending", "", "approved", "rejected", "expired"];

function ApprovalsPage({ onOpenRun }) {
  const [approvals, setApprovals] = useState([]);
  const [statusFilter, setStatusFilter] = useState("pending");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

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

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Pending Approvals</h1>
          <p className="page-subtitle">
            Track human approval steps waiting for a decision. Decisions are submitted
            from the one-time expiring link emailed to the approver.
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

      <section className="card">
        <h2>
          Approvals ({approvals.length})
        </h2>
        {error && <div className="alert alert-error">{error}</div>}
        {loading && <p>Loading approvals...</p>}
        {!loading && !error && approvals.length === 0 && (
          <p className="empty-state">
            No {statusFilter || ""} approvals found.
          </p>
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
                </tr>
              </thead>
              <tbody>
                {approvals.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <code title={item.id}>{shortValue(item.id, 13)}</code>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn-link"
                        onClick={() => onOpenRun(item.run_id)}
                        title={item.run_id}
                      >
                        <code>{shortValue(item.run_id, 13)}</code>
                      </button>
                    </td>
                    <td>{item.assigned_to || "—"}</td>
                    <td>
                      <StatusBadge status={item.status} />
                    </td>
                    <td>{formatDate(item.expires_at)}</td>
                    <td>
                      {item.decided_by || "—"}
                      {item.decided_at && (
                        <div style={{ fontSize: "12px", color: "#64748b" }}>
                          {formatDate(item.decided_at)}
                        </div>
                      )}
                    </td>
                    <td>{item.decision_comment || "—"}</td>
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
