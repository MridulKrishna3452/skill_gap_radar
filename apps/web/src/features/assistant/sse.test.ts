import { describe, expect, it } from "vitest";
import { readSse, type SseEvent } from "./sse";

function streamOf(chunks: Array<string | Uint8Array>): Response {
  const encoder = new TextEncoder();
  return new Response(
    new ReadableStream({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(typeof chunk === "string" ? encoder.encode(chunk) : chunk);
        controller.close();
      },
    }),
  );
}

async function collect(response: Response): Promise<SseEvent[]> {
  const out: SseEvent[] = [];
  for await (const event of readSse(response)) out.push(event);
  return out;
}

describe("readSse", () => {
  it("parses events, ignores keep-alive comments and keeps order", async () => {
    const events = await collect(
      streamOf(['event: message\ndata: {"a":1}\n\n', ": ping\n\n", 'event: delta\ndata: {"text":"Hi"}\n\n']),
    );
    expect(events).toEqual([
      { event: "message", data: { a: 1 } },
      { event: "delta", data: { text: "Hi" } },
    ]);
  });

  it("reassembles events split across chunks, including CRLF", async () => {
    const events = await collect(streamOf(["event: del", 'ta\r\ndata: {"te', 'xt":"ok"}\r\n\r\n']));
    expect(events).toEqual([{ event: "delta", data: { text: "ok" } }]);
  });

  it("does not corrupt a multi-byte character split between chunks", async () => {
    const bytes = new TextEncoder().encode('event: delta\ndata: {"text":"₹50"}\n\n');
    const cut = bytes.indexOf(0xe2) + 1; // inside the three-byte rupee sign
    const events = await collect(streamOf([bytes.slice(0, cut), bytes.slice(cut)]));
    expect(events).toEqual([{ event: "delta", data: { text: "₹50" } }]);
  });

  it("turns malformed data into an error event instead of throwing", async () => {
    const events = await collect(streamOf(["event: delta\ndata: {not json}\n\n"]));
    expect(events).toHaveLength(1);
    expect(events[0]?.event).toBe("error");
  });

  it("reads a final event that has no trailing blank line", async () => {
    const events = await collect(streamOf(['event: done\ndata: {"ok":true}']));
    expect(events).toEqual([{ event: "done", data: { ok: true } }]);
  });

  it("returns nothing for an empty body", async () => {
    expect(await collect(new Response(null))).toEqual([]);
  });
});
