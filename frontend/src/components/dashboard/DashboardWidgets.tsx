import {
  Activity, Bot, BrainCircuit,
  Gauge,
  HardDrive, MemoryStick, Network, ServerCog, TerminalSquare, Workflow
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { Link } from "react-router-dom";
import { useDiagnostics } from "../../hooks/useDashboard";
import { formatMetricValue, formatTime, statusLabel } from "../../utils/format";
import { Panel, StatusDot } from "../ui/Panel";
import { Sparkline } from "../ui/Sparkline";
import { usePlatformEvents } from "../../hooks/usePlatformEvents";

const metricIcon: Record<string, LucideIcon> = {
  cpu: Activity, gpu: Gauge, memory: MemoryStick, storage: HardDrive, network: Network,
};


export function ResourcePanel() {
  const { data } = useDiagnostics();
  const metrics = data?.system?.metrics ?? [];
  return (
    <Panel title="System resources" icon={<ServerCog size={15} />}>
      {!data?.system ? <p className="panel-empty">Resource data unavailable.</p> : (
        <div className="resource-list">
          {metrics.map((metric) => {
            const Icon = metricIcon[metric.key] ?? ServerCog;
            const value = metric.value ?? 0;
            return (
              <div className={`resource-item${!metric.available ? " unavailable" : ""}`} key={metric.key}>
                <Icon size={15} />
                <div>
                  <span><b>{metric.label}</b><strong>{formatMetricValue(metric.value, metric.unit)}</strong></span>
                  <div className="meter"><i style={{ transform: `scaleX(${value / 100})` }} /></div>
                  <small>{metric.detail}</small>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}





export function AgentsPanel() {
  const { data } = useDiagnostics();
  const models = data?.models ?? [];
  return (
    <Panel title="Registered Models" icon={<Bot size={15} />} action={<span className="micro-copy">{models.length} available</span>}>
      <div className="agent-grid">
        {models.map((model) => (
          <button key={model.model} className="agent-row">
            <span className="agent-avatar"><Bot size={13} /></span>
            <span>
              <b>{model.model}</b>
              <small>{model.description}</small>
            </span>
            <span className="agent-state">
              <StatusDot status={model.healthy ? "online" : "offline"} />
              <small>{model.healthy ? "Ready" : "Offline"}</small>
            </span>
          </button>
        ))}
      </div>
    </Panel>
  );
}

export function MissionQueuePanel() {
  const { data } = useDiagnostics();
  const missions = data?.activeMissions ?? [];
  const counts = data?.statistics?.missions;
  return (
    <Panel title="Missions" icon={<Workflow size={15} />} action={<Link className="text-button" to="/missions">View all</Link>}>
      {(counts?.background ?? 0) > 0 && <p className="panel-empty">{counts?.background} background tasks</p>}
      {missions.length ? <ul className="mission-list">
        {missions.slice(0, 5).map(mission => (
          <li key={mission.id}>
            <span>{mission.goal}</span>
            <small className={`task-status ${mission.status}`}>{statusLabel(mission.status)}</small>
          </li>
        ))}
      </ul> : <p className="panel-empty">{data ? "No active missions." : "Mission data unavailable."}</p>}
    </Panel>
  );
}

export function AutonomousPanel() {
  const { data } = useDiagnostics();
  const m = data?.statistics?.missions ?? { active: 0, running: 0, queued: 0, scheduled: 0, background: 0, completed: 0, failed: 0 };
  const mem = data?.statistics?.memory ?? { reads: 0, writes: 0 };
  
  return (
    <Panel title="Missions" icon={<BrainCircuit size={15} />}>
      <div className="mini-list" style={{ marginTop: 8 }}>
        <div><span>Running Missions</span><b>{m.running}</b></div>
        <div><span>Queued Missions</span><b>{m.queued}</b></div>
        <div><span>Background Tasks</span><b>{m.background}</b></div>
        <div><span>Scheduled</span><b>{m.scheduled}</b></div>
        <div><span>Completed / Failed</span><b>{m.completed} / {m.failed}</b></div>
        <hr style={{ margin: '8px 0', border: 'none', borderTop: '1px solid var(--border)' }} />
        <div><span>Memory Reads</span><b>{mem.reads}</b></div>
        <div><span>Memory Writes</span><b>{mem.writes}</b></div>
      </div>
    </Panel>
  );
}



const ACTIVITY_LABEL: Partial<Record<string, string>> = {
  MissionStarted: 'Mission started',
  planning: 'Planning started',
  executing: 'Execution started',
  MissionCompleted: 'Mission completed',
  MissionFailed: 'Mission failed',
};

export function ActivityPanel() {
  const { events } = usePlatformEvents();
  const recent = events.filter(event => Object.hasOwn(ACTIVITY_LABEL, event.event_type)).slice(-8);
  return (
    <Panel title="Activity" icon={<Activity size={15} />} className="activity-panel">
      <div className="mini-list">
        {recent.length === 0 ? <div>No recent activity</div> : recent.map(event => (
          <div key={event.id}><span>{ACTIVITY_LABEL[event.event_type]}</span><time>{formatTime(event.timestamp)}</time></div>
        ))}
      </div>
    </Panel>
  );
}

// Subsystem → CSS class for color coding in the event stream
const SUBSYSTEM_CLASS: Record<string, string> = {
  hermes: "info",
  mission: "warning",
  memory: "muted",
  athena: "success",
  planner: "info",
  executor: "success",
  runtime: "warning",
};

// Human-readable labels for common event types
const EVENT_LABEL: Partial<Record<string, string>> = {
  ...ACTIVITY_LABEL,
  HermesReceivedRequest: "Request received",
  MissionCreated: "Mission created",
  MemoryRetrievalStarted: "Memory retrieval started",
  MemoryRetrievalCompleted: "Memory retrieved",
  AthenaStarted: "Routing started",
  AthenaDecision: "Model selected",
  AthenaCompleted: "Routing complete",
  PlannerStarted: "Planning started",
  PlanningStarted: "Planning started",
  PlannerCompleted: "Plan ready",
  PlanningCompleted: "Plan ready",
  ExecutionStarted: "Execution started",
  ExecutorStarted: "Executor started",
  ExecutionCompleted: "Execution complete",
  ExecutorCompleted: "Executor complete",
  ProviderStarted: "Provider started",
  ProviderCompleted: "Provider done",
};

export function TerminalPanel() {
  const { events } = usePlatformEvents();
  const recentEvents = events.slice(-12);
  return (
    <Panel
      title="Platform Event Stream"
      icon={<TerminalSquare size={15} />}
      action={
        <span className="micro-copy">{events.length} events</span>
      }
    >
      <div className="terminal-log" role="log">
        {recentEvents.map((log) => (
          <div key={log.id}>
            <time>{formatTime(log.timestamp)}</time>
            <b className={SUBSYSTEM_CLASS[log.subsystem] ?? "muted"}>
              {log.subsystem}
            </b>
            <span>›</span>
            <p>
              {EVENT_LABEL[log.event_type] ?? log.event_type}
              {log.duration_ms ? <span className="muted"> ({log.duration_ms} ms)</span> : null}
            </p>
          </div>
        ))}
        <div>
          <time>{new Date().toLocaleTimeString([], { hour12: false })}</time>
          <b className="success">jarvis</b>
          <span>›</span>
          <i className="terminal-cursor" />
        </div>
      </div>
    </Panel>
  );
}

export function LiveMetricsPanel() {
  const { data } = useDiagnostics();
  const metrics = data?.system?.metrics ?? [];
  return (
    <Panel
      title="Live metrics"
      icon={<Activity size={15} />}
      action={<span className="live-label"><i /> {data?.system ? "System" : "Waiting"}</span>}
    >
      <div className="live-metrics">
        {metrics.map((metric) => (
          <div key={metric.key}>
            <span>{metric.label}</span>
            <strong>{formatMetricValue(metric.value, metric.unit)}</strong>
            <Sparkline data={(metric as any).history} height={24} color={metric.key === "storage" ? "var(--green)" : "var(--cyan)"} />
          </div>
        ))}
      </div>
    </Panel>
  );
}

export function BottomPanels() {
  return null;
}