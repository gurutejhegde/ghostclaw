import { useEffect, useState, type ReactNode } from "react";

function renderInline(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const regex = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      parts.push(<strong key={key++}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("*") && token.endsWith("*")) {
      parts.push(<em key={key++}>{token.slice(1, -1)}</em>);
    } else if (token.startsWith("`") && token.endsWith("`")) {
      parts.push(
        <code key={key++} className="inline-code">
          {token.slice(1, -1)}
        </code>
      );
    }
    lastIndex = regex.lastIndex;
  }

  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }
  return parts;
}

export function MarkdownText({ text, animate = false }: { text: string; animate?: boolean }) {
  const [visibleLen, setVisibleLen] = useState<number>(() => (animate ? 0 : text.length));

  useEffect(() => {
    if (!animate) {
      setVisibleLen(text.length);
      return;
    }
    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced || text.length <= 20) {
      setVisibleLen(text.length);
      return;
    }
    setVisibleLen(0);
    // Keep reveal fast and smooth (~24-40 ticks max regardless of reply length)
    const step = Math.max(4, Math.ceil(text.length / 36));
    const id = window.setInterval(() => {
      setVisibleLen((cur) => {
        if (cur + step >= text.length) {
          window.clearInterval(id);
          return text.length;
        }
        return cur + step;
      });
    }, 18);
    return () => window.clearInterval(id);
  }, [text, animate]);

  const shownText = animate && visibleLen < text.length ? text.slice(0, visibleLen) : text;
  const lines = shownText.split("\n");
  const blocks: ReactNode[] = [];
  let ulItems: string[] = [];
  let olItems: string[] = [];
  let codeLines: string[] | null = null;
  let codeLang = "";
  let key = 0;

  const flushLists = () => {
    if (ulItems.length > 0) {
      blocks.push(
        <ul key={key++} className="md-list">
          {ulItems.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ul>
      );
      ulItems = [];
    }
    if (olItems.length > 0) {
      blocks.push(
        <ol key={key++} className="md-list md-list--ordered">
          {olItems.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ol>
      );
      olItems = [];
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();

    // Fenced code blocks
    const fenceMatch = line.match(/^\s*```(\w*)\s*$/);
    if (fenceMatch) {
      flushLists();
      if (codeLines === null) {
        codeLines = [];
        codeLang = fenceMatch[1] || "";
      } else {
        blocks.push(
          <pre key={key++} className="md-code-block">
            {codeLang && <div className="md-code-lang">{codeLang}</div>}
            <code>{codeLines.join("\n")}</code>
          </pre>
        );
        codeLines = null;
        codeLang = "";
      }
      continue;
    }
    if (codeLines !== null) {
      codeLines.push(rawLine);
      continue;
    }

    const bulletMatch = line.match(/^\s*[-*•]\s+(.+)$/);
    if (bulletMatch) {
      if (olItems.length > 0) flushLists();
      ulItems.push(bulletMatch[1]);
      continue;
    }

    const orderedMatch = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (orderedMatch) {
      if (ulItems.length > 0) flushLists();
      olItems.push(orderedMatch[1]);
      continue;
    }

    flushLists();
    if (!line.trim()) {
      continue;
    }

    const headingMatch = line.match(/^(#{1,3})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const cls = level === 1 ? "md-heading md-h1" : level === 2 ? "md-heading md-h2" : "md-heading md-h3";
      blocks.push(
        <div key={key++} className={cls}>
          {renderInline(headingMatch[2])}
        </div>
      );
      continue;
    }

    const quoteMatch = line.match(/^\s*>\s*(.+)$/);
    if (quoteMatch) {
      blocks.push(
        <blockquote key={key++} className="md-quote">
          {renderInline(quoteMatch[1])}
        </blockquote>
      );
      continue;
    }

    blocks.push(
      <p key={key++} className="md-p">
        {renderInline(line)}
      </p>
    );
  }
  flushLists();

  if (codeLines !== null) {
    blocks.push(
      <pre key={key++} className="md-code-block">
        <code>{codeLines.join("\n")}</code>
      </pre>
    );
  }

  return <div className="prose">{blocks}</div>;
}
