import { useEffect, useState } from "react";
import { apiRequest } from "./api.js";
import ApprovalPage from "./ApprovalPage.jsx";
import ApprovalsPage from "./pages/ApprovalsPage.jsx";
import AuditLogPage from "./pages/AuditLogPage.jsx";
import DeadLettersPage from "./pages/DeadLettersPage.jsx";
import RunsPage from "./pages/RunsPage.jsx";
import WorkflowsPage from "./pages/WorkflowsPage.jsx";

const NAV_ITEMS = [
  { path: "/workflows", label: "Workflows" },
  { path: "/runs", label: "Runs" },
  { path: "/approvals", label: "Pending Approvals" },
  { path: "/dead-letters", label: "Dead Letters" },
  { path: "/audit-log", label: "Audit Log" },
];

function getApprovalTokenFromPath(pathname) {
  const match = pathname.match(/^\/approvals\/([^/]+)\/?$/);
  return match ? decodeURIComponent(match[1]) : null;
}

function normalizePath(pathname) {
  if (!pathname || pathname === "/") return "/workflows";
  return pathname.endsWith("/") && pathname.length > 1
    ? pathname.slice(0, -1)
    : pathname;
}

function App() {
  const [pathname, setPathname] = useState(window.location.pathname);
  const [selectedRunId, setSelectedRunId] = useState(null);
  const [health, setHealth] = useState(null);

  const approvalToken = getApprovalTokenFromPath(pathname);

  useEffect(() => {
    const onPopState = () => setPathname(window.location.pathname);
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    if (approvalToken) return;
    apiRequest("/health")
      .then((data) => setHealth(data))
      .catch(() => setHealth({ status: "degraded" }));
  }, [approvalToken]);

  function navigate(targetPath, runId = null) {
    setSelectedRunId(runId);
    if (window.location.pathname !== targetPath) {
      window.history.pushState({}, "", targetPath);
    }
    setPathname(targetPath);
  }

  // Standalone one-time approval decision page for emailed links
  if (approvalToken) {
    return <ApprovalPage token={approvalToken} />;
  }

  const activePath = normalizePath(pathname);

  function renderPage() {
    if (activePath === "/runs") {
      return <RunsPage initialRunId={selectedRunId} />;
    }
    if (activePath === "/approvals") {
      return <ApprovalsPage onOpenRun={(runId) => navigate("/runs", runId)} />;
    }
    if (activePath === "/dead-letters") {
      return <DeadLettersPage onOpenRun={(runId) => navigate("/runs", runId)} />;
    }
    if (activePath === "/audit-log") {
      return <AuditLogPage />;
    }
    return <WorkflowsPage />;
  }

  const healthStatus = health ? health.status : "checking";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <div className="brand">BPA Platform</div>
          <nav className="nav" aria-label="Admin navigation">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.path}
                type="button"
                className={`nav-link ${activePath === item.path ? "active" : ""}`}
                onClick={() => navigate(item.path)}
              >
                {item.label}
              </button>
            ))}
          </nav>
        </div>
        <div
          className={`health-pill ${
            healthStatus === "ok"
              ? "ok"
              : healthStatus === "degraded"
              ? "degraded"
              : ""
          }`}
          title={health ? JSON.stringify(health) : "Checking API health"}
        >
          API: {healthStatus}
        </div>
      </header>

      <main className="main-content">{renderPage()}</main>
    </div>
  );
}

export default App;
