import { Fragment, useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import StatusBadge from "../components/StatusBadge.jsx";

const DEFAULT_DEFINITION = JSON.stringify(
  {
    rules: [
      {
        name: "high_value",
        condition: { field: "amount", op: "gte", value: 1000 },
      },
    ],
    steps: [
      { key: "validate", type: "task" },
      {
        key: "notify",
        type: "smtp",
        rule: "high_value",
        config: {
          to: "finance@example.com",
          subject: "Review order {{order_id}}",
          body: "Amount: {{amount}}",
        },
      },
    ],
  },
  null,
  2
);

function WorkflowsPage() {
  const [workflows, setWorkflows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [expandedId, setExpandedId] = useState(null);

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [version, setVersion] = useState(1);
  const [isActive, setIsActive] = useState(true);
  const [definitionText, setDefinitionText] = useState(DEFAULT_DEFINITION);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState(null);
  const [formSuccess, setFormSuccess] = useState(null);

  async function loadWorkflows() {
    setLoading(true);
    setError(null);
    try {
      const data = await apiRequest("/workflows?limit=200");
      setWorkflows(data || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadWorkflows();
  }, []);

  function handleFormatJson() {
    setFormError(null);
    try {
      const parsed = JSON.parse(definitionText);
      setDefinitionText(JSON.stringify(parsed, null, 2));
    } catch (err) {
      setFormError(`Invalid JSON: ${err.message}`);
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setFormError(null);
    setFormSuccess(null);

    if (!name.trim()) {
      setFormError("Workflow name is required.");
      return;
    }

    let parsedDefinition;
    try {
      parsedDefinition = JSON.parse(definitionText);
    } catch (err) {
      setFormError(`Invalid JSON in definition: ${err.message}`);
      return;
    }

    if (
      !parsedDefinition ||
      typeof parsedDefinition !== "object" ||
      Array.isArray(parsedDefinition)
    ) {
      setFormError("Definition must be a JSON object.");
      return;
    }

    setSubmitting(true);
    try {
      const created = await apiRequest("/workflows", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          description: description.trim() || null,
          version: Number(version) || 1,
          definition: parsedDefinition,
          is_active: isActive,
        }),
      });
      setFormSuccess(`Created workflow "${created.name}" (v${created.version}).`);
      setName("");
      setDescription("");
      setVersion(1);
      await loadWorkflows();
    } catch (err) {
      setFormError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Workflows</h1>
          <p className="page-subtitle">
            Create workflow definitions with JSON and inspect existing workflows.
          </p>
        </div>
        <button type="button" className="btn" onClick={loadWorkflows} disabled={loading}>
          Refresh
        </button>
      </div>

      <section className="card">
        <h2>Create Workflow</h2>
        {formError && <div className="alert alert-error">{formError}</div>}
        {formSuccess && <div className="alert alert-success">{formSuccess}</div>}

        <form onSubmit={handleSubmit}>
          <div className="form-grid">
            <label className="field">
              Name
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="invoice-approval"
                required
              />
            </label>
            <label className="field">
              Description (optional)
              <input
                type="text"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Approve high-value invoices"
              />
            </label>
            <label className="field">
              Version
              <input
                type="number"
                min={1}
                value={version}
                onChange={(e) => setVersion(e.target.value)}
              />
            </label>
          </div>

          <label className="field">
            <div className="toolbar" style={{ justifyContent: "space-between" }}>
              <span>Definition (JSON)</span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={handleFormatJson}
              >
                Format JSON
              </button>
            </div>
            <textarea
              className="json-editor"
              value={definitionText}
              onChange={(e) => setDefinitionText(e.target.value)}
              spellCheck={false}
            />
          </label>

          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
            />
            Active
          </label>

          <div className="toolbar" style={{ marginTop: "0.9rem" }}>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? "Creating..." : "Create Workflow"}
            </button>
          </div>
        </form>
      </section>

      <section className="card">
        <h2>Existing Workflows ({workflows.length})</h2>
        {error && <div className="alert alert-error">{error}</div>}
        {loading && <p>Loading workflows...</p>}
        {!loading && !error && workflows.length === 0 && (
          <p className="empty-state">No workflows created yet.</p>
        )}
        {!loading && workflows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Version</th>
                  <th>Status</th>
                  <th>ID</th>
                  <th>Created</th>
                  <th>Definition</th>
                </tr>
              </thead>
              <tbody>
                {workflows.map((wf) => (
                  <Fragment key={wf.id}>
                    <tr>
                      <td>
                        <strong>{wf.name}</strong>
                        {wf.description && (
                          <div style={{ color: "#64748b", fontSize: "12px" }}>
                            {wf.description}
                          </div>
                        )}
                      </td>
                      <td>v{wf.version}</td>
                      <td>
                        <StatusBadge status={wf.is_active ? "active" : "inactive"} />
                      </td>
                      <td>
                        <code title={wf.id}>{shortValue(wf.id, 13)}</code>
                      </td>
                      <td>{formatDate(wf.created_at)}</td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() =>
                            setExpandedId((cur) => (cur === wf.id ? null : wf.id))
                          }
                        >
                          {expandedId === wf.id ? "Hide JSON" : "View JSON"}
                        </button>
                      </td>
                    </tr>
                    {expandedId === wf.id && (
                      <tr>
                        <td colSpan={6}>
                          <div style={{ fontSize: "12px", color: "#64748b", marginBottom: "0.25rem" }}>
                            Webhook URL: <code>POST /webhooks/{wf.id}</code>
                          </div>
                          <pre className="json-box">
                            {JSON.stringify(wf.definition, null, 2)}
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

export default WorkflowsPage;
