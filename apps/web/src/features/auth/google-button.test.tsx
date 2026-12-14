import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { describeGoogleError } from "@/lib/firebase/google";
import { GoogleButton } from "./google-button";

const replace = vi.fn();
const signInWithGoogle = vi.fn();
const startGoogleSignIn = vi.fn();
const completeGoogleRedirect = vi.fn();
let configured = true;

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }) }));
vi.mock("./auth-provider", () => ({ useAuth: () => ({ signInWithGoogle }) }));
vi.mock("@/lib/firebase/google", async (original) => ({
  ...(await original<typeof import("@/lib/firebase/google")>()),
  isGoogleSignInConfigured: () => configured,
  startGoogleSignIn: (...args: unknown[]) => startGoogleSignIn(...args),
  completeGoogleRedirect: () => completeGoogleRedirect(),
}));

beforeEach(() => {
  configured = true;
  completeGoogleRedirect.mockResolvedValue(null);
});
afterEach(() => vi.clearAllMocks());

describe("Continue with Google", () => {
  it("exchanges the Firebase token for an application session and opens the workspace", async () => {
    startGoogleSignIn.mockResolvedValue("firebase-id-token");
    signInWithGoogle.mockResolvedValue(undefined);
    render(<GoogleButton />);
    await userEvent.click(screen.getByRole("button", { name: /continue with google/i }));
    await waitFor(() => expect(signInWithGoogle).toHaveBeenCalledWith("firebase-id-token"));
    expect(replace).toHaveBeenCalledWith("/cowork");
  });

  it("ignores a second click while a request is in flight", async () => {
    let finish: (token: string) => void = () => undefined;
    startGoogleSignIn.mockReturnValue(new Promise<string>((resolve) => { finish = resolve; }));
    signInWithGoogle.mockResolvedValue(undefined);
    render(<GoogleButton />);
    const button = screen.getByRole("button");
    await userEvent.click(button);
    expect(button).toBeDisabled();
    await userEvent.click(button);
    expect(startGoogleSignIn).toHaveBeenCalledTimes(1);
    finish("t");
    await waitFor(() => expect(signInWithGoogle).toHaveBeenCalledTimes(1));
  });

  it("shows nothing for a cancelled sign-in but explains a blocked pop-up", async () => {
    startGoogleSignIn.mockRejectedValueOnce({ code: "auth/popup-closed-by-user" });
    render(<GoogleButton />);
    await userEvent.click(screen.getByRole("button"));
    await waitFor(() => expect(screen.getByRole("button")).toBeEnabled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    startGoogleSignIn.mockRejectedValueOnce({ code: "auth/unauthorized-domain" });
    await userEvent.click(screen.getByRole("button"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/authorised|authorized/i);
    expect(signInWithGoogle).not.toHaveBeenCalled();
  });

  it("shows the API's message, such as an existing password account", async () => {
    const { ApiError } = await import("@/lib/api/client");
    startGoogleSignIn.mockResolvedValue("t");
    signInWithGoogle.mockRejectedValue(new ApiError(409, { error: { code: "account_exists", message: "An account with this email already exists. Sign in with your password, then link Google." } }));
    render(<GoogleButton />);
    await userEvent.click(screen.getByRole("button"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/sign in with your password/i);
    expect(replace).not.toHaveBeenCalled();
  });

  it("completes a redirect sign-in when the page loads again", async () => {
    completeGoogleRedirect.mockResolvedValue("redirect-token");
    signInWithGoogle.mockResolvedValue(undefined);
    render(<GoogleButton />);
    await waitFor(() => expect(signInWithGoogle).toHaveBeenCalledWith("redirect-token"));
  });

  it("is disabled, with a note, when Firebase is not configured", () => {
    configured = false;
    render(<GoogleButton />);
    expect(screen.getByRole("button")).toBeDisabled();
    expect(screen.getByText(/not set up/i)).toBeInTheDocument();
  });
});

describe("describeGoogleError", () => {
  it.each([
    ["auth/popup-blocked", /pop-ups/i],
    ["auth/unauthorized-domain", /authorized domains/i],
    ["auth/network-request-failed", /connection/i],
    ["auth/operation-not-allowed", /not enabled/i],
    ["auth/something-new", /failed/i],
  ])("%s", (code, message) => {
    expect(describeGoogleError({ code }).message).toMatch(message);
  });
  it("marks closing the window as a cancellation", () => {
    expect(describeGoogleError({ code: "auth/popup-closed-by-user" }).cancelled).toBe(true);
  });
});
