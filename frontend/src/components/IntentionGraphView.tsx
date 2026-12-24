import { useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  Eye,
  Globe,
  HelpCircle,
  Link2,
  Plus,
  RotateCcw,
  Sparkles,
  ZoomIn,
  ZoomOut,
} from "lucide-react";

import { EpistemicBadge } from "./EpistemicBadge";
import type { EpistemicStatus, GraphEdge, GraphNode } from "../types";

const CARD_W = 224;
const CARD_H = 122;

const STATUS_META: Record<
  EpistemicStatus,
  { color: string; label: string; Icon: typeof CheckCircle2 }
> = {
  confirmed: { color: "#34d399", label: "Confirmed", Icon: CheckCircle2 },
  observed: { color: "#38bdf8", label: "Observed", Icon: Eye },
  agent_reported: { color: "#a78bfa", label: "Agent Reported", Icon: Sparkles },
  hypothesis: { color: "#fbbf24", label: "Hypothesis", Icon: Sparkles },
  unknown: { color: "#f87171", label: "Unknown", Icon: HelpCircle },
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
    const c = Math.max(40, Math.abs(dy) * 0.45);
    const dir = dy >= 0 ? 1 : -1;
    return {
      d: `M ${x1} ${y1} C ${x1} ${y1 + c * dir}, ${x2} ${y2 - c * dir}, ${x2} ${y2}`,
      mx: (x1 + x2) / 2,
      my: (y1 + y2) / 2,
    };
  }
  const c = Math.max(45, Math.abs(dx) * 0.42);
  const dir = dx >= 0 ? 1 : -1;
  return {
    d: `M ${x1} ${y1} C ${x1 + c * dir} ${y1}, ${x2 - c * dir} ${y2}, ${x2} ${y2}`,
    mx: (x1 + x2) / 2,
    my: (y1 + y2) / 2,
  };
}

