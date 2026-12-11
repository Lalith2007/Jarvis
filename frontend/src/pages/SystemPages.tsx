import { BrainCircuit, CheckCircle2, ChevronRight, Cpu, Database, Gauge, HardDrive, Layers3, MemoryStick, Network, Search, ServerCog, ShieldCheck, Sparkles } from "lucide-react";
import { useMemo, useState } from "react";
import { Panel, StatusDot } from "../components/ui/Panel";
import { Sparkline } from "../components/ui/Sparkline";
import { useDiagnostics } from "../hooks/useDashboard";
import { formatMetricValue } from "../utils/format";

function PageHeading({ eyebrow, title, description }: { eyebrow: string; title: string; description: string }) {
  return <div className="page-heading"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{description}</p></div></div>;
}

export function RuntimePage() {
  const { data } = useDiagnostics();
  const metrics = data?.system?.metrics ?? [];
  const [tab, setTab] = useState("overview");
  const tabs = ["overview", "capabilities", "services"];
  const icons = [Cpu, Gauge, MemoryStick, HardDrive, Network];
  return (
    <div className="feature-page">
      <PageHeading eyebrow="Developer mode" title="Runtime" description="One operational view across hardware, providers, registries, and execution services." />
      <div className="tab-list">{tabs.map((item) => <button className={tab === item ? "active" : ""} onClick={() => setTab(item)} key={item}>{item}</button>)}</div>

      {tab === "overview" && <>
        <div className="metric-card-grid">
          {metrics.map((metric, index) => {
            const Icon = icons[index % icons.length];
            return (
              <article className="metric-card" key={metric.key}>
                <span><Icon size={18} />{metric.label}</span>
                <strong>{formatMetricValue(metric.value, metric.unit)}</strong>
                <small>{metric.detail}</small>
                <Sparkline data={(metric as any).history} height={40} />
              </article>
            );
          })}
        </div>
        <div className="runtime-grid">
          <Panel title="Core services" icon={<ServerCog size={15} />}>
            <div className="health-list">
              <div><span><StatusDot status={data?.system ? "online" : "offline"} /><b>FastAPI application</b></span><small>{data?.system ? "Reachable" : "Offline"}</small></div>
              <div><span><StatusDot status="online" /><b>Frontend runtime</b></span><small>Healthy</small></div>
              <div><span><StatusDot status="idle" /><b>Mission event bus</b></span><small>Backend-only</small></div>
              <div><span><StatusDot status="idle" /><b>Execution manager</b></span><small>Backend-only</small></div>
            </div>
          </Panel>
          <Panel title="Architecture contracts" icon={<Layers3 size={15} />}>
            <div className="contract-grid">
              {["Mission", "ExecutionContext", "PromptContext", "RouteDecision", "ToolCall", "SearchResult"].map((item) => (
                <span key={item}><CheckCircle2 size={14} />{item}</span>
              ))}
            </div>
          </Panel>
        </div>
      </>}

      {tab === "capabilities" && (
        <div className="empty-state"><b>Moved to dedicated page</b></div>
      )}

      {tab === "services" && (
        <div className="empty-state"><b>Moved to dedicated page</b></div>
      )}
    </div>
  );
}

const capabilityLabels: Record<string, string> = {
  unknown: 'Not verified', healthy: 'Healthy', degraded: 'Degraded', offline: 'Offline', failed: 'Failed',
  ready: 'Prerequisites ready', unavailable: 'Unavailable', disabled: 'Disabled',
  scoped_policy: 'Scoped policy', owner_approval_required: 'Owner approval required', restricted: 'Restricted',
  implemented: 'Implemented', legacy: 'Legacy', limited: 'Limited', external_adapter: 'External adapter', unreviewed: 'Not audited',
  never_run: 'Not run', idle: 'Idle', running: 'Running',
};

function capabilityLabel(value?: string) {
  // Older backends inferred availability from health. Don't present that as readiness.
  return capabilityLabels[value ?? 'unknown'] ?? capabilityLabels.unknown;
}

