import { useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import StatusBadge from "../components/StatusBadge.jsx";

const RUN_STATUSES = [
  "",
  "pending",
  "running",
  "waiting_approval",
  "completed",
  "failed",
  "cancelled",
];

function RunsPage({ initialRunId = null }) {
  const [runs, setRuns] = useState([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [selectedRunId, setSelectedRunId] = useState(initialRunId);
  const [runDetail, setRunDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState(null);

  async function loadRuns(filter = statusFilter) {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ limit: "100" });
      if (filter) qs.set("status", filter);
      const data = await apiRequest(`/runs?${qs.toString()}`);
      setRuns(data || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function loadRunDetail(runId) {
    if (!runId) {
      setRunDetail(null);
      return;
    }
    setDetailLoading(true);
    setDetailError(null);
    try {
      const data = await apiRequest(`/runs/${encodeURIComponent(runId)}`);
      setRunDetail(data);
    } catch (err) {
      setDetailError(err.message);
      setRunDetail(null);
    } finally {
      setDetailLoading(false);
    }
  }

  useEffect(() => {
    loadRuns(statusFilter);
  }, [statusFilter]);

  useEffect(() => {
    if (selectedRunId) {
      loadRunDetail(selectedRunId);
    }
  }, [selectedRunId]);

  useEffect(() => {
    if (initialRunId) {
      setSelectedRunId(initialRunId);
    }
  }, [initialRunId]);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Runs</h1>
          <p className="page-subtitle">
            Monitor workflow runs and click a row to inspect its step details.
          </p>
        </div>
        <div className="toolbar">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter runs by status"
          >
            {RUN_STATUSES.map((value) => (
              <option key={value || "all"} value={value}>
                {value ? value : "All statuses"}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn"
            onClick={() => {
              loadRuns(statusFilter);
              if (selectedRunId) loadRunDetail(selectedRunId);
            }}
            disabled={loading}
          >
            Refresh
          </button>
        </div>
      </div>

      <section className="card">
        <h2>Runs ({runs.length})</h2>
        {error && <div className="alert alert-error">{error}</div>}
        {loading && <p>Loading runs...</p>}
        {!loading && !error && runs.length === 0 && (
          <p className="empty-state">No runs found.</p>
        )}
        {!loading && runs.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Run ID</th>
                  <th>Workflow ID</th>
                  <th>Trigger</th>
                  <th>Status</th>
                  <th>Started</th>
                  <th>Completed</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr
                    key={run.id}
                    className={`clickable ${selectedRunId === run.id ? "selected-row" : ""}`}
                    onClick={() => setSelectedRunId(run.id)}
                  >
                    <td>
                      <code title={run.id}>{shortValue(run.id, 13)}</code>
                    </td>
                    <td>
                      <code title={run.workflow_id}>
                        {shortValue(run.workflow_id, 13)}
                      </code>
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

      {selectedRunId && (
        <section className="card">
          <div className="page-header" style={{ marginBottom: "0.75rem" }}>
            <h2 style={{ margin: 0 }}>Run Details</h2>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setSelectedRunId(null);
                setRunDetail(null);
              }}
            >
              Close
            </button>
          </div>

          {detailLoading && <p>Loading step details...</p>}
          {detailError && <div className="alert alert-error">{detailError}</div>}

          {runDetail && (
            <>
              <div className="meta-row">
                <span>
                  <strong>Run ID:</strong> <code>{runDetail.id}</code>
                </span>
                <span>
                  <strong>Status:</strong> <StatusBadge status={runDetail.status} />
                </span>
                <span>
                  <strong>Trigger:</strong> {runDetail.trigger_type}
                </span>
              </div>

              {runDetail.error_message && (
                <div className="alert alert-error">{runDetail.error_message}</div>
              )}

              <h3>Steps ({(runDetail.step_runs || []).length})</h3>
              {(!runDetail.step_runs || runDetail.step_runs.length === 0) ? (
                <p className="empty-state">No step runs recorded yet.</p>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Step Key</th>
                        <th>Type</th>
                        <th>Status</th>
                        <th>Attempt</th>
                        <th>Output / Error</th>
                      </tr>
                    </thead>
                    <tbody>
                      {runDetail.step_runs.map((step) => (
                        <tr key={step.id}>
                          <td>{step.sequence}</td>
                          <td>
                            <code>{step.step_key}</code>
                          </td>
                          <td>{step.step_type}</td>
                          <td>
                            <StatusBadge status={step.status} />
                          </td>
                          <td>{step.attempt}</td>
                          <td>
                            {step.error_message && (
                              <div className="error-cell">{step.error_message}</div>
                            )}
                            {step.output_payload && (
                              <pre className="json-box">
                                {JSON.stringify(step.output_payload, null, 2)}
                              </pre>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <h3>Input Payload</h3>
              <pre className="json-box">
                {JSON.stringify(runDetail.input_payload, null, 2)}
              </pre>

              {runDetail.output_payload && (
                <>
                  <h3>Output Payload</h3>
                  <pre className="json-box">
                    {JSON.stringify(runDetail.output_payload, null, 2)}
                  </pre>
                </>
              )}
            </>
          )}
        </section>
      )}
    </div>
  );
}

export default RunsPage;