export function IntentionGraphView({
  nodes,
  edges,
  searchQ,
  epFilter,
  loading,
  onSearchQChange,
  onEpFilterChange,
  onRefresh,
  onSimulate,
  onConnectIdeas,
  onConfirmNode,
  onReadUrl,
}: {
  nodes: GraphNode[];
  edges: GraphEdge[];
  searchQ: string;
  epFilter: EpistemicStatus | "";
  loading: boolean;
  onSearchQChange: (val: string) => void;
  onEpFilterChange: (val: EpistemicStatus | "") => void;
  onRefresh: () => void;
  onSimulate: () => void;
  onConnectIdeas: () => void;
  onConfirmNode: (nodeId: string) => void;
  onReadUrl: (url: string) => Promise<void>;
}) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [urlInput, setUrlInput] = useState("");
  const [readingUrl, setReadingUrl] = useState(false);
  const [actionsOpen, setActionsOpen] = useState(false);
  const [urlModalOpen, setUrlModalOpen] = useState(false);
  const [zoom, setZoom] = useState(0.9);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 24, y: 24 });
  const [customPos, setCustomPos] = useState<Record<string, { x: number; y: number }>>({});

  const panDragRef = useRef<{ sx: number; sy: number; px: number; py: number } | null>(null);
  const nodeDragRef = useRef<{
    id: string;
    sx: number;
    sy: number;
    nx: number;
    ny: number;
  } | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      onRefresh();
    }, 260);
    return () => clearTimeout(timer);
  }, [searchQ]);

  useEffect(() => {
    if (!actionsOpen) return;
    const close = () => setActionsOpen(false);
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [actionsOpen]);

  const visibleNodes = nodes.slice(0, 24);
  const visibleIds = useMemo(() => new Set(visibleNodes.map((n) => n.id)), [visibleNodes]);

  const positions = useMemo(() => {
    const map = new Map<string, { x: number; y: number }>();
    const cols = visibleNodes.length <= 2 ? Math.max(1, visibleNodes.length) : 3;
    visibleNodes.forEach((n, idx) => {
      if (customPos[n.id]) {
        map.set(n.id, customPos[n.id]);
        return;
      }
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      map.set(n.id, { x: 40 + col * 290, y: 36 + row * 190 });
    });
    return map;
  }, [visibleNodes, customPos]);

  const visibleEdges = useMemo(
    () =>
      edges.filter((e) => visibleIds.has(e.source_node_id) && visibleIds.has(e.target_node_id)),
    [edges, visibleIds]
  );

  const selectedNode = visibleNodes.find((n) => n.id === selectedId) ?? visibleNodes[0] ?? null;

  const connectedEdges = useMemo(() => {
    if (!selectedNode) return [];
    return edges.filter(
      (e) => e.source_node_id === selectedNode.id || e.target_node_id === selectedNode.id
    );
  }, [edges, selectedNode]);

  async function handleReadUrlSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!urlInput.trim() || readingUrl) return;
    setReadingUrl(true);
    try {
      await onReadUrl(urlInput.trim());
      setUrlInput("");
      setUrlModalOpen(false);
    } finally {
      setReadingUrl(false);
    }
  }

  function resetView() {
    setCustomPos({});
    setZoom(0.9);
    setPan({ x: 24, y: 24 });
  }

  function onCanvasPointerDown(e: React.PointerEvent<HTMLDivElement>) {
    if ((e.target as HTMLElement).closest(".flow-node, .flow-edge-pill")) return;
    panDragRef.current = { sx: e.clientX, sy: e.clientY, px: pan.x, py: pan.y };
    e.currentTarget.setPointerCapture(e.pointerId);
  }

  function onCanvasPointerMove(e: React.PointerEvent<HTMLDivElement>) {
    if (nodeDragRef.current) {
      const d = nodeDragRef.current;
      setCustomPos((prev) => ({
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

  const stageW = Math.max(980, 120 + Math.min(3, Math.max(1, visibleNodes.length)) * 290);
  const stageH = Math.max(520, 120 + Math.ceil(visibleNodes.length / 3) * 190);

  return (
    <section aria-label="Intention Graph">
      <div className="section-header" style={{ marginBottom: "0.8rem" }}>
        <div>
          <h2 className="section-title" style={{ margin: 0 }}>
            Intention Graph
          </h2>
          <span className="muted" style={{ fontSize: "0.82rem" }}>
            {nodes.length} {nodes.length === 1 ? "node" : "nodes"} · {edges.length}{" "}
            {edges.length === 1 ? "relationship" : "relationships"}
          </span>
        </div>

        <div className="row">
          <button
            type="button"
            className="btn"
            aria-label="Zoom out"
            onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.1).toFixed(2))))}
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
          <button type="button" className="btn" onClick={resetView} title="Reset layout">
            <RotateCcw size={14} aria-hidden="true" /> Reset
          </button>
        </div>
      </div>

      <div className="graph-toolbar" style={{ marginBottom: "0.9rem" }}>
        <div className="graph-toolbar__left">
          <input
            aria-label="Search Intention Graph"
            className="input"
            style={{ width: "min(280px, 100%)" }}
            value={searchQ}
            onChange={(e) => onSearchQChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") onRefresh();
            }}
            placeholder="Search graph..."
          />
          <select
            aria-label="Filter by epistemic status"
            className="select"
            value={epFilter}
            onChange={(e) => onEpFilterChange(e.target.value as EpistemicStatus | "")}
          >
            <option value="">All statuses</option>
            <option value="confirmed">Confirmed</option>
            <option value="observed">Observed</option>
            <option value="agent_reported">Agent Reported</option>
            <option value="hypothesis">Hypothesis</option>
            <option value="unknown">Unknown</option>
          </select>
        </div>

        <div className="graph-toolbar__right" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            className="btn"
            aria-expanded={actionsOpen}
            disabled={loading}
            onClick={() => setActionsOpen((v) => !v)}
          >
            <Plus size={14} aria-hidden="true" />
            <span>Actions</span>
            <ChevronDown size={13} aria-hidden="true" />
          </button>
          {actionsOpen && (
            <div className="graph-actions-menu" role="menu">
              <button
                type="button"
                className="conv-menu-item"
                role="menuitem"
                onClick={() => {
                  setActionsOpen(false);
                  setUrlModalOpen(true);
                }}
              >
                <Globe size={14} aria-hidden="true" />
                <span>Deep-Read URL</span>
              </button>
              <button
                type="button"
                className="conv-menu-item"
                role="menuitem"
                onClick={() => {
                  setActionsOpen(false);
                  onConnectIdeas();
                }}
              >
                <Link2 size={14} aria-hidden="true" />
                <span>Connect Ideas</span>
              </button>
              <button
                type="button"
                className="conv-menu-item"
                role="menuitem"
                onClick={() => {
                  setActionsOpen(false);
                  onSimulate();
                }}
              >
                <Sparkles size={14} aria-hidden="true" />
                <span>Simulate Observation</span>
              </button>
            </div>
          )}
        </div>
      </div>

      {urlModalOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Deep-Read URL"
          onClick={() => setUrlModalOpen(false)}
          onKeyDown={(e) => {
            if (e.key === "Escape") setUrlModalOpen(false);
          }}
        >
          <div className="modal-dialog" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ margin: "0 0 0.4rem", fontSize: "1rem" }}>Deep-Read URL</h3>
            <p className="muted" style={{ margin: "0 0 0.85rem" }}>
              Extract and index an article or doc into the Intention Graph.
            </p>
            <form onSubmit={handleReadUrlSubmit}>
              <input
                aria-label="Deep-read URL"
                className="input"
                style={{ width: "100%", marginBottom: "0.9rem" }}
                autoFocus
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="https://..."
              />
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <button type="button" className="btn" onClick={() => setUrlModalOpen(false)}>
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn btn--primary"
                  disabled={readingUrl || !urlInput.trim()}
                >
                  {readingUrl ? "Reading..." : "Read URL"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {visibleNodes.length === 0 ? (
        <div className="section-block muted">
          No Intention Graph nodes for this scope yet. Onboard a goal in Conversation, deep-read a
          URL, scan a directory in Workspace, or simulate an observation.
        </div>
      ) : (
        <div className="flow-shell">
          <div
            className="flow-canvas"
            onPointerDown={onCanvasPointerDown}
            onPointerMove={onCanvasPointerMove}
            onPointerUp={onCanvasPointerUp}
            onPointerCancel={onCanvasPointerUp}
            onWheel={(e) => {
              e.preventDefault();
              const delta = e.deltaY < 0 ? 0.08 : -0.08;
              setZoom((z) => Math.max(0.5, Math.min(1.5, Number((z + delta).toFixed(2)))));
            }}
          >
            <div
              className="flow-stage"
              style={{
                width: stageW,
                height: stageH,
                transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
              }}
            >
              <svg className="flow-edges-svg" width={stageW} height={stageH}>
                {visibleEdges.map((e) => {
                  const p1 = positions.get(e.source_node_id);
                  const p2 = positions.get(e.target_node_id);
                  if (!p1 || !p2) return null;
                  const startX =
                    Math.abs(p2.y - p1.y) < 60
                      ? p2.x > p1.x
                        ? p1.x + CARD_W
                        : p1.x
                      : p1.x + CARD_W / 2;
                  const startY =
                    Math.abs(p2.y - p1.y) < 60
                      ? p1.y + CARD_H / 2
                      : p2.y >= p1.y
                        ? p1.y + CARD_H
                        : p1.y;
                  const endX =
                    Math.abs(p2.y - p1.y) < 60
                      ? p2.x > p1.x
                        ? p2.x
                        : p2.x + CARD_W
                      : p2.x + CARD_W / 2;
                  const endY =
                    Math.abs(p2.y - p1.y) < 60
                      ? p2.y + CARD_H / 2
                      : p2.y >= p1.y
                        ? p2.y
                        : p2.y + CARD_H;
                  const { d } = bezierPath(startX, startY, endX, endY);
                  const isHighlighted =
                    selectedNode &&
                    (e.source_node_id === selectedNode.id || e.target_node_id === selectedNode.id);
                  const strokeColor =
                    e.epistemic_status === "confirmed"
                      ? "#34d399"
                      : isHighlighted
                        ? "#60a5fa"
                        : "#334155";
                  return (
                    <path
                      key={e.id}
                      d={d}
                      fill="none"
                      stroke={strokeColor}
                      strokeWidth={isHighlighted ? 2.4 : 1.5}
                      strokeDasharray={e.epistemic_status !== "confirmed" ? "5 4" : undefined}
                      strokeOpacity={isHighlighted ? 0.95 : 0.65}
                    />
                  );
                })}
              </svg>

              {visibleEdges.map((e) => {
                const p1 = positions.get(e.source_node_id);
                const p2 = positions.get(e.target_node_id);
                if (!p1 || !p2) return null;
                const { mx, my } = bezierPath(
                  p1.x + CARD_W / 2,
                  p1.y + CARD_H / 2,
                  p2.x + CARD_W / 2,
                  p2.y + CARD_H / 2
                );
                const isHighlighted =
                  selectedNode &&
                  (e.source_node_id === selectedNode.id || e.target_node_id === selectedNode.id);
                return (
                  <button
                    key={e.id}
                    type="button"
                    className={`flow-edge-pill ${!isHighlighted ? "is-dimmed" : ""}`}
                    style={{ left: mx, top: my }}
                    onClick={() => setSelectedId(e.target_node_id)}
                  >
                    {e.edge_type}
                  </button>
                );
              })}

              {visibleNodes.map((n) => {
                const pos = positions.get(n.id);
                if (!pos) return null;
                const meta = STATUS_META[n.epistemic_status] ?? STATUS_META.hypothesis;
                const Icon = meta.Icon;
                const isSel = selectedNode?.id === n.id;

                return (
                  <div
                    key={n.id}
                    className={`flow-node ${isSel ? "is-selected" : ""}`}
                    style={{ left: pos.x, top: pos.y }}
                    onClick={() => setSelectedId(n.id)}
                  >
                    <div
                      className="flow-node-head"
                      onPointerDown={(ev) => {
                        ev.stopPropagation();
                        nodeDragRef.current = {
                          id: n.id,
                          sx: ev.clientX,
                          sy: ev.clientY,
                          nx: pos.x,
                          ny: pos.y,
                        };
                        ev.currentTarget.setPointerCapture(ev.pointerId);
                      }}
                    >
                      <span className="flow-node-kind" style={{ color: meta.color }}>
                        <Icon size={13} aria-hidden="true" />
                        <span>{meta.label}</span>
                      </span>
                      <span className="flow-status-pill">{n.node_type}</span>
                    </div>
                    <div className="flow-node-body">
                      <div className="flow-node-title">
                        {n.title.length > 36 ? `${n.title.slice(0, 34)}...` : n.title}
                      </div>
                      <div className="flow-node-desc">
                        {n.content || `Confidence ${Math.round(n.confidence * 100)}%`}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="flow-canvas-hint">
              Drag canvas to pan · Scroll to zoom · Drag card header to move · Click to inspect
            </div>
          </div>

          <aside className="flow-inspector" aria-label="Selected node inspector">
            {selectedNode ? (
              <>
                <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                  <EpistemicBadge status={selectedNode.epistemic_status} />
                  <span className="muted" style={{ fontSize: "0.78rem" }}>
                    {selectedNode.node_type}
                  </span>
                </div>
                <strong style={{ display: "block", marginBottom: 6, fontSize: "0.98rem" }}>
                  {selectedNode.title}
                </strong>
                {selectedNode.content && (
                  <p className="muted" style={{ margin: "0 0 0.8rem", fontSize: "0.84rem" }}>
                    {selectedNode.content}
                  </p>
                )}
                <div className="muted" style={{ fontSize: "0.78rem", marginBottom: "0.8rem" }}>
                  Confidence: {Math.round(selectedNode.confidence * 100)}% · Source:{" "}
                  {selectedNode.provenance.source_type}:{selectedNode.provenance.source_id}
                </div>

                {selectedNode.epistemic_status !== "confirmed" && (
                  <button
                    type="button"
                    className="btn btn--primary"
                    style={{ width: "100%", marginBottom: "0.8rem", justifyContent: "center" }}
                    onClick={() => onConfirmNode(selectedNode.id)}
                  >
                    <CheckSquare size={14} aria-hidden="true" /> Confirm Fact
                  </button>
                )}

                <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.65rem" }}>
                  <strong style={{ fontSize: "0.82rem" }}>
                    Connections ({connectedEdges.length})
                  </strong>
                  {connectedEdges.length === 0 ? (
                    <p className="muted" style={{ fontSize: "0.8rem", marginTop: 4 }}>
                      No linked nodes yet. Use Actions → Connect Ideas.
                    </p>
                  ) : (
                    <ul style={{ listStyle: "none", padding: 0, margin: "0.4rem 0 0" }}>
                      {connectedEdges.slice(0, 8).map((ce) => (
                        <li
                          key={ce.id}
                          style={{
                            fontSize: "0.78rem",
                            padding: "0.3rem 0",
                            borderBottom: "1px solid var(--border)",
                          }}
                        >
                          <strong>{ce.edge_type}</strong>
                          <div className="muted">{ce.rationale || ce.target_node_id}</div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </>
            ) : (
              <span className="muted">Select a node card to inspect details.</span>
            )}
          </aside>
        </div>
      )}
    </section>
  );
}