export function CapabilitiesPage() {
  const { data } = useDiagnostics();
  const caps = data?.capabilities ?? [];
  
  const [filter, setFilter] = useState("all");
  const filteredCaps = filter === "all" ? caps : caps.filter((c) => c.is_mcp === (filter === "mcp"));

  return (
    <div className="feature-page">
      <PageHeading eyebrow="System registry" title="Capabilities" description="Registered capabilities. Readiness, authorization, and observed health are reported separately." />
      
      <div className="tab-list" style={{ marginBottom: "16px" }}>
        <button aria-pressed={filter === "all"} className={filter === "all" ? "active" : ""} onClick={() => setFilter("all")}>All ({caps.length})</button>
        <button aria-pressed={filter === "core"} className={filter === "core" ? "active" : ""} onClick={() => setFilter("core")}>Built-in ({caps.filter((c) => !c.is_mcp).length})</button>
        <button aria-pressed={filter === "mcp"} className={filter === "mcp" ? "active" : ""} onClick={() => setFilter("mcp")}>MCP ({caps.filter((c) => c.is_mcp).length})</button>
      </div>

      <div className="capability-page-grid">
        {filteredCaps.map((capability) => {
          const { id, name, description, dependencies } = capability.manifest;
          const { availability, authorization, maturity, runtime_status, mode, metrics, provider } = capability;
          const health = authorization === undefined && capability.health === 'degraded' ? 'unknown' : capability.health;
          const statusColor = health === "healthy" ? "online" : health === "failed" || health === "offline" ? "offline" : "idle";
          
          return (
            <article key={id} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ display: 'flex', gap: '8px', alignItems: 'center' }}><Sparkles size={17} /> <h2>{name}</h2></span>
                <StatusDot status={statusColor} />
              </div>
              <p>{description}</p>
              
              <dl style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '4px 12px', fontSize: '11px', marginTop: 'auto', paddingTop: '12px', borderTop: '1px solid var(--border)' }}>
                <dt style={{ color: 'var(--muted)' }}>Provider</dt><dd>{provider}</dd>
                <dt>Health</dt><dd>{capabilityLabel(health)}</dd>
                <dt>Availability</dt><dd>{authorization === undefined ? capabilityLabel() : capabilityLabel(availability)}</dd>
                <dt>Authorization</dt><dd>{capabilityLabel(authorization)}</dd>
                <dt>Implementation</dt><dd>{capabilityLabel(maturity)}</dd>
                <dt>Execution</dt><dd>{capabilityLabel(runtime_status)}</dd>
                {mode === 'fixture' && <><dt>Mode</dt><dd>Test fixture</dd></>}
                {dependencies.length > 0 && <><dt>Dependencies</dt><dd>{dependencies.join(", ")}</dd></>}
                {metrics && <><dt>Recorded executions</dt><dd>{metrics.execution_count}</dd></>}
              </dl>
            </article>
          );
        })}
      </div>
    </div>
  );
}

export function MCPServersPage() {
  const { data } = useDiagnostics();
  const services = data?.mcpServers ?? [];
  return (
    <div className="feature-page">
      <PageHeading eyebrow="External tools" title="MCP Servers" description="Configured Model Context Protocol servers extending JARVIS capabilities." />
      <div className="service-page-grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(350px, 1fr))' }}>
        {services.map((service: any) => {
          const status = service.status || "offline";
          let statusColor = "offline";
          if (status === "connected") statusColor = "online";
          if (status === "connecting") statusColor = "idle";
          if (status === "error") statusColor = "error";
          
          return (
            <article key={service.id} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                  <Database size={18} /> <h2>{service.name}</h2>
                </span>
                <span className={`badge ${statusColor}`} style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                  <StatusDot status={statusColor} /> {status}
                </span>
              </div>
              
              <dl style={{ display: 'grid', gridTemplateColumns: '100px 1fr', gap: '4px 12px', fontSize: '11px', marginTop: '12px', paddingTop: '12px', borderTop: '1px solid var(--border)' }}>
                <dt style={{ color: 'var(--muted)' }}>Health</dt><dd>{service.health}</dd>
                <dt style={{ color: 'var(--muted)' }}>Transport</dt><dd>{service.transport}</dd>
                <dt style={{ color: 'var(--muted)' }}>Endpoint</dt><dd style={{ wordBreak: 'break-all' }}>{service.command}</dd>
                
                <dt style={{ color: 'var(--muted)' }}>Last Heartbeat</dt><dd>{service.last_heartbeat ? new Date(service.last_heartbeat).toLocaleString() : "Never"}</dd>
                <dt style={{ color: 'var(--muted)' }}>Reconnects</dt><dd>{service.reconnect_attempts}</dd>
                <dt style={{ color: 'var(--muted)' }}>Tools</dt><dd>{service.registered_tools?.length || 0}</dd>
                
                {service.last_error && (
                  <>
                    <dt style={{ color: 'var(--red)' }}>Last Error</dt>
                    <dd style={{ color: 'var(--red)', wordBreak: 'break-word' }}>{service.last_error}</dd>
                  </>
                )}
              </dl>
              
              {service.registered_tools && service.registered_tools.length > 0 && (
                <div style={{ marginTop: '8px', display: 'flex', gap: '4px', flexWrap: 'wrap' }}>
                  {service.registered_tools.map((t: string) => (
                    <span key={t} style={{ padding: '2px 6px', background: 'var(--surface)', borderRadius: '4px', fontSize: '9px', color: 'var(--muted)' }}>{t}</span>
                  ))}
                </div>
              )}
            </article>
          );
        })}
      </div>
    </div>
  );
}

