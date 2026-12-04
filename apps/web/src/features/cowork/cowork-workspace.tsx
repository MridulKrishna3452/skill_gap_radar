"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { AlertTriangle, ArrowLeft, BrainCircuit, Check, CircleHelp, Download, LoaderCircle, LockKeyhole, RotateCw, ShieldCheck, X } from "lucide-react";
import { apiDownload, apiRequest, ApiError } from "@/lib/api/client";
import type { CoworkDiff, CoworkSession, CoworkVersion } from "@/lib/api/types";
import { AppShell } from "@/components/app-shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { AnnotatedText } from "./annotated-text";

const pendingStates = new Set(["queued", "processing"]);

export function CoworkWorkspace() {
  const params = useParams<{ sessionId: string }>();
  const sessionId = params.sessionId;
  const [session, setSession] = useState<CoworkSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [consentChecked, setConsentChecked] = useState(false);
  const [versions, setVersions] = useState<CoworkVersion[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState("");
  const [versionDiff, setVersionDiff] = useState<CoworkDiff | null>(null);
  const [message, setMessage] = useState("");
  const [editValues, setEditValues] = useState<Record<string, string>>({});
  const [exporting, setExporting] = useState(false);
  const currentVersionRef = useRef<string | null>(null);

  const loadSession = useCallback(async () => {
    setError("");
    try {
      const [result, history] = await Promise.all([
        apiRequest<CoworkSession>(`/cowork/sessions/${sessionId}`),
        apiRequest<CoworkVersion[]>(`/cowork/sessions/${sessionId}/versions`),
      ]);
      setSession(result);
      currentVersionRef.current = result.current_version?.id ?? null;
      setVersions(history);
      setSelectedVersionId((selected) => selected || history[0]?.id || "");
      setEditValues((values) => {
        const next = { ...values };
        for (const suggestion of result.suggestions) {
          if (!(suggestion.id in next)) next[suggestion.id] = suggestion.suggested_replacement ?? "";
        }
        return next;
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The workspace could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  const compareVersion = useCallback(async (versionId: string) => {
    setSelectedVersionId(versionId);
    const selected = versions.find((version) => version.id === versionId);
    if (selected) setMessage(`Showing revision ${selected.revision} compared with the current version.`);
  }, [versions]);

  const currentDiff = versionDiff &&
    versionDiff.to_version_id === session?.current_version?.id &&
    versionDiff.from_version_id === selectedVersionId ? versionDiff : null;

  useEffect(() => {
    const current = session?.current_version;
    if (!current || !selectedVersionId || selectedVersionId === current.id) return;
    let active = true;
    apiRequest<CoworkDiff>(
      `/cowork/sessions/${sessionId}/diff?from_version_id=${selectedVersionId}&to_version_id=${current.id}`,
    ).then((result) => {
      if (active) setVersionDiff(result);
    }).catch((err: unknown) => {
      if (active) setError(err instanceof ApiError ? err.message : "The version comparison could not be loaded.");
    });
    return () => { active = false; };
  }, [session?.current_version, selectedVersionId, sessionId]);

  async function reviewSuggestion(
    suggestionId: string,
    action: "accept" | "reject" | "edit",
  ) {
    if (!session?.current_version) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const path = `/cowork/sessions/${sessionId}/suggestions/${suggestionId}`;
      const options = {
        method: action === "edit" ? "PATCH" : "POST",
        body: {
          expected_version_id: session.current_version.id,
          ...(action === "edit" ? { suggested_replacement: editValues[suggestionId] ?? "" } : {}),
        },
      };
      const response = await apiRequest<{ status: string }>(
        action === "edit" ? path : `${path}/${action}`,
        options,
      );
      setMessage(action === "reject" ? "Suggestion rejected. Your resume text is unchanged." : `Suggestion ${response.status}. A new immutable version was created.`);
      await loadSession();
    } catch (err) {
      setError(err instanceof ApiError && err.status === 409
        ? "This suggestion conflicts with a newer resume version. Review the current text and try again."
        : err instanceof ApiError ? err.message : "The suggestion could not be updated.");
      await loadSession();
    } finally {
      setBusy(false);
    }
  }

  async function undoTo(versionId: string) {
    if (!session?.current_version) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await apiRequest(`/cowork/sessions/${sessionId}/undo`, {
        method: "POST",
        body: { expected_version_id: session.current_version.id, target_version_id: versionId },
      });
      setMessage("Previous text restored as a new version. Version history is preserved.");
      await loadSession();
    } catch (err) {
      setError(err instanceof ApiError && err.status === 409
        ? "The resume changed before it could be restored. Reload and try again."
        : err instanceof ApiError ? err.message : "The previous version could not be restored.");
      await loadSession();
    } finally {
      setBusy(false);
    }
  }

  async function exportCurrentPdf() {
    const version = session?.current_version;
    if (!version) return;
    setExporting(true);
    setError("");
    setMessage("");
    try {
      const result = await apiDownload(`/cowork/sessions/${sessionId}/export`, {
        method: "POST",
        body: { version_id: version.id },
      });
      if (currentVersionRef.current !== version.id) {
        await loadSession();
        setError("The resume changed while the PDF was being prepared. The stale PDF was not downloaded; export the refreshed current version.");
        return;
      }
      const objectUrl = URL.createObjectURL(result.blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = result.filename;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
      setMessage(`Exported revision ${version.revision} as a PDF.`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        await loadSession();
        setError("The resume version changed. The stale PDF was not downloaded; export the refreshed current version.");
      } else {
        setError(err instanceof ApiError ? err.message : "The resume PDF could not be exported.");
      }
    } finally {
      setExporting(false);
    }
  }

  useEffect(() => {
    const timer = window.setTimeout(() => { void loadSession(); }, 0);
    return () => window.clearTimeout(timer);
  }, [loadSession]);
  useEffect(() => {
    if (!session || !(pendingStates.has(session.status) || pendingStates.has(session.ai_status))) return;
    const timer = window.setInterval(() => { void loadSession(); }, 2500);
    return () => window.clearInterval(timer);
  }, [session, loadSession]);

  async function changeConsent(action: "grant" | "revoke") {
    setBusy(true);
    setError("");
    try {
      if (action === "grant") {
        await apiRequest(`/cowork/sessions/${sessionId}/consent`, {
          method: "POST",
          body: { policy_version: session?.consent_policy_version },
        });
        setConsentChecked(false);
      } else {
        await apiRequest(`/cowork/sessions/${sessionId}/consent`, { method: "DELETE" });
      }
      await loadSession();
      setMessage(action === "grant" ? "AI sharing consent saved for this session." : "AI sharing consent revoked for this session.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Consent could not be updated.");
    } finally {
      setBusy(false);
    }
  }

  async function generateSuggestions() {
    setBusy(true);
    setError("");
    try {
      await apiRequest(`/cowork/sessions/${sessionId}/suggestions`, { method: "POST" });
      await loadSession();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Suggestions could not be generated.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <AppShell><div role="status" className="flex min-h-64 items-center justify-center gap-2 text-sm text-muted"><LoaderCircle className="size-4 animate-spin" /> Loading comparison</div></AppShell>;

  return (
      <AppShell>
        <div className="space-y-6">
          <Link href="/cowork" className="inline-flex items-center gap-2 text-sm font-medium text-muted hover:text-ink"><ArrowLeft className="size-4" /> All comparisons</Link>
          {error && <div role="alert" className="flex items-center justify-between gap-4 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-900"><span>{error}</span><Button size="small" variant="secondary" onClick={() => void loadSession()}><RotateCw className="size-4" /> Retry</Button></div>}
          {message && <div role="status" className="rounded-lg border border-green-200 bg-green-soft p-4 text-sm text-green-ink">{message}</div>}
          {!session ? <div className="grid min-h-64 place-items-center rounded-xl border border-line bg-white p-8 text-center"><div><AlertTriangle className="mx-auto size-8 text-red-700" /><h1 className="mt-3 text-lg font-semibold">Comparison unavailable</h1><p className="mt-2 max-w-md text-sm text-muted">This session may have been deleted or you may not have access to it.</p><Button className="mt-5" onClick={() => void loadSession()}>Try again</Button></div></div> : <>
            <header className="flex flex-col justify-between gap-4 border-b border-line pb-5 sm:flex-row sm:items-end">
              <div><p className="text-sm text-muted">Cowork comparison</p><h1 className="mt-1 text-3xl font-semibold tracking-tight">{session.job.title ?? "Selected job"}</h1><p className="mt-1 text-sm text-muted">{session.job.company ?? "Job posting"} · your original resume remains unchanged</p></div>
              <div className="flex flex-wrap items-center gap-2"><Badge tone={session.status === "succeeded" ? "green" : session.status === "failed" ? "red" : "neutral"}>{session.status === "processing" ? "Comparing" : session.status}</Badge>{session.status === "failed" && <Button size="small" variant="secondary" onClick={() => void loadSession()}><RotateCw className="size-4" /> Refresh</Button>}<Button size="small" variant="secondary" disabled={exporting || !session.current_version} onClick={() => void exportCurrentPdf()}>{exporting ? <><LoaderCircle className="size-4 animate-spin" /> Preparing PDF</> : <><Download className="size-4" /> Export PDF</>}</Button></div>
            </header>
            <MatchScoreSummary score={session.match_score} status={session.status} />
            <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1.35fr)_minmax(320px,.65fr)]">
              <section aria-label="Resume comparison" className="min-w-0">
                <Card>
                  <CardHeader className="flex items-center justify-between gap-4"><div><h2 className="font-semibold">Resume evidence</h2><p className="mt-1 text-xs text-muted">Revision {session.current_version?.revision ?? 1} · selected evidence is highlighted</p></div><Legend /></CardHeader>
                  <CardContent>
                    {session.status === "queued" || session.status === "processing" ? <div role="status" className="flex min-h-48 flex-col items-center justify-center gap-3 text-center"><LoaderCircle className="size-6 animate-spin text-muted" /><p className="font-medium">Comparing your resume with this job</p><p className="max-w-sm text-sm text-muted">The uploaded file is not being changed. You can keep this page open while the comparison runs.</p></div> : session.status === "failed" ? <div role="alert" className="rounded-md bg-red-50 p-4 text-sm text-red-900">The comparison stopped ({session.error_code ?? "unknown error"}). Refresh the page to check its current state.</div> : session.current_version ? <div className="max-h-[70vh] overflow-auto rounded-lg border border-line bg-[#fffefa] p-5 sm:p-8"><AnnotatedText text={session.current_version.text} annotations={session.annotations} /></div> : <div className="rounded-md bg-yellow-soft p-4 text-sm text-yellow-ink">Resume text is not available for this session.</div>}
                  </CardContent>
                </Card>
                <Card className="mt-5"><CardHeader><h2 className="font-semibold">Version history &amp; comparison</h2><p className="mt-1 text-sm text-muted">The uploaded resume stays unchanged. Each edit and restore creates a new version.</p></CardHeader><CardContent className="space-y-4">
                  {versions.length > 0 ? <>
                    <ol className="space-y-2" aria-label="Resume version history">{versions.map((version) => <li key={version.id} className="rounded-md border border-line p-3"><div className="flex flex-wrap items-center justify-between gap-2"><div><p className="text-sm font-medium">Revision {version.revision}{version.id === session.current_version?.id ? " · Current" : ""}</p><p className="text-xs text-muted">{version.change_summary} · {new Date(version.created_at).toLocaleString()}</p></div><div className="flex gap-2">{version.id !== session.current_version?.id && <><Button variant="secondary" size="small" disabled={busy} onClick={() => void compareVersion(version.id)}>Compare</Button><Button variant="quiet" size="small" disabled={busy} onClick={() => void undoTo(version.id)}>Restore</Button></>}</div></div><details className="mt-3"><summary className="cursor-pointer text-xs font-medium text-muted">Inspect this version</summary><pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-[#fffefa] p-3 text-xs leading-5">{version.text}</pre></details></li>)}</ol>
                    {currentDiff && <section aria-label="Before and after comparison" className="rounded-lg border border-line bg-[#fffefa] p-4"><h3 className="text-sm font-semibold">Revision {versions.find((item) => item.id === currentDiff.from_version_id)?.revision} → current</h3>{currentDiff.hunks.length ? <ul className="mt-3 space-y-2 font-mono text-xs leading-5">{currentDiff.hunks.map((hunk, index) => <li key={`${hunk.before_start}-${index}`} className="rounded bg-white p-3">{hunk.before_text && <p className="whitespace-pre-wrap text-red-800"><span aria-hidden="true">− </span><del>{hunk.before_text}</del></p>}{hunk.after_text && <p className="whitespace-pre-wrap text-green-900"><span aria-hidden="true">+ </span><ins>{hunk.after_text}</ins></p>}</li>)}</ul> : <p className="mt-2 text-sm text-muted">These versions have no text changes.</p>}</section>}
                  </> : <p className="text-sm text-muted">Version history is loading.</p>}
                </CardContent></Card>
                <Card className="mt-5"><CardHeader><h2 className="font-semibold">Job requirements</h2><p className="mt-1 text-sm text-muted">Compared with evidence found in your resume.</p></CardHeader><CardContent>
                  {session.requirements.length ? <ul className="divide-y divide-line">{session.requirements.map((requirement) => <li key={requirement.id} className="py-4 first:pt-0 last:pb-0">
                    <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="font-medium">{requirement.label}</p><p className="mt-1 text-xs capitalize text-muted">{requirement.importance.replaceAll("_", " ")} · weight {requirement.importance_weight.toFixed(1)}</p></div><Badge tone={requirement.fit === "supported" ? "green" : requirement.fit === "related" ? "yellow" : "red"}>{requirement.fit}</Badge></div>
                    <p className="mt-3 text-sm leading-6">{requirement.explanation}</p>
                    {requirement.resume_evidence.length > 0 && <div className="mt-3 border-l-2 border-green-700 pl-3"><p className="text-xs font-semibold text-green-900">Resume evidence</p><ul className="mt-1 space-y-1">{requirement.resume_evidence.map((evidence) => <li key={`${evidence.version_id}-${evidence.start}-${evidence.end}`} className="text-sm leading-6 text-ink">“{evidence.quote}”</li>)}</ul></div>}
                    {requirement.eligible_for_score && requirement.source_excerpt && <div className="mt-3 border-l-2 border-line pl-3"><p className="text-xs font-semibold text-muted">{requirement.source_field === "title" ? "Job title evidence" : "Job description evidence"}</p><p className="mt-1 text-sm leading-6 text-muted">“{requirement.source_excerpt}”</p></div>}
                    {!requirement.eligible_for_score && <p className="mt-3 text-xs text-muted">Job-source evidence could not be validated; this requirement is excluded from the score.</p>}
                  </li>)}</ul> : <p className="text-sm text-muted">Requirements will appear when comparison finishes.</p>}
                </CardContent></Card>
              </section>
              <aside className="space-y-5" aria-label="Suggestions and review">
                <Card><CardHeader className="flex items-start gap-3"><span className="grid size-10 shrink-0 place-items-center rounded-lg bg-[#e8eef2]"><BrainCircuit className="size-5" aria-hidden="true" /></span><div><h2 className="font-semibold">Suggestions</h2><p className="mt-1 text-sm text-muted">Evidence-based drafts for your review</p></div></CardHeader><CardContent className="space-y-4">
                  <ConsentControl session={session} checked={consentChecked} onCheck={setConsentChecked} busy={busy} onConsent={changeConsent} onGenerate={generateSuggestions} />
                  {session.ai_status === "queued" || session.ai_status === "processing" ? <div role="status" className="flex items-center gap-2 rounded-md bg-paper p-3 text-sm text-muted"><LoaderCircle className="size-4 animate-spin" /> Checking selected evidence</div> : null}
                  {session.ai_status === "unavailable" && <div role="status" className="rounded-md bg-paper p-3 text-sm text-muted">AI suggestions are unavailable ({session.ai_error_code ?? "not configured"}). The deterministic comparison, manual suggestion review, and version history remain available.</div>}
                  {session.ai_status === "failed" && <div role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-900">Suggestions could not be generated ({session.ai_error_code ?? "request failed"}). Your comparison is unchanged. You can retry.</div>}
                  <p className="sr-only" aria-live="polite" aria-atomic="true">{session.ai_status === "succeeded" && session.suggestions.length > 0 ? `${session.suggestions.length} suggestions are ready for review.` : ""}</p>
                  {session.suggestions.length ? <ul className="space-y-3">{session.suggestions.map((suggestion) => <li key={suggestion.id} className="rounded-lg border border-line p-4">
                    <div className="flex items-start justify-between gap-3"><div className="flex items-center gap-2"><Check className="size-4 text-green-ink" /><p className="text-sm font-semibold">{suggestion.requirement?.label ?? "Resume wording"}</p></div><Badge tone="neutral">{suggestion.status}</Badge></div>
                    <p className="mt-3 text-xs font-medium text-muted">CURRENT WORDING</p><p className="mt-1 text-sm leading-6">{suggestion.original_text}</p>
                    <label htmlFor={`replacement-${suggestion.id}`} className="mt-3 block text-xs font-medium text-muted">SUGGESTED WORDING · EDIT BEFORE APPLYING</label>
                    <textarea id={`replacement-${suggestion.id}`} name={`replacement-${suggestion.id}`} rows={4} value={editValues[suggestion.id] ?? suggestion.suggested_replacement ?? ""} onChange={(event) => setEditValues((values) => ({ ...values, [suggestion.id]: event.target.value }))} disabled={suggestion.status !== "pending" || busy} className="mt-1 w-full resize-y break-words rounded-md border border-line bg-green-soft/70 p-3 text-sm leading-6 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink disabled:opacity-70" />
                    <p className="mt-3 text-sm leading-6 text-muted">{suggestion.reason}</p>
                    {suggestion.status === "pending" ? <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-3"><Button size="small" disabled={busy} onClick={() => void reviewSuggestion(suggestion.id, "accept")}><Check className="size-4" /> Accept</Button><Button size="small" variant="secondary" disabled={busy} onClick={() => void reviewSuggestion(suggestion.id, "edit")}>Save edit</Button><Button size="small" variant="quiet" disabled={busy} onClick={() => void reviewSuggestion(suggestion.id, "reject")}><X className="size-4" /> Reject</Button></div> : <p className="mt-3 border-t border-line pt-3 text-xs text-muted">Reviewed as {suggestion.status}. The suggestion remains in your history.</p>}
                  </li>)}</ul> : session.ai_status === "succeeded" ? <p className="rounded-md bg-paper p-3 text-sm text-muted">No rewrites passed evidence validation. Your comparison is still available.</p> : session.ai_status === "idle" && !session.anthropic_consent ? <p className="rounded-md bg-paper p-3 text-sm leading-6 text-muted">Consent is off by default. You can review the deterministic comparison without enabling AI.</p> : null}
                  {(session.ai_status === "idle" || session.ai_status === "failed") && session.anthropic_consent && <div><Button disabled={busy || session.status !== "succeeded"} onClick={() => void generateSuggestions()}>{busy ? <><LoaderCircle className="size-4 animate-spin" /> Starting</> : session.ai_status === "failed" ? "Retry suggestions" : "Generate suggestions"}</Button><p className="mt-2 text-xs leading-5 text-muted">Suggestions stay pending until you accept, reject, or save an edit. Each accepted or edited suggestion creates a new immutable version.</p></div>}
                </CardContent></Card>
                <Card><CardHeader><div className="flex items-center gap-2"><ShieldCheck className="size-4" /><h2 className="text-sm font-semibold">Review the evidence</h2></div></CardHeader><CardContent><p className="text-sm leading-6 text-muted">Every rewrite is tied to a precise resume passage. Claims that introduce unsupported facts or numbers are rejected automatically. Missing requirements remain questions, never invented resume text.</p></CardContent></Card>
              </aside>
            </div>
          </>}
        </div>
      </AppShell>
  );
}

function MatchScoreSummary({ score, status }: { score: CoworkSession["match_score"]; status: CoworkSession["status"] }) {
  const pending = status === "queued" || status === "processing";
  const displayedScore = score.score === null
    ? null
    : new Intl.NumberFormat(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(score.score);
  const announcedScore = score.score === null
    ? null
    : new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(score.score);
  const scoreReason = score.reason === "no_resume_evidence"
    ? "A score is unavailable because no validated skill evidence was found in the parsed resume."
    : score.reason === "insufficient_requirements"
      ? "A score is unavailable because fewer than three valid job requirements were found."
      : null;
  return <section aria-labelledby="match-score-heading" aria-live="polite" aria-atomic="true" className="grid gap-5 rounded-xl border border-line bg-white p-5 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:p-6">
    <div><h2 id="match-score-heading" className="text-sm font-semibold">Overall resume match</h2>{pending ? <p className="mt-2 max-w-2xl text-sm leading-6 text-muted">The score and requirement counts will appear when the comparison finishes.</p> : score.score === null ? <p className="mt-2 max-w-2xl text-sm leading-6 text-muted">{status === "failed" ? "The comparison did not finish, so no score is available." : scoreReason ?? "A score is unavailable for this comparison."}</p> : <><p className="mt-1 text-4xl font-semibold tracking-tight tabular-nums" aria-label={`Overall match score ${announcedScore} percent`}>{displayedScore}<span className="ml-1 text-xl text-muted">%</span></p><p className="mt-2 max-w-2xl text-xs leading-5 text-muted">100 * sum(weight * value) / sum(weight). Supported = 1.0, related = 0.5, and missing = 0.0. Requires at least 3 valid job requirements and validated resume skill evidence.</p></>}</div>
    {!pending && <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:min-w-72 sm:grid-cols-4"><ScoreCount label="Evaluated" value={score.requirements_evaluated} /><ScoreCount label="Supported" value={score.supported_count} /><ScoreCount label="Related" value={score.related_count} /><ScoreCount label="Missing" value={score.missing_count} /></dl>}
  </section>;
}

function ScoreCount({ label, value }: { label: string; value: number }) {
  return <div><dt className="text-xs text-muted">{label}</dt><dd className="mt-1 text-xl font-semibold tabular-nums">{new Intl.NumberFormat().format(value)}</dd></div>;
}

function Legend() {
  return <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted" aria-label="Highlight colors"><span className="inline-flex items-center gap-1"><i className="size-2.5 rounded-full bg-green-ink" />Strong</span><span className="inline-flex items-center gap-1"><i className="size-2.5 rounded-full bg-yellow-ink" />Related</span><span className="inline-flex items-center gap-1"><i className="size-2.5 rounded-full bg-red-ink" />Missing</span></div>;
}

function ConsentControl({
  session, checked, onCheck, busy, onConsent, onGenerate,
}: {
  session: CoworkSession;
  checked: boolean;
  onCheck: (checked: boolean) => void;
  busy: boolean;
  onConsent: (action: "grant" | "revoke") => Promise<void>;
  onGenerate: () => Promise<void>;
}) {
  if (session.anthropic_consent) return <div className="rounded-lg border border-line bg-paper p-4">
    <div className="flex items-start gap-2"><LockKeyhole className="mt-0.5 size-4 shrink-0 text-muted" /><div><p className="text-sm font-semibold">AI sharing is enabled for this session</p><p className="mt-1 text-xs leading-5 text-muted">Only selected, contact-masked resume excerpts and related job requirements can be sent.</p></div></div>
    <Button type="button" variant="quiet" size="small" className="mt-3" disabled={busy} onClick={() => void onConsent("revoke")}><X className="size-4" /> Revoke consent</Button>
    {session.ai_status === "revoked" && <Button type="button" size="small" className="ml-2 mt-3" disabled={busy} onClick={() => void onGenerate()}>Try again</Button>}
  </div>;
  return <div className="rounded-lg border border-line p-4">
    <div className="flex items-center gap-2 text-sm font-semibold"><CircleHelp className="size-4" /> Before enabling AI</div>
    <p className="mt-2 text-xs leading-5 text-muted">With your consent, selected resume excerpts with email addresses, phone numbers, and URLs removed, plus relevant job requirements, are sent to Anthropic to draft suggestions. Your full uploaded file is not sent. You can revoke consent at any time; a request already sent cannot be recalled.</p>
    <label className="mt-4 flex cursor-pointer items-start gap-2 text-sm leading-5"><input type="checkbox" name="anthropic-consent" checked={checked} onChange={(event) => onCheck(event.target.checked)} className="mt-1 size-4 accent-ink" /><span>I agree to send selected, contact-masked resume excerpts to Anthropic for this session.</span></label>
    <Button type="button" size="small" className="mt-3" disabled={!checked || busy} onClick={() => void onConsent("grant")}>Save consent</Button>
  </div>;
}
