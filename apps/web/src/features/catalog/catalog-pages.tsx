"use client";

import { useCallback, useEffect, useState } from "react";
import { BriefcaseBusiness, FileText, LoaderCircle, RotateCw, Upload } from "lucide-react";
import { apiRequest, ApiError } from "@/lib/api/client";
import type { Job, Page, Resume } from "@/lib/api/types";
import { AppShell } from "@/components/app-shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

export function ResumeLibrary() {
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    setError("");
    try { setResumes(await apiRequest<Resume[]>("/resumes")); }
    catch (err) { setError(err instanceof ApiError ? err.message : "Resumes could not be loaded."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => { void load(); }, 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  async function upload(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const body = new FormData(); body.set("file", file);
      await apiRequest("/resumes", { method: "POST", body });
      await load();
    } catch (err) { setError(err instanceof ApiError ? err.message : "The resume could not be uploaded."); }
    finally { setBusy(false); }
  }

  return <AppShell><div className="mx-auto max-w-4xl">
    <p className="text-sm text-muted">Your documents</p><h1 className="mt-1 text-3xl font-semibold tracking-tight">Resume library</h1><p className="mt-3 max-w-2xl text-sm leading-6 text-muted">Original uploads stay unchanged. Parsed resumes are ready to compare in Cowork.</p>
    {error && <p role="alert" className="mt-5 rounded-md bg-red-50 p-3 text-sm text-red-800">{error} <button type="button" className="ml-2 underline" onClick={() => void load()}>Retry</button></p>}
    <Card className="mt-6"><CardHeader><h2 className="font-semibold">Upload a resume</h2><p className="mt-1 text-sm text-muted">PDF or DOCX, up to the existing account limit.</p></CardHeader><CardContent><label htmlFor="resume-upload" className="sr-only">Choose a PDF or DOCX resume</label><div className="flex flex-col gap-3 sm:flex-row"><Input id="resume-upload" type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" className="h-auto py-2 file:mr-3 file:rounded-md file:border-0 file:bg-paper file:px-3 file:py-2" onChange={(event) => void upload(event.target.files?.[0])} /><span className="flex items-center gap-2 text-sm text-muted">{busy && <LoaderCircle className="size-4 animate-spin" />}<Upload className="size-4" />{busy ? "Uploading and queueing parse…" : "Private to your account"}</span></div></CardContent></Card>
    <div className="mt-6 flex items-center justify-between"><h2 className="text-lg font-semibold">Saved resumes</h2><Button variant="quiet" size="small" onClick={() => { setLoading(true); void load(); }}><RotateCw className="size-4" /> Refresh</Button></div>
    {loading ? <p role="status" className="mt-4 flex items-center gap-2 text-sm text-muted"><LoaderCircle className="size-4 animate-spin" /> Loading resumes</p> : resumes.length ? <ul className="mt-3 divide-y divide-line rounded-xl border border-line bg-white">{resumes.map((resume) => <li key={resume.id} className="flex flex-wrap items-center justify-between gap-3 p-4"><div className="flex min-w-0 items-center gap-3"><FileText className="size-5 shrink-0 text-muted" /><div className="min-w-0"><p className="truncate text-sm font-medium">{resume.filename}</p><p className="mt-1 text-xs text-muted">{resume.kind.toUpperCase()} · {(resume.size_bytes / 1024).toFixed(0)} KB</p></div></div><Badge tone={resume.status === "parsed" ? "green" : resume.status === "failed" ? "red" : "neutral"}>{resume.status}</Badge></li>)}</ul> : <p className="mt-4 rounded-lg border border-dashed border-line bg-white p-6 text-sm text-muted">No resumes yet. Upload a PDF or DOCX to begin.</p>}
  </div></AppShell>;
}

export function JobLibrary() {
  const [query, setQuery] = useState("");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = useCallback(async (q: string) => {
    setLoading(true); setError("");
    try {
      const params = new URLSearchParams({ limit: "30" });
      if (q.trim()) params.set("q", q.trim());
      const page = await apiRequest<Page<Job>>(`/jobs?${params.toString()}`);
      setJobs(page.items); setTotal(page.total);
    } catch (err) { setError(err instanceof ApiError ? err.message : "Jobs could not be loaded."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { const timer = window.setTimeout(() => { void load(query); }, 250); return () => window.clearTimeout(timer); }, [query, load]);
  return <AppShell><div className="mx-auto max-w-5xl">
    <p className="text-sm text-muted">Your job library</p><h1 className="mt-1 text-3xl font-semibold tracking-tight">Available jobs</h1><p className="mt-3 max-w-2xl text-sm leading-6 text-muted">Search existing postings and compare one with your resume from the Cowork workspace.</p>
    <label htmlFor="job-search" className="sr-only">Search job titles</label><Input id="job-search" className="mt-6 max-w-xl" placeholder="Search job titles" value={query} onChange={(event) => setQuery(event.target.value)} />
    {error && <p role="alert" className="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-800">{error} <button type="button" className="ml-2 underline" onClick={() => void load(query)}>Retry</button></p>}
    <div className="mt-5 flex items-center justify-between"><h2 className="font-semibold">{loading ? "Loading jobs" : `${total} postings`}</h2>{loading && <LoaderCircle className="size-4 animate-spin" aria-label="Loading" />}</div>
    {!loading && jobs.length ? <ul className="mt-3 grid gap-3 md:grid-cols-2">{jobs.map((job) => <li key={job.id}><Card className="h-full"><CardContent className="flex h-full flex-col"><div className="flex items-start gap-3"><span className="grid size-9 shrink-0 place-items-center rounded-md bg-paper"><BriefcaseBusiness className="size-4" /></span><div className="min-w-0"><h3 className="font-semibold leading-5">{job.title}</h3><p className="mt-1 text-sm text-muted">{job.company ?? "Company not listed"}{job.location ? ` · ${job.location}` : ""}</p></div></div><div className="mt-4 flex flex-wrap gap-2">{job.skills.slice(0, 5).map((skill) => <Badge key={skill.skill.id} tone="neutral">{skill.skill.name}</Badge>)}</div><p className="mt-auto pt-4 text-xs text-muted">Use this posting in a Cowork comparison.</p></CardContent></Card></li>)}</ul> : !loading && <p className="mt-4 rounded-lg border border-dashed border-line bg-white p-6 text-sm text-muted">No postings found. Try another search.</p>}
  </div></AppShell>;
}
