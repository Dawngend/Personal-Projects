import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { GenerationTrace } from "../components/generation/generation-trace";

function trace(variant: "deck" | "note", includeSubjectMemory?: boolean) {
  return renderToStaticMarkup(
    <GenerationTrace
      job={null}
      modules={[]}
      selectedModuleIds={[]}
      variant={variant}
      includeSubjectMemory={includeSubjectMemory}
    />,
  );
}

describe("GenerationTrace memory step", () => {
  it.each(["deck", "note"] as const)("is hidden for %s when the choice is off", (variant) => {
    expect(trace(variant)).not.toContain("Connecting memory");
    expect(trace(variant, false)).not.toContain("Connecting memory");
  });

  it.each(["deck", "note"] as const)("is shown for %s when the choice is on", (variant) => {
    expect(trace(variant, true)).toContain("Connecting memory");
  });
});
