import { useEffect, useState } from "react";
import { apiRequest, setAccessKey } from "./api.js";
import ApprovalPage from "./ApprovalPage.jsx";
import ApprovalsPage from "./pages/ApprovalsPage.jsx";
import AuditLogPage from "./pages/AuditLogPage.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import DeadLettersPage from "./pages/DeadLettersPage.jsx";
import RunsPage from "./pages/RunsPage.jsx";
import WorkflowsPage from "./pages/WorkflowsPage.jsx";

function NavIcon({ name }) {
  const common = {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: "1.9",
    strokeLinecap: "round",
    strokeLinejoin: "round",
    "aria-hidden": "true",
  };
  if (name === "dashboard") {
    return (
      <svg {...common}>
        <rect x="3" y="3" width="7" height="7" rx="1" />
        <rect x="14" y="3" width="7" height="7" rx="1" />
        <rect x="14" y="14" width="7" height="7" rx="1" />
        <rect x="3" y="14" width="7" height="7" rx="1" />
      </svg>
    );
  }
  if (name === "workflows") {
    return (
      <svg {...common}>
        <circle cx="6" cy="6" r="3" />
        <circle cx="18" cy="18" r="3" />
        <path d="M8.5 8.5L15.5 15.5" />
        <path d="M18 6h-5a2 2 0 0 0-2 2v8" />
      </svg>
    );
  }
  if (name === "runs") {
    return (
      <svg {...common}>
        <polygon points="6 4 20 12 6 20 6 4" />
      </svg>
    );
  }
  if (name === "approvals") {
    return (
      <svg {...common}>
        <path d="M9 12l2 2 4-4" />
        <path d="M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z" />
      </svg>
    );
  }
  if (name === "dead-letters") {
    return (
      <svg {...common}>
        <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
        <line x1="12" y1="9" x2="12" y2="13" />
        <line x1="12" y1="17" x2="12.01" y2="17" />
      </svg>
    );
  }
  return (
    <svg {...common}>
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
      <path d="M9 12l2 2 4-4" />
    </svg>
  );
}

const NAV_ITEMS = [
  { path: "/", label: "Dashboard", icon: "dashboard" },
  { path: "/workflows", label: "Workflows", icon: "workflows" },
  { path: "/runs", label: "Runs", icon: "runs" },
  { path: "/approvals", label: "Pending Approvals", icon: "approvals" },
  { path: "/dead-letters", label: "Dead Letters", icon: "dead-letters" },
  { path: "/audit-log", label: "Audit Log", icon: "audit-log" },
];

function getApprovalTokenFromPath(pathname) {
  const match = pathname.match(/^\/approvals\/([^/]+)\/?$/);
  return match ? decodeURIComponent(match[1]) : null;
}

function normalizePath(pathname) {
  if (!pathname || pathname === "/") return "/";
  return pathname.endsWith("/") && pathname.length > 1
    ? pathname.slice(0, -1)
    : pathname;
}

