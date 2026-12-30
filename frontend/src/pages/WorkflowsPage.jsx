import { Fragment, useEffect, useState } from "react";
import { apiRequest, formatDate, shortValue } from "../api.js";
import CopyButton from "../components/CopyButton.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { buildDefaultRunPayload, WORKFLOW_RECIPES } from "../recipes.js";

function WorkflowsPage({ role = null, onOpenRun }) {
  const [workflows, setWorkflows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [expandedId, setExpandedId] = useState(null);

  const [selectedRecipeId, setSelectedRecipeId] = useState(WORKFLOW_RECIPES[0].id);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [version, setVersion] = useState(1);
  const [isActive, setIsActive] = useState(true);
  const [definitionText, setDefinitionText] = useState(
    JSON.stringify(WORKFLOW_RECIPES[0].definition, null, 2)
  );
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState(null);
  const [formSuccess, setFormSuccess] = useState(null);

  // Run Workflow modal state
  const [runModalWorkflow, setRunModalWorkflow] = useState(null);
  const [runPayloadText, setRunPayloadText] = useState(() => buildDefaultRunPayload("large"));
  const [runSubmitting, setRunSubmitting] = useState(false);
  const [runError, setRunError] = useState(null);
  const [runResult, setRunResult] = useState(null);

  async function loadWorkflows() {
    if (!role) {
      setLoading(false);
      return;
    }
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

  function handleRecipeChange(recipeId) {
    setSelectedRecipeId(recipeId);
    setFormError(null);
    setFormSuccess(null);
    const recipe = WORKFLOW_RECIPES.find((item) => item.id === recipeId);
    if (!recipe) return;
    setDefinitionText(JSON.stringify(recipe.definition, null, 2));
    if (!name.trim()) {
      setName(recipe.name);
    }
    if (!description.trim()) {
      setDescription(recipe.description);
    }
  }

  function handleApplyRecipeNow() {
    const recipe = WORKFLOW_RECIPES.find((item) => item.id === selectedRecipeId);
    if (!recipe) return;
    setDefinitionText(JSON.stringify(recipe.definition, null, 2));
    setName(recipe.name);
    setDescription(recipe.description);
    setFormError(null);
  }

  function handleFormatJson(text, setter, errorSetter) {
    errorSetter(null);
    try {
      const parsed = JSON.parse(text);
      setter(JSON.stringify(parsed, null, 2));
    } catch (err) {
      errorSetter(`Invalid JSON syntax: ${err.message}`);
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setFormError(null);
    setFormSuccess(null);

    if (!name.trim()) {
      setFormError("Please enter a workflow name.");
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
      setFormError("Workflow definition must be a JSON object with rules and/or steps.");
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

  function openRunModal(workflow) {
    setRunModalWorkflow(workflow);
    setRunPayloadText(buildDefaultRunPayload("large"));
    setRunError(null);
    setRunResult(null);
  }

  function closeRunModal() {
    setRunModalWorkflow(null);
    setRunError(null);
    setRunResult(null);
  }

  async function handleTriggerRun(event) {
    event.preventDefault();
    if (!runModalWorkflow) return;
    setRunError(null);
    setRunResult(null);

    let parsedPayload;
    try {
      parsedPayload = JSON.parse(runPayloadText);
    } catch (err) {
      setRunError(`Invalid JSON test payload: ${err.message}`);
      return;
    }

    if (
      !parsedPayload ||
      typeof parsedPayload !== "object" ||
      Array.isArray(parsedPayload)
    ) {
      setRunError("Test payload must be a JSON object (for example: {\"total\": 150000}).");
      return;
    }

    setRunSubmitting(true);
    try {
      const resp = await apiRequest(`/webhooks/${encodeURIComponent(runModalWorkflow.id)}`, {
        method: "POST",
        body: JSON.stringify(parsedPayload),
      });
      setRunResult(resp);
    } catch (err) {
      setRunError(err.message);
    } finally {
      setRunSubmitting(false);
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Workflows</h1>
          <p className="page-subtitle">
            Create workflow definitions from recipe templates or JSON, and trigger test runs directly.
          </p>
        </div>
        <button type="button" className="btn" onClick={loadWorkflows} disabled={loading}>
          Refresh
        </button>
      </div>

      <section className="card">
        <div className="card-header">
          <h2>Create Workflow</h2>
          <div className="toolbar">
            <select
              value={selectedRecipeId}
              onChange={(e) => handleRecipeChange(e.target.value)}
              aria-label="Recipe template"
            >
              {WORKFLOW_RECIPES.map((recipe) => (
                <option key={recipe.id} value={recipe.id}>
                  Recipe: {recipe.label}
                </option>
              ))}
            </select>
            <button type="button" className="btn btn-sm" onClick={handleApplyRecipeNow}>
              Load template
            </button>
          </div>
        </div>

        {role !== "admin" && (
          <div className="alert alert-info">
            Creating workflows requires the <strong>admin</strong> access key.{" "}
            {role === "manager"
              ? "You are currently signed in as manager (read-only for workflows)."
              : "Enter your admin access key in the sidebar first."}
          </div>
        )}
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
                placeholder="receipt-approval-and-save"
                required
              />
            </label>
            <label className="field">
              Description (optional)
              <input
                type="text"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Approve large receipts and save small ones"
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
                onClick={() => handleFormatJson(definitionText, setDefinitionText, setFormError)}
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
            Active (can receive webhook triggers)
          </label>

          <div className="toolbar" style={{ marginTop: "0.95rem" }}>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? "Creating..." : "Create Workflow"}
            </button>
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card-header">
          <h2>Existing Workflows ({workflows.length})</h2>
        </div>

        {role && error && (
          <div className="alert alert-error">
            <strong>Unable to load workflows:</strong> {error}
          </div>
        )}
        {loading && <p className="muted">Loading workflows...</p>}
        {role && !loading && !error && workflows.length === 0 && (
          <div className="empty-state">
            <p className="empty-state-title">No workflows yet</p>
            <p>Pick a recipe template above and click “Create Workflow” to get started.</p>
          </div>
        )}
        {!loading && workflows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Version</th>
                  <th>Status</th>
                  <th>Workflow ID</th>
                  <th>Created</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {workflows.map((wf) => (
                  <Fragment key={wf.id}>
                    <tr>
                      <td>
                        <strong>{wf.name}</strong>
                        {wf.description && (
                          <div className="muted text-sm">{wf.description}</div>
                        )}
                      </td>
                      <td>v{wf.version}</td>
                      <td>
                        <StatusBadge status={wf.is_active ? "active" : "inactive"} />
                      </td>
                      <td>
                        <span className="id-cell">
                          <code title={wf.id}>{shortValue(wf.id, 13)}</code>
                          <CopyButton value={wf.id} compact />
                        </span>
                      </td>
                      <td>{formatDate(wf.created_at)}</td>
                      <td>
                        <div className="row-actions">
                          <button
                            type="button"
                            className="btn btn-sm btn-primary"
                            disabled={!wf.is_active}
                            title={
                              wf.is_active
                                ? "Trigger this workflow with JSON test data"
                                : "Inactive workflows cannot be triggered"
                            }
                            onClick={() => openRunModal(wf)}
                          >
                            Run workflow
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() =>
                              setExpandedId((cur) => (cur === wf.id ? null : wf.id))
                            }
                          >
                            {expandedId === wf.id ? "Hide JSON" : "View JSON"}
                          </button>
                        </div>
                      </td>
                    </tr>
                    {expandedId === wf.id && (
                      <tr>
                        <td colSpan={6}>
                          <div className="meta-row" style={{ marginBottom: "0.35rem" }}>
                            <span className="id-cell">
                              <strong>Full ID:</strong> <code>{wf.id}</code>
                              <CopyButton value={wf.id} compact />
                            </span>
                            <span className="id-cell">
                              <strong>Webhook:</strong>{" "}
                              <code>POST /webhooks/{wf.id}</code>
                              <CopyButton
                                value={`http://localhost:8000/webhooks/${wf.id}`}
                                label="Copy URL"
                                compact
                              />
                            </span>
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

      {runModalWorkflow && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="run-modal-title"
          onClick={closeRunModal}
        >
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="card-header">
              <div>
                <h2 id="run-modal-title">Run Workflow: {runModalWorkflow.name}</h2>
                <p className="page-subtitle">
                  Sends JSON test data to <code>POST /webhooks/{shortValue(runModalWorkflow.id, 13)}</code>
                </p>
              </div>
              <button type="button" className="btn btn-sm" onClick={closeRunModal}>
                Close
              </button>
            </div>

            {runError && <div className="alert alert-error">{runError}</div>}
            {runResult && (
              <div className="alert alert-success">
                <div>
                  <strong>Run queued!</strong> Status: <StatusBadge status={runResult.status} />
                </div>
                <div className="id-cell" style={{ marginTop: "0.45rem" }}>
                  <span>
                    Run ID: <code>{runResult.run_id}</code>
                  </span>
                  <CopyButton value={runResult.run_id} compact />
                </div>
                <div className="toolbar" style={{ marginTop: "0.65rem" }}>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    onClick={() => {
                      const targetId = runResult.run_id;
                      closeRunModal();
                      onOpenRun(targetId);
                    }}
                  >
                    Inspect Run Details
                  </button>
                </div>
              </div>
            )}

            <form onSubmit={handleTriggerRun}>
              <label className="field">
                <div className="toolbar" style={{ justifyContent: "space-between" }}>
                  <span>Test Payload (JSON)</span>
                  <div className="toolbar">
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => setRunPayloadText(buildDefaultRunPayload("small"))}
                    >
                      Small sample
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => setRunPayloadText(buildDefaultRunPayload("large"))}
                    >
                      Large sample
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        handleFormatJson(runPayloadText, setRunPayloadText, setRunError)
                      }
                    >
                      Format JSON
                    </button>
                  </div>
                </div>
                <textarea
                  className="json-editor"
                  value={runPayloadText}
                  onChange={(e) => setRunPayloadText(e.target.value)}
                  spellCheck={false}
                />
              </label>

              <div className="toolbar" style={{ marginTop: "0.95rem", justifyContent: "flex-end" }}>
                <button type="button" className="btn" onClick={closeRunModal}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={runSubmitting}>
                  {runSubmitting ? "Triggering..." : "Send Test Event"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

export default WorkflowsPage;
