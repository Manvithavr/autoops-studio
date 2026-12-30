import { useCallback, useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import CopyButton from "../components/CopyButton.jsx";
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

function formatDuration(startedAt, completedAt) {
  if (!startedAt || !completedAt) return null;
  const startMs = new Date(startedAt).getTime();
  const endMs = new Date(completedAt).getTime();
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || endMs < startMs) return null;
  const diffMs = endMs - startMs;
  if (diffMs < 1000) return `${diffMs} ms`;
  return `${(diffMs / 1000).toFixed(2)} s`;
}

function getTimelineGlyph(status, sequence) {
  if (status === "completed") return "✓";
  if (status === "failed") return "!";
  if (status === "waiting_approval") return "…";
  if (status === "skipped") return "–";
  if (status === "running") return "↻";
  return String(sequence);
}

function RunsPage({ role = null, initialRunId = null, initialStatusFilter = "" }) {
  const [runs, setRuns] = useState([]);
  const [statusFilter, setStatusFilter] = useState(initialStatusFilter || "");
  const [loading, setLoading] = useState(Boolean(role));
  const [error, setError] = useState(null);
  const [autoRefreshEnabled, setAutoRefreshEnabled] = useState(true);

  const [selectedRunId, setSelectedRunId] = useState(initialRunId);
  const [runDetail, setRunDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState(null);

  const loadRuns = useCallback(
    async (filter, { silent = false } = {}) => {
      if (!role) {
        setLoading(false);
        return;
      }
      if (!silent) {
        setLoading(true);
        setError(null);
      }
      try {
        const qs = new URLSearchParams({ limit: "100" });
        if (filter) qs.set("status", filter);
        const data = await apiRequest(`/runs?${qs.toString()}`);
        setRuns(data || []);
      } catch (err) {
        if (!silent) setError(err.message);
      } finally {
        if (!silent) setLoading(false);
      }
    },
    []
  );

  const loadRunDetail = useCallback(async (runId, { silent = false } = {}) => {
    if (!runId) {
      setRunDetail(null);
      return;
    }
    if (!silent) {
      setDetailLoading(true);
      setDetailError(null);
    }
    try {
      const data = await apiRequest(`/runs/${encodeURIComponent(runId)}`);
      setRunDetail(data);
    } catch (err) {
      if (!silent) {
        setDetailError(err.message);
        setRunDetail(null);
      }
    } finally {
      if (!silent) setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    loadRuns(statusFilter);
  }, [statusFilter, loadRuns]);

  useEffect(() => {
    if (selectedRunId) {
      loadRunDetail(selectedRunId);
    }
  }, [selectedRunId, loadRunDetail]);

  useEffect(() => {
    if (initialRunId) setSelectedRunId(initialRunId);
  }, [initialRunId]);

  useEffect(() => {
    if (initialStatusFilter !== undefined) {
      setStatusFilter(initialStatusFilter || "");
    }
  }, [initialStatusFilter]);

  const hasActiveRuns = runs.some(
    (run) => run.status === "pending" || run.status === "running"
  );
  const selectedIsActive =
    runDetail && (runDetail.status === "pending" || runDetail.status === "running");
  const isPolling = autoRefreshEnabled && (hasActiveRuns || selectedIsActive);

  useEffect(() => {
    if (!isPolling) return undefined;
    const timer = window.setInterval(() => {
      loadRuns(statusFilter, { silent: true });
      if (selectedRunId) {
        loadRunDetail(selectedRunId, { silent: true });
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [isPolling, statusFilter, selectedRunId, loadRuns, loadRunDetail]);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Runs</h1>
          <p className="page-subtitle">
            Monitor workflow executions and click any row to view its step-by-step timeline.
          </p>
        </div>
        <div className="toolbar">
          {isPolling && (
            <span className="live-pill">
              <span className="pulse-dot" aria-hidden="true" />
              Auto-refreshing
            </span>
          )}
          <label className="checkbox-field" style={{ marginTop: 0 }}>
            <input
              type="checkbox"
              checked={autoRefreshEnabled}
              onChange={(e) => setAutoRefreshEnabled(e.target.checked)}
            />
            Auto-refresh
          </label>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter runs by status"
          >
            {RUN_STATUSES.map((value) => (
              <option key={value || "all"} value={value}>
                {value ? value.replace(/_/g, " ") : "All statuses"}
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
        <div className="card-header">
          <h2>Runs ({runs.length})</h2>
        </div>
        {!role && (
          <div className="alert alert-info">
            Enter your <strong>admin</strong> or <strong>manager</strong> access key in the sidebar to view workflow runs.
          </div>
        )}
        {role && error && (
          <div className="alert alert-error">
            <strong>Unable to load runs:</strong> {error}
          </div>
        )}
        {loading && <p className="muted">Loading runs...</p>}
        {role && !loading && !error && runs.length === 0 && (
          <div className="empty-state">
            <p className="empty-state-title">No runs match this filter</p>
            <p>Trigger a workflow from the Workflows page or switch the status filter.</p>
          </div>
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
                      <span className="id-cell">
                        <code title={run.id}>{shortValue(run.id, 13)}</code>
                        <CopyButton value={run.id} compact />
                      </span>
                    </td>
                    <td>
                      <span className="id-cell">
                        <code title={run.workflow_id}>
                          {shortValue(run.workflow_id, 13)}
                        </code>
                        <CopyButton value={run.workflow_id} compact />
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

      {selectedRunId && (
        <section className="card">
          <div className="card-header">
            <h2>Run Details</h2>
            <div className="toolbar">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => loadRunDetail(selectedRunId)}
                disabled={detailLoading}
              >
                Refresh details
              </button>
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
          </div>

          {detailLoading && <p className="muted">Loading step timeline...</p>}
          {detailError && <div className="alert alert-error">{detailError}</div>}

          {runDetail && (
            <>
              <div className="meta-row">
                <span className="id-cell">
                  <strong>Run ID:</strong> <code>{runDetail.id}</code>
                  <CopyButton value={runDetail.id} compact />
                </span>
                <span>
                  <strong>Status:</strong> <StatusBadge status={runDetail.status} />
                </span>
                <span>
                  <strong>Trigger:</strong> {runDetail.trigger_type}
                </span>
                {formatDuration(runDetail.started_at, runDetail.completed_at) && (
                  <span>
                    <strong>Duration:</strong>{" "}
                    {formatDuration(runDetail.started_at, runDetail.completed_at)}
                  </span>
                )}
              </div>

              {runDetail.error_message && (
                <div className="alert alert-error">
                  <strong>Run error:</strong> {runDetail.error_message}
                </div>
              )}

              <h3>Execution Timeline ({(runDetail.step_runs || []).length} steps)</h3>
              {(!runDetail.step_runs || runDetail.step_runs.length === 0) ? (
                <div className="empty-state">
                  <p className="empty-state-title">No steps recorded yet</p>
                  <p>This run is queued and waiting for a Celery worker.</p>
                </div>
              ) : (
                <ol className="timeline">
                  {runDetail.step_runs.map((step) => {
                    const duration = formatDuration(step.started_at, step.completed_at);
                    return (
                      <li key={step.id} className="timeline-item">
                        <div className={`timeline-node ${step.status}`}>
                          {getTimelineGlyph(step.status, step.sequence)}
                        </div>
                        <div className="timeline-card">
                          <div className="timeline-head">
                            <div className="timeline-title">
                              <strong>
                                #{step.sequence} {step.step_key}
                              </strong>
                              <span className="badge badge-neutral">{step.step_type}</span>
                              <StatusBadge status={step.status} />
                            </div>
                            <span className="muted text-sm">
                              Attempt {step.attempt}
                              {duration ? ` · ${duration}` : ""}
                            </span>
                          </div>
                          <div className="timeline-meta">
                            <span>Started: {formatDate(step.started_at)}</span>
                            <span>Completed: {formatDate(step.completed_at)}</span>
                            <span className="id-cell">
                              Step ID: <code title={step.id}>{shortValue(step.id, 10)}</code>
                              <CopyButton value={step.id} compact />
                            </span>
                          </div>
                          {step.error_message && (
                            <div className="alert alert-error" style={{ marginTop: "0.6rem", marginBottom: 0 }}>
                              {step.error_message}
                            </div>
                          )}
                          {step.output_payload && (
                            <pre className="json-box">
                              {JSON.stringify(step.output_payload, null, 2)}
                            </pre>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ol>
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
