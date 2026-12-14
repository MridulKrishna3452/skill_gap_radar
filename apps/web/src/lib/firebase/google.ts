/**
 * Google sign-in through Firebase Authentication (modular SDK, loaded on demand).
 *
 * Firebase only proves who the person is. The ID token it returns is sent once to our API,
 * which verifies it and issues the application's own session; the Firebase session is then
 * discarded here, so no Firebase token outlives the exchange.
 */

export type FirebaseWebConfig = { apiKey: string; authDomain: string; projectId: string; appId: string };

export function firebaseConfig(): FirebaseWebConfig | null {
  const config = {
    apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY ?? "",
    authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN ?? "",
    projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID ?? "",
    appId: process.env.NEXT_PUBLIC_FIREBASE_APP_ID ?? "",
  };
  return Object.values(config).every(Boolean) ? config : null;
}

export function isGoogleSignInConfigured(): boolean {
  return firebaseConfig() !== null;
}

export class GoogleSignInError extends Error {
  code: string;
  /** True when the person simply closed the window: not worth an error banner. */
  cancelled: boolean;

  constructor(code: string, message: string, cancelled = false) {
    super(message);
    this.name = "GoogleSignInError";
    this.code = code;
    this.cancelled = cancelled;
  }
}

/** Turn a Firebase error code into something a person can act on. */
export function describeGoogleError(error: unknown): GoogleSignInError {
  if (error instanceof GoogleSignInError) return error;
  const code = typeof error === "object" && error !== null && "code" in error ? String((error as { code: unknown }).code) : "";
  switch (code) {
    case "auth/popup-closed-by-user":
    case "auth/cancelled-popup-request":
    case "auth/user-cancelled":
      return new GoogleSignInError(code, "Google sign-in was cancelled.", true);
    case "auth/popup-blocked":
      return new GoogleSignInError(code, "Your browser blocked the Google sign-in window. Allow pop-ups for this site and try again.");
    case "auth/unauthorized-domain":
      return new GoogleSignInError(code, "This address is not authorised for Google sign-in. Add it under Firebase Authentication > Settings > Authorized domains.");
    case "auth/operation-not-allowed":
      return new GoogleSignInError(code, "Google sign-in is not enabled for this project yet.");
    case "auth/network-request-failed":
      return new GoogleSignInError(code, "We could not reach Google. Check your connection and try again.");
    case "auth/too-many-requests":
      return new GoogleSignInError(code, "Too many attempts. Wait a moment and try again.");
    case "auth/user-disabled":
      return new GoogleSignInError(code, "This Google account has been disabled.");
    case "auth/internal-error":
    case "auth/invalid-api-key":
    case "auth/configuration-not-found":
      return new GoogleSignInError(code, "Google sign-in is not set up correctly. Contact the site owner.");
    default:
      return new GoogleSignInError(code || "unknown", "Google sign-in failed. Please try again.");
  }
}

/** Phones and tablets sign in by redirect: pop-ups are unreliable there. */
export function prefersRedirect(): boolean {
  if (typeof window === "undefined") return false;
  const mobileAgent = /Android|iPhone|iPad|iPod|Mobile/i.test(window.navigator.userAgent);
  return mobileAgent || (window.matchMedia?.("(pointer: coarse)").matches ?? false);
}

async function loadAuth() {
  const config = firebaseConfig();
  if (!config) throw new GoogleSignInError("not-configured", "Google sign-in is not configured.");
  const [{ getApp, getApps, initializeApp }, authModule] = await Promise.all([import("firebase/app"), import("firebase/auth")]);
  const app = getApps().length ? getApp() : initializeApp(config);
  return { auth: authModule.getAuth(app), ...authModule };
}

/**
 * Start Google sign-in. Resolves with a Firebase ID token after a pop-up sign-in, or with
 * `null` when the browser was sent away to Google (redirect): the result is picked up by
 * `completeGoogleRedirect` when the page loads again.
 */
export async function startGoogleSignIn(options: { popupOnly?: boolean } = {}): Promise<string | null> {
  const { auth, GoogleAuthProvider, signInWithPopup, signInWithRedirect, signOut } = await loadAuth();
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });
  try {
    if (!options.popupOnly && prefersRedirect()) {
      await signInWithRedirect(auth, provider);
      return null;
    }
    const result = await signInWithPopup(auth, provider);
    const token = await result.user.getIdToken();
    await signOut(auth);
    return token;
  } catch (error) {
    if (!options.popupOnly && (error as { code?: string })?.code === "auth/popup-blocked") {
      await signInWithRedirect(auth, provider); // fall back rather than fail
      return null;
    }
    throw describeGoogleError(error);
  }
}

/** After a redirect sign-in: the ID token, or null when this page load is not a return from Google. */
export async function completeGoogleRedirect(): Promise<string | null> {
  if (!isGoogleSignInConfigured()) return null;
  try {
    const { auth, getRedirectResult, signOut } = await loadAuth();
    const result = await getRedirectResult(auth);
    if (!result) return null;
    const token = await result.user.getIdToken();
    await signOut(auth);
    return token;
  } catch (error) {
    throw describeGoogleError(error);
  }
}
