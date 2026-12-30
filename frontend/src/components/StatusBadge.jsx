function getBadgeClass(status) {
  const value = String(status || "").toLowerCase();
  if (["completed", "approved", "active", "ok", "resolved", "valid"].includes(value)) {
    return "badge badge-success";
  }
  if (["failed", "rejected", "expired", "error", "invalid"].includes(value)) {
    return "badge badge-danger";
  }
  if (["waiting_approval", "pending", "unresolved"].includes(value)) {
    return "badge badge-warn";
  }
  if (["running"].includes(value)) {
    return "badge badge-info";
  }
  if (["skipped", "cancelled", "inactive"].includes(value)) {
    return "badge badge-muted";
  }
  return "badge badge-neutral";
}

function formatLabel(status) {
  return String(status || "unknown").replace(/_/g, " ");
}

function StatusBadge({ status }) {
  return (
    <span className={getBadgeClass(status)}>
      <span className="badge-dot" aria-hidden="true" />
      {formatLabel(status)}
    </span>
  );
}

export default StatusBadge;
