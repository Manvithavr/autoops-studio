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
  return "badge badge-neutral";
}

function StatusBadge({ status }) {
  return <span className={getBadgeClass(status)}>{status}</span>;
}

export default StatusBadge;
