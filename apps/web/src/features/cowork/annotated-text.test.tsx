import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Annotation } from "@/lib/api/types";
import { AnnotatedText, buildAnnotationSegments } from "./annotated-text";

const annotation = (start: number, end: number, quote: string): Annotation => ({
  id: "mark-1", version_id: "version-1", requirement_id: "req-1", color: "green",
  start, end, quote, anchor_hash: "hash", reason: "Direct evidence", evidence_strength: "strong", page_refs: [],
});

describe("resume evidence rendering", () => {
  it("converts Python code-point ranges to UTF-16 positions around emoji", () => {
    const text = "Built 🧭 Python pipelines";
    const start = Array.from(text.slice(0, text.indexOf("Python"))).length;
    const end = start + Array.from("Python").length;
    render(<AnnotatedText text={text} annotations={[annotation(start, end, "Python")]} />);
    expect(screen.getByText("Python")).toHaveClass("bg-green-soft");
  });

  it("drops a stale quote rather than highlighting a guessed offset", () => {
    expect(buildAnnotationSegments("Written in Go", [annotation(0, 6, "Python")])).toEqual([]);
  });
});
