import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "./auth-provider";
import { ProtectedRoute } from "./protected-route";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }) }));

afterEach(() => { vi.restoreAllMocks(); });

describe("protected route", () => {
  it("redirects to login when the refresh cookie has no valid session", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { message: "Authentication required" } }), { status: 401 })));
    render(<AuthProvider><ProtectedRoute><p>Private resume data</p></ProtectedRoute></AuthProvider>);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
    expect(screen.queryByText("Private resume data")).not.toBeInTheDocument();
  });
});
