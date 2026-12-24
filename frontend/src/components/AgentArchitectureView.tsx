import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Bot,
  Brain,
  Cpu,
  Database,
  FolderSearch,
  RefreshCw,
  RotateCcw,
  Shield,
  SlidersHorizontal,
  Sparkles,
  Volume2,
  ZoomIn,
  ZoomOut,
} from "lucide-react";

import { api } from "../api";

interface ArchAgent {
  id: string;
  label: string;
  kind: string;
  role: string;
  tools: string[];
  status: string;
}

interface ArchLink {
  source: string;
  target: string;
  label: string;
}

interface ArchData {
  agents: ArchAgent[];
  links: ArchLink[];
  recent_events: Array<{
    mode?: string;
    agents?: string[];
    epistemic_status?: string;
    summary?: string;
    timestamp?: string;
  }>;
  last_ghosty_route: {
    raw_input?: string;
    selected?: {
      route?: string;
      intent?: string;
      context_level?: string;
      confidence?: number;
    };
    latency_ms?: number;
    llm_required?: boolean;
  } | null;
  llm_provider: string;
}

const CARD_W = 224;
const CARD_H = 128;

const KIND_META: Record<string, { color: string; label: string; Icon: typeof Bot }> = {
  core: { color: "#60a5fa", label: "Core", Icon: Cpu },
  memory: { color: "#a78bfa", label: "Knowledge Base", Icon: Database },
  specialist: { color: "#34d399", label: "Specialist", Icon: Sparkles },
  automation: { color: "#fbbf24", label: "Automation", Icon: Shield },
  analytics: { color: "#f472b6", label: "Analytics (PPI)", Icon: Activity },
  observation: { color: "#22d3ee", label: "Observation", Icon: FolderSearch },
  integration: { color: "#94a3b8", label: "Integration", Icon: Volume2 },
};

const STAGE_W = 1360;
const STAGE_H = 740;

// Balanced, low-crossing layered layout filling the full stage evenly
const DEFAULT_POS: Record<string, { x: number; y: number }> = {
  // Tier 1: Core & Knowledge Base
  orchestrator: { x: 430, y: 24 },
  memory_agent: { x: 960, y: 24 },
  // Tier 2: Router, Ghosty, Specialists
  intent_router: { x: 40, y: 210 },
  ghosty_planner: { x: 320, y: 210 },
  reasoning_partner: { x: 600, y: 210 },
  proactive_intelligence: { x: 880, y: 210 },
  idea_connector: { x: 1120, y: 210 },
  // Tier 3: Automation & Specialist leaves
  execution_agent: { x: 40, y: 408 },
  metrolist_mcp: { x: 320, y: 408 },
  kairo_voice: { x: 600, y: 408 },
  intent_discovery: { x: 880, y: 408 },
  work_session: { x: 1120, y: 408 },
  // Tier 4: Analytics & Observation
  ppi_engine: { x: 740, y: 586 },
  directory_intelligence: { x: 1020, y: 586 },
};

function bezierPath(
  x1: number,
  y1: number,
  x2: number,
  y2: number
): { d: string; mx: number; my: number } {
  const dy = y2 - y1;
  const dx = x2 - x1;
  if (Math.abs(dy) >= Math.abs(dx) * 0.55) {
    const c = Math.max(40, Math.abs(dy) * 0.48);
    const dir = dy >= 0 ? 1 : -1;
    return {
      d: `M ${x1} ${y1} C ${x1} ${y1 + c * dir}, ${x2} ${y2 - c * dir}, ${x2} ${y2}`,
      mx: (x1 + x2) / 2,
      my: (y1 + y2) / 2,
    };
  }
  const c = Math.max(50, Math.abs(dx) * 0.45);
  const dir = dx >= 0 ? 1 : -1;
  return {
    d: `M ${x1} ${y1} C ${x1 + c * dir} ${y1}, ${x2 - c * dir} ${y2}, ${x2} ${y2}`,
    mx: (x1 + x2) / 2,
    my: (y1 + y2) / 2,
  };
}

