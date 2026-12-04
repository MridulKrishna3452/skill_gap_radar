import type { Annotation } from "@/lib/api/types";

function toUtf16Offset(text: string, codePointOffset: number): number {
  let codePoints = 0;
  let utf16 = 0;
  for (const character of text) {
    if (codePoints >= codePointOffset) break;
    codePoints += 1;
    utf16 += character.length;
  }
  return utf16;
}

type Segment = { start: number; end: number; colors: Set<Annotation["color"]>; reasons: string[] };

export function buildAnnotationSegments(text: string, annotations: Annotation[]): Segment[] {
  const valid = annotations.flatMap((annotation) => {
    if (annotation.start === null || annotation.end === null || !annotation.quote) return [];
    const start = toUtf16Offset(text, annotation.start);
    const end = toUtf16Offset(text, annotation.end);
    if (end <= start || text.slice(start, end) !== annotation.quote) return [];
    return [{ annotation, start, end }];
  });
  const boundaries = [...new Set(valid.flatMap((item) => [item.start, item.end]))].sort((a, b) => a - b);
  const segments: Segment[] = [];
  for (let index = 0; index < boundaries.length - 1; index += 1) {
    const start = boundaries[index];
    const end = boundaries[index + 1];
    const active = valid.filter((item) => item.start < end && item.end > start);
    if (!active.length) continue;
    segments.push({
      start,
      end,
      colors: new Set(active.map((item) => item.annotation.color)),
      reasons: [...new Set(active.map((item) => item.annotation.reason))],
    });
  }
  return segments;
}

export function AnnotatedText({ text, annotations }: { text: string; annotations: Annotation[] }) {
  const segments = buildAnnotationSegments(text, annotations);
  const colorClass = (colors: Set<Annotation["color"]>) => {
    if (colors.has("red")) return "bg-red-soft decoration-red-ink/50";
    if (colors.has("yellow")) return "bg-yellow-soft decoration-yellow-ink/50";
    return "bg-green-soft decoration-green-ink/50";
  };
  const output: React.ReactNode[] = [];
  let cursor = 0;
  for (const [index, segment] of segments.entries()) {
    if (segment.start > cursor) output.push(<span key={`plain-${cursor}`}>{text.slice(cursor, segment.start)}</span>);
    output.push(
      <mark key={`mark-${index}`} className={`rounded-sm px-0.5 text-ink decoration-2 underline decoration-dotted ${colorClass(segment.colors)}`} title={segment.reasons.join(" ")}>
        {text.slice(segment.start, segment.end)}
      </mark>,
    );
    cursor = segment.end;
  }
  if (cursor < text.length) output.push(<span key={`plain-${cursor}`}>{text.slice(cursor)}</span>);
  return <div className="whitespace-pre-wrap break-words font-serif text-[15px] leading-8 text-[#263842]">{output}</div>;
}
