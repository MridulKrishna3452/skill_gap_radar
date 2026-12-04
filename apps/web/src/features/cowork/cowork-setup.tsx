"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, BriefcaseBusiness, FileText, LoaderCircle, RotateCw, Upload } from "lucide-react";
import { apiRequest, ApiError } from "@/lib/api/client";
import type { Job, Page, Resume } from "@/lib/api/types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

function jobSearchQuery(query: string): string {
  const params = new URLSearchParams({ limit: "100" });
  if (query.trim()) params.set("q", query.trim());
  if (process.env.NEXT_PUBLIC_INCLUDE_SYNTHETIC_JOBS === "true") {
    params.set("include_synthetic", "true");
  }
  return `/jobs?${params.toString()}`;
}

export function CoworkSetup() {
  const router = useRouter();
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [resumeId, setResumeId] = useState("");
  const [jobId, setJobId] = useState("");
  const [jobQuery, setJobQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadChoices = useCallback(async (showLoading = true) => {
    if (showLoading) setLoading(true);
    setError("");
    try {
      const [resumeRows, jobPage] = await Promise.all([
        apiRequest<Resume[]>("/resumes"),
        apiRequest<Page<Job>>(jobSearchQuery("")),
      ]);
      setResumes(resumeRows);
      setJobs(jobPage.items);
      setResumeId((current) => current || resumeRows.find((resume) => resume.status === "parsed")?.id || "");
      setJobId((current) => current || String(jobPage.items[0]?.id ?? ""));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Resume and job choices could not be loaded.");
    } finally {
      if (showLoading) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => { void loadChoices(); }, 0);
    return () => window.clearTimeout(timer);
  }, [loadChoices]);

  useEffect(() => {
    if (!resumes.some((resume) => resume.status === "queued" || resume.status === "parsing")) return;
    const timer = window.setInterval(() => { void loadChoices(false); }, 4000);
    return () => window.clearInterval(timer);
  }, [resumes, loadChoices]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams({ limit: "100" });
      if (jobQuery.trim()) params.set("q", jobQuery.trim());
      if (process.env.NEXT_PUBLIC_INCLUDE_SYNTHETIC_JOBS === "true") {
        params.set("include_synthetic", "true");
      }
      void apiRequest<Page<Job>>(`/jobs?${params.toString()}`)
        .then((page) => {
          setJobs(page.items);
          setJobId((current) => page.items.some((job) => String(job.id) === current) ? current : String(page.items[0]?.id ?? ""));
        })
        .catch((err: unknown) => {
          setError(err instanceof ApiError ? err.message : "Jobs could not be searched.");
        });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [jobQuery]);

  async function uploadResume(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fileInput = form.elements.namedItem("resume-file");
    if (!(fileInput instanceof HTMLInputElement) || !fileInput.files?.[0]) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const data = new FormData();
      data.set("file", fileInput.files[0]);
      const result = await apiRequest<{ resume: Resume; queued: boolean }>("/resumes", { method: "POST", body: data });
      setResumeId(result.resume.id);
      setNotice(`${result.resume.filename} is ${result.resume.status === "parsed" ? "ready" : "being parsed"}.`);
      await loadChoices(false);
      setResumeId(result.resume.id);
      form.reset();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The resume could not be uploaded.");
    } finally {
      setBusy(false);
    }
  }

  async function startSession(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await apiRequest<{ id: string }>("/cowork/sessions", {
        method: "POST",
        body: { resume_id: resumeId, job_posting_id: Number(jobId) },
      });
      router.push(`/cowork/${result.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The comparison could not be started.");
      setBusy(false);
    }
  }

  if (loading) return <div role="status" className="flex min-h-64 items-center justify-center gap-2 text-sm text-muted"><LoaderCircle className="size-4 animate-spin" /> Loading your resumes and available jobs</div>;

  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_340px]">
      <section>
        <p className="mb-3 text-sm font-medium text-muted">Cowork workspace</p>
        <h1 className="max-w-3xl text-4xl font-semibold tracking-tight sm:text-5xl">Shape your resume around the work you want.</h1>
        <p className="mt-5 max-w-2xl text-base leading-7 text-muted">Choose a resume and a job already in Skill Gap Radar. We’ll show where your experience connects and where the role asks for evidence your resume does not contain.</p>
        <div className="mt-8 grid gap-4 sm:grid-cols-3">
          <div className="border-t-2 border-green-ink pt-3"><p className="text-sm font-semibold">Strong evidence</p><p className="mt-1 text-sm leading-5 text-muted">Directly supported text is highlighted in green.</p></div>
          <div className="border-t-2 border-yellow-ink pt-3"><p className="text-sm font-semibold">Related evidence</p><p className="mt-1 text-sm leading-5 text-muted">Connected experience that may need clearer wording.</p></div>
          <div className="border-t-2 border-red-ink pt-3"><p className="text-sm font-semibold">Missing evidence</p><p className="mt-1 text-sm leading-5 text-muted">Requirements to verify. We never fill these in for you.</p></div>
        </div>
        <Card className="mt-8">
          <CardHeader><h2 className="text-lg font-semibold">Start a comparison</h2><p className="mt-1 text-sm text-muted">Your source resume stays untouched.</p></CardHeader>
          <CardContent>
            {error && <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-md bg-red-50 p-3 text-sm text-red-800"><span>{error}</span><Button type="button" size="small" variant="secondary" onClick={() => void loadChoices()}>Retry</Button></div>}
            {notice && <p role="status" className="mb-4 rounded-md bg-green-soft p-3 text-sm text-green-ink">{notice}</p>}
            <form onSubmit={startSession} className="grid gap-5">
              <div className="space-y-2"><label htmlFor="resume-choice" className="text-sm font-medium">Resume</label><select id="resume-choice" name="resume_id" required value={resumeId} onChange={(event) => setResumeId(event.target.value)} className="min-h-11 w-full rounded-md border border-line bg-white px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink">
                <option value="">Select a parsed resume</option>
                {resumes.map((resume) => <option key={resume.id} value={resume.id} disabled={resume.status !== "parsed"}>{resume.filename} — {resume.status}</option>)}
              </select><p className="text-xs text-muted">Only resumes that have finished parsing can be compared.</p></div>
              <div className="space-y-2"><label htmlFor="job-search" className="text-sm font-medium">Find a job description</label><input id="job-search" name="job-search" autoComplete="off" value={jobQuery} onChange={(event) => setJobQuery(event.target.value)} placeholder="Search job titles" className="min-h-11 w-full rounded-md border border-line bg-white px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink" /><label htmlFor="job-choice" className="text-sm font-medium">Select a job</label><select id="job-choice" name="job_posting_id" required value={jobId} onChange={(event) => setJobId(event.target.value)} className="min-h-11 w-full rounded-md border border-line bg-white px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink">
                <option value="">Select an available job</option>
                {jobs.map((job) => <option key={job.id} value={job.id}>{job.title}{job.company ? ` · ${job.company}` : ""}</option>)}
              </select></div>
              <Button disabled={busy || !resumeId || !jobId} className="justify-self-start">{busy ? <><LoaderCircle className="size-4 animate-spin" /> Starting comparison</> : <>Compare resume <ArrowRight className="size-4" /></>}</Button>
            </form>
          </CardContent>
        </Card>
        {resumes.length === 0 && <form onSubmit={uploadResume} className="mt-5 rounded-lg border border-dashed border-line bg-white p-5">
          <label htmlFor="resume-file" className="mb-3 flex items-center gap-2 text-sm font-semibold"><Upload className="size-4" /> Upload a resume</label>
          <div className="flex flex-col gap-3 sm:flex-row"><input id="resume-file" name="resume-file" type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" required className="block min-w-0 flex-1 text-sm file:mr-3 file:rounded-md file:border-0 file:bg-paper file:px-3 file:py-2 file:text-sm file:font-medium" /><Button variant="secondary" disabled={busy}>Upload PDF or DOCX</Button></div>
          <p className="mt-2 text-xs text-muted">The original file is kept in your account. Parsing can take a moment.</p>
        </form>}
        {resumes.length > 0 && <form onSubmit={uploadResume} className="mt-5 rounded-lg border border-dashed border-line bg-white p-5">
          <label htmlFor="resume-file" className="mb-3 flex items-center gap-2 text-sm font-semibold"><Upload className="size-4" /> Add another resume</label>
          <div className="flex flex-col gap-3 sm:flex-row"><input id="resume-file" name="resume-file" type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" required className="block min-w-0 flex-1 text-sm file:mr-3 file:rounded-md file:border-0 file:bg-paper file:px-3 file:py-2 file:text-sm file:font-medium" /><Button variant="secondary" disabled={busy}>Upload</Button></div>
        </form>}
        {(!resumes.length || !jobs.length) && <p className="mt-4 text-sm text-muted">{!jobs.length ? "No job postings are currently available. Try again after jobs have been added." : "Upload a PDF or DOCX resume to begin."}</p>}
      </section>
      <aside className="space-y-4 lg:pt-8">
        <Card><CardHeader className="flex items-center justify-between gap-3"><div className="flex items-center gap-3"><div className="grid size-10 place-items-center rounded-lg bg-paper"><FileText className="size-5" /></div><div><h2 className="font-semibold">Your resumes</h2><p className="text-sm text-muted">{resumes.length} saved</p></div></div><Button type="button" variant="quiet" size="small" onClick={() => void loadChoices()} aria-label="Refresh resumes and jobs"><RotateCw className="size-4" /></Button></CardHeader><CardContent className="space-y-3">
          {resumes.length ? resumes.slice(0, 4).map((resume) => <div key={resume.id} className="flex items-center justify-between gap-2 text-sm"><span className="min-w-0 truncate">{resume.filename}</span><Badge tone={resume.status === "parsed" ? "green" : resume.status === "failed" ? "red" : "neutral"}>{resume.status}</Badge></div>) : <p className="text-sm text-muted">Upload your first PDF or DOCX resume.</p>}
        </CardContent></Card>
        <Card><CardHeader className="flex items-center gap-3"><div className="grid size-10 place-items-center rounded-lg bg-paper"><BriefcaseBusiness className="size-5" /></div><div><h2 className="font-semibold">Available jobs</h2><p className="text-sm text-muted">From your current job library</p></div></CardHeader><CardContent>
          {jobs.length ? <p className="text-sm text-muted">{jobs.length} postings in this search.</p> : <div className="flex items-center justify-between gap-4"><p className="text-sm text-muted">No postings available yet.</p><Button type="button" variant="quiet" size="small" onClick={() => void loadChoices()}><RotateCw className="size-4" /> Retry</Button></div>}
        </CardContent></Card>
      </aside>
    </div>
  );
}