export function AgentArchitectureView() {
  const [data, setData] = useState<ArchData | null>(null);
  const [positions, setPositions] = useState<Record<string, { x: number; y: number }>>(DEFAULT_POS);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedEdgeKey, setSelectedEdgeKey] = useState<string | null>(null);
  const [kindFilter, setKindFilter] = useState<string>("");
  const [zoom, setZoom] = useState<number>(0.85);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 16, y: 12 });
  const [error, setError] = useState<string | null>(null);
  const canvasRef = useRef<HTMLDivElement | null>(null);

  const panDragRef = useRef<{ sx: number; sy: number; px: number; py: number } | null>(null);
  const nodeDragRef = useRef<{
    id: string;
    sx: number;
    sy: number;
    nx: number;
    ny: number;
  } | null>(null);

  async function load() {
    setError(null);
    try {
      const res = (await api.architectureGraph()) as unknown as ArchData;
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load architecture graph");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  const visibleAgents = useMemo(() => {
    if (!data) return [];
    return kindFilter ? data.agents.filter((a) => a.kind === kindFilter) : data.agents;
  }, [data, kindFilter]);

  const visibleIds = useMemo(() => new Set(visibleAgents.map((a) => a.id)), [visibleAgents]);

  const visibleLinks = useMemo(() => {
    if (!data) return [];
    return data.links.filter((l) => visibleIds.has(l.source) && visibleIds.has(l.target));
  }, [data, visibleIds]);

  const connectedToSelected = useMemo(() => {
    if (!selectedId) return null;
    const ids = new Set<string>([selectedId]);
    for (const l of visibleLinks) {
      if (l.source === selectedId) ids.add(l.target);
      if (l.target === selectedId) ids.add(l.source);
    }
    return ids;
  }, [visibleLinks, selectedId]);

  const selected = selectedId
    ? data?.agents.find((a) => a.id === selectedId) ?? null
    : data?.agents.find((a) => a.id === "orchestrator") ?? data?.agents[0] ?? null;
  const selectedLink = useMemo(
    () =>
      selectedEdgeKey
        ? visibleLinks.find((l) => `${l.source}->${l.target}` === selectedEdgeKey) ?? null
        : null,
    [visibleLinks, selectedEdgeKey]
  );

  function fitToCanvas() {
    const el = canvasRef.current;
    if (!el) return;
    const cw = el.clientWidth;
    const ch = el.clientHeight;
    const nextZoom = Math.max(
      0.5,
      Math.min(1.15, Math.min((cw - 32) / STAGE_W, (ch - 32) / STAGE_H))
    );
    const z = Number(nextZoom.toFixed(2));
    setZoom(z);
    setPan({
      x: Math.round((cw - STAGE_W * z) / 2),
      y: Math.max(12, Math.round((ch - STAGE_H * z) / 2)),
    });
  }

  useEffect(() => {
    if (!data) return;
    const id = requestAnimationFrame(fitToCanvas);
    return () => cancelAnimationFrame(id);
  }, [data]);

  function resetView() {
    setPositions(DEFAULT_POS);
    setSelectedId(null);
    setSelectedEdgeKey(null);
    requestAnimationFrame(fitToCanvas);
  }

  function onCanvasPointerDown(e: React.PointerEvent<HTMLDivElement>) {
    if ((e.target as HTMLElement).closest(".flow-node, .flow-edge-pill")) return;
    if (selectedId) setSelectedId(null);
    panDragRef.current = { sx: e.clientX, sy: e.clientY, px: pan.x, py: pan.y };
    e.currentTarget.setPointerCapture(e.pointerId);
  }

  function onCanvasPointerMove(e: React.PointerEvent<HTMLDivElement>) {
    if (nodeDragRef.current) {
      const d = nodeDragRef.current;
      setPositions((prev) => ({
        ...prev,
        [d.id]: {
          x: Math.round(d.nx + (e.clientX - d.sx) / zoom),
          y: Math.round(d.ny + (e.clientY - d.sy) / zoom),
        },
      }));
      return;
    }
    if (panDragRef.current) {
      const d = panDragRef.current;
      setPan({ x: d.px + (e.clientX - d.sx), y: d.py + (e.clientY - d.sy) });
    }
  }

  function onCanvasPointerUp() {
    panDragRef.current = null;
    nodeDragRef.current = null;
  }

  function onWheel(e: React.WheelEvent<HTMLDivElement>) {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.08 : -0.08;
    setZoom((z) => Math.max(0.45, Math.min(1.5, Number((z + delta).toFixed(2)))));
  }

  return (
    <section aria-label="Agent Architecture and Execution">
      <div className="section-header" style={{ marginBottom: "0.85rem" }}>
        <div>
          <h2 className="section-title" style={{ margin: 0 }}>
            Agent Architecture &amp; Execution
          </h2>
          <span className="muted" style={{ fontSize: "0.82rem" }}>
            {data ? `${data.agents.length} components · ${data.links.length} flows` : "Loading..."}
          </span>
        </div>
        <div className="row">
          <select
            aria-label="Filter agents by kind"
            className="select"
            value={kindFilter}
            onChange={(e) => setKindFilter(e.target.value)}
          >
            <option value="">All components</option>
            <option value="core">Core</option>
            <option value="memory">Knowledge Base</option>
            <option value="specialist">Specialists</option>
            <option value="automation">Automation</option>
            <option value="analytics">Analytics (PPI)</option>
            <option value="observation">Observation</option>
            <option value="integration">Integrations</option>
          </select>
          <button
            type="button"
            className="btn"
            aria-label="Zoom out"
            onClick={() => setZoom((z) => Math.max(0.45, Number((z - 0.1).toFixed(2))))}
          >
            <ZoomOut size={14} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="btn"
            aria-label="Zoom in"
            onClick={() => setZoom((z) => Math.min(1.5, Number((z + 0.1).toFixed(2))))}
          >
            <ZoomIn size={14} aria-hidden="true" />
          </button>
          <button type="button" className="btn" onClick={resetView} title="Reset layout and zoom">
            <RotateCcw size={14} aria-hidden="true" /> Reset
          </button>
          <button type="button" className="btn" onClick={() => void load()}>
            <RefreshCw size={14} aria-hidden="true" /> Refresh
          </button>
        </div>
      </div>

      {error && <div className="error-bar">{error}</div>}

      {data && (
        <div className="flow-shell">
          <div
            ref={canvasRef}
            className="flow-canvas"
            onPointerDown={onCanvasPointerDown}
            onPointerMove={onCanvasPointerMove}
            onPointerUp={onCanvasPointerUp}
            onPointerCancel={onCanvasPointerUp}
            onWheel={onWheel}
          >
            <div
              className="flow-stage"
              style={{
                width: STAGE_W,
                height: STAGE_H,
                transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
              }}
            >
              <svg className="flow-edges-svg" width={STAGE_W} height={STAGE_H}>
                {visibleLinks.map((lk) => {
                  const p1 = positions[lk.source] ?? { x: 400, y: 120 };
                  const p2 = positions[lk.target] ?? { x: 400, y: 320 };
                  const x1 = p1.x + CARD_W / 2;
                  const y1 = p1.y + (p2.y >= p1.y ? CARD_H : 0);
                  const x2 = p2.x + CARD_W / 2;
                  const y2 = p2.y + (p2.y >= p1.y ? 0 : CARD_H);
                  const startX = Math.abs(p2.y - p1.y) < 60 ? (p2.x > p1.x ? p1.x + CARD_W : p1.x) : x1;
                  const startY = Math.abs(p2.y - p1.y) < 60 ? p1.y + CARD_H / 2 : y1;
                  const endX = Math.abs(p2.y - p1.y) < 60 ? (p2.x > p1.x ? p2.x : p2.x + CARD_W) : x2;
                  const endY = Math.abs(p2.y - p1.y) < 60 ? p2.y + CARD_H / 2 : y2;

                  const { d } = bezierPath(startX, startY, endX, endY);
                  const key = `${lk.source}->${lk.target}`;
                  const isHighlighted =
                    !selectedId ||
                    key === selectedEdgeKey ||
                    lk.source === selectedId ||
                    lk.target === selectedId;
                  return (
                    <path
                      key={key}
                      d={d}
                      fill="none"
                      stroke={isHighlighted ? "#60a5fa" : "#334155"}
                      strokeWidth={isHighlighted ? 2.4 : 1.6}
                      strokeOpacity={isHighlighted ? 0.95 : 0.65}
                    />
                  );
                })}
              </svg>

              {/* Floating pill labels positioned directly on connectors */}
              {visibleLinks.map((lk) => {
                const p1 = positions[lk.source] ?? { x: 400, y: 120 };
                const p2 = positions[lk.target] ?? { x: 400, y: 320 };
                const x1 = p1.x + CARD_W / 2;
                const y1 = p1.y + (p2.y >= p1.y ? CARD_H : 0);
                const x2 = p2.x + CARD_W / 2;
                const y2 = p2.y + (p2.y >= p1.y ? 0 : CARD_H);
                const startX = Math.abs(p2.y - p1.y) < 60 ? (p2.x > p1.x ? p1.x + CARD_W : p1.x) : x1;
                const startY = Math.abs(p2.y - p1.y) < 60 ? p1.y + CARD_H / 2 : y1;
                const endX = Math.abs(p2.y - p1.y) < 60 ? (p2.x > p1.x ? p2.x : p2.x + CARD_W) : x2;
                const endY = Math.abs(p2.y - p1.y) < 60 ? p2.y + CARD_H / 2 : y2;

                const { mx, my } = bezierPath(startX, startY, endX, endY);
                const key = `${lk.source}->${lk.target}`;
                const isHighlighted =
                  !selectedId ||
                  key === selectedEdgeKey ||
                  lk.source === selectedId ||
                  lk.target === selectedId;
                return (
                  <button
                    key={key}
                    type="button"
                    className={`flow-edge-pill ${
                      key === selectedEdgeKey
                        ? "is-active"
                        : !isHighlighted
                          ? "is-dimmed"
                          : ""
                    }`}
                    style={{ left: mx, top: my }}
                    onClick={() => setSelectedEdgeKey(key)}
                  >
                    {lk.label}
                  </button>
                );
              })}

              {/* Interactive structured cards */}
              {visibleAgents.map((ag) => {
                const pos = positions[ag.id] ?? { x: 100, y: 100 };
                const meta = KIND_META[ag.kind] ?? {
                  color: "#60a5fa",
                  label: ag.kind,
                  Icon: Brain,
                };
                const Icon = meta.Icon;
                const isSel = selectedId === ag.id;
                const isDimmed =
                  connectedToSelected !== null && !isSel && !connectedToSelected.has(ag.id);
                const isLive = ag.status === "active" || ag.status === "running";

                return (
                  <div
                    key={ag.id}
                    className={`flow-node ${isSel ? "is-selected" : ""} ${
                      isDimmed ? "is-dimmed" : ""
                    }`}
                    style={{ left: pos.x, top: pos.y }}
                    onClick={() => {
                      setSelectedId(ag.id);
                      setSelectedEdgeKey(null);
                    }}
                  >
                    <div
                      className="flow-node-head"
                      onPointerDown={(e) => {
                        e.stopPropagation();
                        nodeDragRef.current = {
                          id: ag.id,
                          sx: e.clientX,
                          sy: e.clientY,
                          nx: pos.x,
                          ny: pos.y,
                        };
                        e.currentTarget.setPointerCapture(e.pointerId);
                      }}
                    >
                      <span className="flow-node-kind" style={{ color: meta.color }}>
                        <Icon size={13} aria-hidden="true" />
                        <span>{meta.label}</span>
                      </span>
                      <span className={`flow-status-pill ${isLive ? "is-live" : ""}`}>
                        {ag.status}
                      </span>
                    </div>
                    <div className="flow-node-body">
                      <div className="flow-node-title">{ag.label}</div>
                      <div className="flow-node-desc">{ag.role}</div>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="flow-canvas-hint">
              Drag canvas to pan · Scroll to zoom · Drag card header to move · Click to inspect
            </div>
          </div>

          <aside className="flow-inspector">
            {selectedLink ? (
              <>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                  <strong style={{ fontSize: "0.95rem" }}>Flow Connection</strong>
                  <SlidersHorizontal size={14} className="muted" aria-hidden="true" />
                </div>
                <div className="muted" style={{ fontSize: "0.85rem", marginBottom: 8 }}>
                  <strong>{selectedLink.source}</strong> → <strong>{selectedLink.target}</strong>
                </div>
                <div style={{ fontSize: "0.84rem" }}>
                  Label: <strong>{selectedLink.label}</strong>
                </div>
                <button
                  type="button"
                  className="btn"
                  style={{ marginTop: 12 }}
                  onClick={() => setSelectedEdgeKey(null)}
                >
                  Back to Agent
                </button>
              </>
            ) : selected ? (
              <>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                  <strong style={{ fontSize: "0.98rem" }}>{selected.label}</strong>
                  <span
                    className={`flow-status-pill ${
                      selected.status === "active" || selected.status === "running"
                        ? "is-live"
                        : ""
                    }`}
                  >
                    {selected.status}
                  </span>
                </div>
                <p className="muted" style={{ margin: "0 0 0.85rem", fontSize: "0.85rem" }}>
                  {selected.role}
                </p>
                <div style={{ fontSize: "0.82rem", marginBottom: "0.85rem" }}>
                  <strong style={{ display: "block", marginBottom: 4 }}>Tools &amp; Interfaces</strong>
                  <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                    {selected.tools.map((t) => (
                      <span
                        key={t}
                        style={{
                          fontSize: "0.75rem",
                          padding: "2px 8px",
                          borderRadius: 6,
                          border: "1px solid var(--border-strong)",
                          background: "var(--surface-subtle)",
                        }}
                      >
                        {t}
                      </span>
                    ))}
                  </div>
                </div>
              </>
            ) : null}

            {data.last_ghosty_route?.selected && (
              <div
                style={{
                  borderTop: "1px solid var(--border)",
                  paddingTop: "0.75rem",
                  marginBottom: "0.75rem",
                  fontSize: "0.82rem",
                }}
              >
                <strong style={{ display: "block", marginBottom: 4 }}>Last Ghosty Route</strong>
                <div className="muted">
                  {data.last_ghosty_route.selected.route?.toUpperCase()} ·{" "}
                  {data.last_ghosty_route.selected.intent} ·{" "}
                  {data.last_ghosty_route.selected.context_level} ·{" "}
                  {data.last_ghosty_route.latency_ms}ms
                </div>
              </div>
            )}

            <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.75rem" }}>
              <strong style={{ fontSize: "0.84rem" }}>Recent Real Events</strong>
              {data.recent_events.length === 0 ? (
                <p className="muted" style={{ fontSize: "0.82rem", marginTop: 6 }}>
                  Idle — send a message in Chat or Ghosty to see live execution events.
                </p>
              ) : (
                <ul style={{ listStyle: "none", padding: 0, margin: "0.45rem 0 0" }}>
                  {data.recent_events.slice(0, 6).map((ev, idx) => (
                    <li
                      key={`${ev.timestamp}-${idx}`}
                      style={{
                        fontSize: "0.79rem",
                        padding: "0.4rem 0",
                        borderBottom: "1px solid var(--border)",
                      }}
                    >
                      <strong>{ev.mode}</strong> → {(ev.agents ?? []).join(", ")}
                      <div
                        className="muted"
                        style={{
                          marginTop: 2,
                          display: "-webkit-box",
                          WebkitLineClamp: 2,
                          WebkitBoxOrient: "vertical",
                          overflow: "hidden",
                        }}
                      >
                        {ev.summary}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </aside>
        </div>
      )}
    </section>
  );
}
