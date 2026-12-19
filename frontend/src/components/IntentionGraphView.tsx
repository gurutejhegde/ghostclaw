import { useEffect, useMemo, useState } from "react";
import { CheckSquare, ChevronDown, Globe, Link2, Plus, Sparkles } from "lucide-react";

import { EpistemicBadge } from "./EpistemicBadge";
import type { EpistemicStatus, GraphEdge, GraphNode } from "../types";

const STATUS_COLOR: Record<EpistemicStatus, string> = {
  confirmed: "#15803d",
  observed: "#0369a1",
  agent_reported: "#6d28d9",
  hypothesis: "#b45309",
  unknown: "#b91c1c",
};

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

  const positions = useMemo(() => {
    const map = new Map<string, { x: number; y: number }>();
    const cx = 340;
    const cy = 200;
    visibleNodes.forEach((n, idx) => {
      if (visibleNodes.length === 1) {
        map.set(n.id, { x: cx, y: cy });
        return;
      }
      const ring = idx < 8 ? 110 : 175;
      const countInRing = idx < 8 ? Math.min(8, visibleNodes.length) : visibleNodes.length - 8;
      const posInRing = idx < 8 ? idx : idx - 8;
      const angle = (posInRing / Math.max(1, countInRing)) * Math.PI * 2 - Math.PI / 2;
      map.set(n.id, {
        x: Math.round(cx + Math.cos(angle) * ring * 1.45),
        y: Math.round(cy + Math.sin(angle) * ring * 0.92),
      });
    });
    return map;
  }, [visibleNodes]);

  const selectedNode =
    visibleNodes.find((n) => n.id === selectedId) ?? visibleNodes[0] ?? null;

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

  return (
    <section aria-label="Intention Graph">
      <div className="section-header" style={{ marginBottom: "0.9rem" }}>
        <h2 className="section-title">Intention Graph</h2>
        <span className="muted">
          {nodes.length} {nodes.length === 1 ? "node" : "nodes"} · {edges.length}{" "}
          {edges.length === 1 ? "relationship" : "relationships"}
        </span>
      </div>

      <div className="graph-toolbar">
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
          URL, or simulate an observation.
        </div>
      ) : (
        <div className="graph-layout" style={{ marginTop: "1rem" }}>
          <div className="graph-canvas-wrap">
            <svg
              viewBox="0 0 680 400"
              style={{ width: "100%", height: "auto", display: "block" }}
              role="img"
              aria-label="Visual Intention Graph"
            >
              {edges.map((e) => {
                const src = positions.get(e.source_node_id);
                const dst = positions.get(e.target_node_id);
                if (!src || !dst) return null;
                const isDashed = e.epistemic_status !== "confirmed";
                return (
                  <g key={e.id}>
                    <line
                      x1={src.x}
                      y1={src.y}
                      x2={dst.x}
                      y2={dst.y}
                      stroke={STATUS_COLOR[e.epistemic_status] ?? "#94a3b8"}
                      strokeWidth={isDashed ? 1.4 : 2}
                      strokeDasharray={isDashed ? "4 3" : undefined}
                      opacity={0.75}
                    />
                  </g>
                );
              })}

              {visibleNodes.map((n) => {
                const pos = positions.get(n.id);
                if (!pos) return null;
                const isSelected = selectedNode?.id === n.id;
                const color = STATUS_COLOR[n.epistemic_status] ?? "#475569";
                return (
                  <g
                    key={n.id}
                    transform={`translate(${pos.x}, ${pos.y})`}
                    style={{ cursor: "pointer" }}
                    onClick={() => setSelectedId(n.id)}
                  >
                    <circle
                      r={isSelected ? 15 : 11}
                      fill="#ffffff"
                      stroke={color}
                      strokeWidth={isSelected ? 3 : 2}
                    />
                    <circle r={5} fill={color} />
                    <text
                      y={27}
                      textAnchor="middle"
                      fontSize="12.5"
                      fontWeight={isSelected ? "600" : "500"}
                      fill="var(--ink)"
                      stroke="var(--graph-halo)"
                      strokeWidth={4}
                      strokeLinejoin="round"
                      paintOrder="stroke"
                    >
                      {n.title.length > 28 ? `${n.title.slice(0, 26)}...` : n.title}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>

          {selectedNode && (
            <aside className="graph-inspector" aria-label="Selected node details">
              <div className="row" style={{ justifyContent: "space-between", marginBottom: "0.5rem" }}>
                <span className="muted" style={{ textTransform: "capitalize" }}>
                  {selectedNode.node_type.replace("_", " ")}
                </span>
                <EpistemicBadge status={selectedNode.epistemic_status} />
              </div>

              <h3 style={{ margin: "0 0 0.5rem", fontSize: "1.02rem" }}>{selectedNode.title}</h3>
              {selectedNode.content && (
                <p className="prose" style={{ fontSize: "0.9rem", margin: "0 0 0.75rem" }}>
                  {selectedNode.content}
                </p>
              )}

              <div style={{ marginBottom: "0.75rem" }}>
                <div className="status-line muted">
                  <span>Confidence</span>
                  <span>{Math.round(selectedNode.confidence * 100)}%</span>
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill"
                    style={{ width: `${Math.round(selectedNode.confidence * 100)}%` }}
                  />
                </div>
              </div>

              <div className="muted" style={{ fontSize: "0.8rem", marginBottom: "0.75rem" }}>
                Source: {selectedNode.provenance.source_type}:{selectedNode.provenance.source_id}
              </div>

              {selectedNode.epistemic_status !== "confirmed" && (
                <button
                  type="button"
                  className="btn"
                  style={{ width: "100%", justifyContent: "center", marginBottom: "0.75rem" }}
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
                  <p className="muted" style={{ margin: "0.35rem 0 0" }}>
                    No edges yet. Try Connect Ideas.
                  </p>
                ) : (
                  <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem", fontSize: "0.82rem" }}>
                    {connectedEdges.map((edge) => {
                      const otherId =
                        edge.source_node_id === selectedNode.id
                          ? edge.target_node_id
                          : edge.source_node_id;
                      const other = nodes.find((x) => x.id === otherId);
                      return (
                        <li key={edge.id} style={{ marginBottom: "0.35rem" }}>
                          <strong>{edge.edge_type}</strong>{" "}
                          <button
                            type="button"
                            onClick={() => setSelectedId(otherId)}
                            style={{
                              border: "none",
                              background: "none",
                              padding: 0,
                              color: "var(--accent)",
                              cursor: "pointer",
                              textDecoration: "underline",
                            }}
                          >
                            {other?.title ?? otherId}
                          </button>
                          {edge.rationale && <div className="muted">{edge.rationale}</div>}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </aside>
          )}
        </div>
      )}
    </section>
  );
}
