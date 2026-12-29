import { useEffect, useState } from "react";

const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

function ApprovalPage({ token }) {
  const [approval, setApproval] = useState(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [decidedBy, setDecidedBy] = useState("");
  const [comment, setComment] = useState("");
  const [result, setResult] = useState(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    fetch(`${API_URL}/approvals/${encodeURIComponent(token)}`)
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || `Failed to load approval (HTTP ${res.status})`);
        }
        return data;
      })
      .then((data) => {
        setApproval(data);
        setDecidedBy(data.assigned_to || "");
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [token]);

  async function handleDecision(decision) {
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch(
        `${API_URL}/approvals/${encodeURIComponent(token)}/decision`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision,
            decided_by: decidedBy.trim() || null,
            comment: comment.trim() || null,
          }),
        }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Request failed (HTTP ${res.status})`);
      }
      setResult(data);
      setApproval((prev) =>
        prev
          ? {
              ...prev,
              status: data.approval_status,
              can_decide: false,
              already_used: true,
              decided_by: decidedBy.trim() || prev.assigned_to,
              decision_comment: comment.trim() || null,
            }
          : prev
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main
      style={{
        fontFamily: "system-ui, sans-serif",
        maxWidth: "680px",
        margin: "2rem auto",
        padding: "0 1rem",
      }}
    >
      <h1>Workflow Approval</h1>

      {loading && <p>Loading approval details...</p>}
      {error && (
        <p style={{ color: "#b91c1c", background: "#fee2e2", padding: "0.75rem", borderRadius: "6px" }}>
          {error}
        </p>
      )}

      {approval && (
        <section style={{ border: "1px solid #d1d5db", borderRadius: "8px", padding: "1.25rem" }}>
          <p><strong>Workflow:</strong> {approval.workflow_name}</p>
          <p><strong>Step:</strong> {approval.step_key || "—"}</p>
          <p><strong>Run ID:</strong> <code>{approval.run_id}</code></p>
          <p><strong>Status:</strong> <code>{approval.status}</code></p>
          {approval.expires_at && (
            <p><strong>Expires at:</strong> {new Date(approval.expires_at).toLocaleString()}</p>
          )}

          <h3>Run Input Data</h3>
          <pre
            style={{
              background: "#f3f4f6",
              padding: "0.75rem",
              borderRadius: "6px",
              overflowX: "auto",
            }}
          >
            {JSON.stringify(approval.run_input_payload, null, 2)}
          </pre>

          {result && (
            <p style={{ color: "#065f46", background: "#d1fae5", padding: "0.75rem", borderRadius: "6px" }}>
              Decision recorded: <strong>{result.approval_status}</strong>. Run status:{" "}
              <code>{result.run_status}</code>.
            </p>
          )}

          {!result && approval.already_used && (
            <p style={{ color: "#92400e", background: "#fef3c7", padding: "0.75rem", borderRadius: "6px" }}>
              This approval link has already been used (status: <strong>{approval.status}</strong>).
            </p>
          )}

          {!result && !approval.already_used && approval.expired && (
            <p style={{ color: "#991b1b", background: "#fee2e2", padding: "0.75rem", borderRadius: "6px" }}>
              This approval link has expired and can no longer be used.
            </p>
          )}

          {approval.can_decide && (
            <div style={{ marginTop: "1rem", display: "grid", gap: "0.75rem" }}>
              <label>
                Decided by (optional)
                <input
                  type="text"
                  value={decidedBy}
                  onChange={(e) => setDecidedBy(e.target.value)}
                  placeholder="your.email@example.com"
                  style={{ display: "block", width: "100%", padding: "0.5rem", marginTop: "0.25rem", boxSizing: "border-box" }}
                />
              </label>
              <label>
                Comment (optional)
                <textarea
                  rows={3}
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  placeholder="Add a note for the audit log..."
                  style={{ display: "block", width: "100%", padding: "0.5rem", marginTop: "0.25rem", boxSizing: "border-box" }}
                />
              </label>
              <div style={{ display: "flex", gap: "0.75rem" }}>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => handleDecision("approve")}
                  style={{
                    background: "#15803d",
                    color: "#fff",
                    border: "none",
                    padding: "0.6rem 1.25rem",
                    borderRadius: "6px",
                    cursor: submitting ? "not-allowed" : "pointer",
                  }}
                >
                  Approve
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => handleDecision("reject")}
                  style={{
                    background: "#b91c1c",
                    color: "#fff",
                    border: "none",
                    padding: "0.6rem 1.25rem",
                    borderRadius: "6px",
                    cursor: submitting ? "not-allowed" : "pointer",
                  }}
                >
                  Reject
                </button>
              </div>
            </div>
          )}
        </section>
      )}
    </main>
  );
}

export default ApprovalPage;
