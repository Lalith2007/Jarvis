import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { ChatPanel } from "../components/dashboard/ChatPanel";
import {
  ActivityPanel, MissionQueuePanel, ResourcePanel,
} from "../components/dashboard/DashboardWidgets";
import { ReactorCore } from "../components/reactor/ReactorCore";
import { ErrorBoundary } from "../components/ui/ErrorBoundary";

function W({ name, children }: { name: string; children: React.ReactNode }) {
  return <ErrorBoundary name={name}>{children}</ErrorBoundary>;
}

export function DashboardPage() {
  const navigate = useNavigate();
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.shiftKey && event.key.toLowerCase() === "d") {
        event.preventDefault();
        navigate("/settings/diagnostics");
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [navigate]);

  return (
    <div className="dashboard-page">
      <div className="dashboard-primary">
        <section className="reactor-panel" aria-label="Reactor">
          <W name="Reactor"><ReactorCore /></W>
        </section>
        <W name="Conversation"><ChatPanel /></W>
      </div>
      <div className="dashboard-secondary">
        <W name="Mission queue"><MissionQueuePanel /></W>
        <W name="Activity"><ActivityPanel /></W>
        <W name="System resources"><ResourcePanel /></W>
      </div>
    </div>
  );
}
