import katex from "katex";
import { splitMathText } from "@/components/notes/math-text";

/** Renders only KaTeX-generated markup; model text itself is never injected as HTML. */
export function MathPrompt({ children }: { children: string }) {
  return (
    <div className="math-prompt">
      {splitMathText(children).map((part, index) => {
        if (part.kind === "text") return <span key={index}>{part.source}</span>;
        if (part.kind === "code") return <code key={index}>{part.source}</code>;
        return (
          <span
            key={index}
            className={part.display ? "math-display" : "math-inline"}
            dangerouslySetInnerHTML={{
              __html: katex.renderToString(part.source, {
                displayMode: part.display,
                throwOnError: false,
                strict: "ignore",
              }),
            }}
          />
        );
      })}
    </div>
  );
}