function App() {
  const [pathname, setPathname] = useState(window.location.pathname);
  const [selectedRunId, setSelectedRunId] = useState(null);
  const [runsStatusFilter, setRunsStatusFilter] = useState("");
  const [health, setHealth] = useState(null);

  // Access key lives strictly in React/module memory (never localStorage)
  const [keyInput, setKeyInput] = useState("");
  const [role, setRole] = useState(null);
  const [authChecking, setAuthChecking] = useState(false);
  const [authError, setAuthError] = useState(null);
  const [authVersion, setAuthVersion] = useState(0);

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

  async function handleUnlock(event) {
    event.preventDefault();
    const trimmed = keyInput.trim();
    if (!trimmed) {
      setAuthError("Enter your admin or manager key.");
      return;
    }
    setAuthChecking(true);
    setAuthError(null);
    setAccessKey(trimmed);
    try {
      const me = await apiRequest("/auth/me");
      setRole(me.role);
      setKeyInput("");
      setAuthVersion((v) => v + 1);
    } catch (err) {
      setAccessKey("");
      setRole(null);
      setAuthError(err.message);
    } finally {
      setAuthChecking(false);
    }
  }

  function handleClearKey() {
    setAccessKey("");
    setRole(null);
    setKeyInput("");
    setAuthError(null);
    setAuthVersion((v) => v + 1);
  }

  function navigate(targetPath, options = {}) {
    setSelectedRunId(options.runId || null);
    setRunsStatusFilter(options.statusFilter || "");
    if (window.location.pathname !== targetPath) {
      window.history.pushState({}, "", targetPath);
    }
    setPathname(targetPath);
  }

  function openRun(runId) {
    navigate("/runs", { runId });
  }

  // Standalone one-time approval decision page for emailed links
  if (approvalToken) {
    return <ApprovalPage token={approvalToken} />;
  }

  const activePath = normalizePath(pathname);

  function renderPage() {
    if (activePath === "/workflows") {
      return (
        <WorkflowsPage
          key={`wf-${authVersion}`}
          role={role}
          onOpenRun={openRun}
        />
      );
    }
    if (activePath === "/runs") {
      return (
        <RunsPage
          key={`runs-${authVersion}`}
          role={role}
          initialRunId={selectedRunId}
          initialStatusFilter={runsStatusFilter}
        />
      );
    }
    if (activePath === "/approvals") {
      return (
        <ApprovalsPage
          key={`app-${authVersion}`}
          role={role}
          onOpenRun={openRun}
        />
      );
    }
    if (activePath === "/dead-letters") {
      return (
        <DeadLettersPage
          key={`dl-${authVersion}`}
          role={role}
          onOpenRun={openRun}
        />
      );
    }
    if (activePath === "/audit-log") {
      return <AuditLogPage key={`audit-${authVersion}`} role={role} />;
    }
    return (
      <DashboardPage
        key={`dash-${authVersion}`}
        role={role}
        onNavigate={navigate}
        onOpenRun={openRun}
      />
    );
  }

  const healthStatus = health ? health.status : "checking";

  return (
    <div className="app-layout">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark" aria-hidden="true">
            AO
          </div>
          <div>
            <div className="brand-name">AutoOps Studio</div>
            <div className="brand-tagline">Process Automation</div>
          </div>
        </div>

        <nav className="sidebar-nav" aria-label="Primary navigation">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.path}
              type="button"
              className={`sidebar-link ${activePath === item.path ? "active" : ""}`}
              onClick={() => navigate(item.path)}
            >
              <NavIcon name={item.icon} />
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <form className="auth-box" onSubmit={handleUnlock}>
            <div className="auth-header">
              <span>Access key</span>
              <span className={`auth-role-pill ${role || ""}`}>
                {role ? role : "locked"}
              </span>
            </div>
            <input
              type="password"
              className="auth-input"
              value={keyInput}
              onChange={(e) => setKeyInput(e.target.value)}
              placeholder={role ? "Switch key..." : "Enter access key"}
              aria-label="Enter access key"
              autoComplete="off"
            />
            {authError && <div className="auth-error">{authError}</div>}
            <div className="auth-actions">
              <button
                type="submit"
                className="auth-btn auth-btn-primary"
                disabled={authChecking}
              >
                {authChecking ? "Checking..." : role ? "Switch" : "Unlock"}
              </button>
              {role && (
                <button
                  type="button"
                  className="auth-btn"
                  onClick={handleClearKey}
                >
                  Clear
                </button>
              )}
            </div>
          </form>

          <div
            className={`api-status ${
              healthStatus === "ok"
                ? "ok"
                : healthStatus === "degraded"
                ? "degraded"
                : ""
            }`}
            title={health ? JSON.stringify(health) : "Checking API health"}
          >
            <span className="api-dot" aria-hidden="true" />
            <span>API: {healthStatus}</span>
          </div>
          <div className="sidebar-meta">FastAPI · Celery · PostgreSQL</div>
        </div>
      </aside>

      <main className="content-area">{renderPage()}</main>
    </div>
  );
}

export default App;
