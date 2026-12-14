---
name: product-ui-design
description: >-
  UI/UX design and implementation standards for GhostClaw's React/TypeScript Web
  UI. Use when designing or building screens, Intention Graph views, Approval Queue
  workflows, session recovery, or responsive/accessible components.
---

# GhostClaw Product UI Design

Guides the design of GhostClaw's React/TypeScript interface as a calm, high-trust cognitive workspace.

## When to Use

- Building or modifying React/TypeScript pages, components, layouts, or styles for GhostClaw.
- Designing visualizations for the Intention Graph, epistemic badges, Approval Queue, or context recovery.
- Reviewing UI for accessibility, responsiveness, or visual consistency.

## Engineering Guidelines

1. **Surface Epistemic Status Clearly:** Visually distinguish `confirmed`, `observed`, `agent_reported`, `hypothesis`, and `unknown` without clutter—users must always know *why* GhostClaw believes something and *who* reported it.
2. **Make Control & Approvals Effortless:** Every pending approval (memory promotion, file action, MCP decision proposal) must show plain-language impact, provenance, and clear Approve / Reject / Clarify actions.
3. **Calm Cognitive Workspace:** Avoid generic SaaS-card clutter, decorative gradients, or noisy animations. Prioritize readable typography, clear hierarchy, keyboard navigation, and scannable density.
4. **Accessibility & Responsiveness:**
   - Use semantic HTML, visible focus rings, ARIA labels for icon buttons, and WCAG AA contrast.
   - Support desktop and narrow/mobile viewports cleanly; respect `prefers-reduced-motion`.
5. **Pair with `frontend-design`:** Use the `frontend-design` skill for distinctive aesthetic direction and token discipline before writing UI code.

## Example: Epistemic Status Badge Semantics

```tsx
const EPISTEMIC_META: Record<EpistemicStatus, { label: string; hint: string }> = {
  confirmed: { label: "Confirmed", hint: "Verified by you" },
  observed: { label: "Observed", hint: "Detected from local activity" },
  agent_reported: { label: "Agent", hint: "Reported via MCP coding agent" },
  hypothesis: { label: "Hypothesis", hint: "AI interpretation — needs review" },
  unknown: { label: "Unknown", hint: "Open question to clarify" },
};
```

## Verification Criteria

- Keyboard-only navigation reaches all primary controls, modals, and approval actions with visible focus.
- UI renders cleanly at both desktop (`1280x800`) and mobile (`390x844`) viewports with zero horizontal overflow.
- Real API/backend integration works without console errors (verified via Playwright / `webapp-testing`).