const memoryNotes = [
  { path: "jarvis/architecture/hermes.md", title: "Hermes Orchestrator", excerpt: "Coordinates context, tools, memory, and final model responses." },
  { path: "jarvis/architecture/athena.md", title: "Athena Model Router", excerpt: "Selects models using intent, capability scores, latency, and health." },
  { path: "jarvis/product/reactor.md", title: "Reactor State Language", excerpt: "A living visualization of the operating system's current cognitive state." },
  { path: "jarvis/conversations/alpha.md", title: "JARVIS", excerpt: "Product shell, live capability surfaces, and vertical sprint strategy." },
];

export function MemoryPage() {
  const [query, setQuery] = useState(""); const [selected, setSelected] = useState(memoryNotes[0]);
  const results = useMemo(() => memoryNotes.filter((note) => `${note.title} ${note.excerpt}`.toLowerCase().includes(query.toLowerCase())), [query]);
  const choose = (note: typeof memoryNotes[number]) => { setSelected(note); };
  return (
    <div className="feature-page">
      <PageHeading eyebrow="Recall systems" title="Memory" description="Conversation context and durable knowledge exposed through the backend MemoryService." />
      <div className="memory-search"><Search size={18} /><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search the JARVIS vault…" /><kbd>⌘ /</kbd></div>
      <div className="memory-layout">
        <Panel title="Vault index" icon={<Database size={15} />} action={<span className="micro-copy">Development index · {results.length} notes</span>}>
          {results.map((note) => (
            <button key={note.path} className={`note-result${selected.path === note.path ? " active" : ""}`} onClick={() => choose(note)}>
              <BrainCircuit size={17} />
              <span><b>{note.title}</b><p>{note.excerpt}</p><small>{note.path}</small></span>
              <ChevronRight size={15} />
            </button>
          ))}
        </Panel>
        <Panel title={selected.title} eyebrow={selected.path} icon={<ShieldCheck size={15} />}>
          <article className="note-preview">
            <h2>{selected.title}</h2><p>{selected.excerpt}</p><hr />
            <p>This preview is served through a frontend provider matching the backend <code>VaultNote</code> and <code>SearchResult</code> contracts. Once vault routes are exposed, this surface can switch to live notes without structural changes.</p>
            <div className="note-tags"><span>Knowledge</span><span>Indexed</span><span>Local-first</span></div>
          </article>
        </Panel>
      </div>
    </div>
  );
}

export function KnowledgePage() {
  const nodes = ["JARVIS", "Hermes", "Athena", "Memory", "Tools", "Planner", "Executor", "Models", "Vault"];
  return (
    <div className="feature-page">
      <PageHeading eyebrow="Semantic map" title="Knowledge" description="Explore how JARVIS concepts, memories, and execution systems relate." />
      <Panel title="Knowledge graph" icon={<BrainCircuit size={15} />} action={<span className="live-label"><i /> Vault index</span>}>
        <div className="knowledge-graph">
          {nodes.map((node, index) => (
            <button key={node} className={node === "JARVIS" ? "root" : ""} style={{ "--angle": `${index * 45}deg`, "--radius": node === "JARVIS" ? "0px" : `${150 + (index % 2) * 70}px` } as React.CSSProperties}>
              <span>{node}</span>
            </button>
          ))}
          <svg viewBox="0 0 600 440" aria-hidden="true">
            {nodes.slice(1).map((_, index) => {
              const angle = (index * 45) * Math.PI / 180;
              const radius = 150 + ((index + 1) % 2) * 70;
              return <line key={index} x1="300" y1="220" x2={300 + Math.cos(angle) * radius} y2={220 + Math.sin(angle) * radius} />;
            })}
          </svg>
        </div>
      </Panel>
    </div>
  );
}

export function ModelsPage() {
  const { data } = useDiagnostics();
  const models = data?.models ?? [];
  return (
    <div className="feature-page">
      <PageHeading eyebrow="Athena router" title="Models" description="The backend model registry, capability profiles, and routing health in one place." />
      <div className="model-grid">
        {models.map((model) => (
          <button key={model.model} className="model-card">
            <div className="model-card-head">
              <span className="model-orb"><BrainCircuit size={20} /></span>
              <StatusDot status={model.healthy ? "online" : "offline"} />
            </div>
            <span className="eyebrow">{model.model.split("/")[0]}</span>
            <h2>{model.model.split("/")[1] ?? model.model}</h2>
            <p>{model.description}</p>
            <div className="model-strengths">
              {(model.strengths ?? []).slice(0, 3).map((s) => <span key={s}>{s}</span>)}
            </div>
            <dl>
              <div><dt>Context</dt><dd>{model.maxContext?.toLocaleString() ?? "—"}</dd></div>
              <div><dt>Enabled</dt><dd>{model.enabled ? "Yes" : "No"}</dd></div>
              <div><dt>Health</dt><dd>{model.healthy ? "Healthy" : "Offline"}</dd></div>
            </dl>
          </button>
        ))}
      </div>
    </div>
  );
}
