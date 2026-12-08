import { setTimeout as delay } from "node:timers/promises";
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir } from "node:fs/promises";
import net from "node:net";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const webDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = resolve(webDir, "../..");
const composeFiles = [
  "-f", resolve(repoRoot, "docker-compose.yml"),
  "-f", resolve(repoRoot, "docker-compose.e2e.yml"),
];
const project = `sgr-cowork-e2e-${process.pid}-${Date.now()}`;
const ports = { db: 55433, redis: 6381, api: 8100, web: 3100 };
const env = {
  ...process.env,
  ENV: "test",
  POSTGRES_USER: "cowork_e2e",
  POSTGRES_PASSWORD: "local-only-e2e-password",
  POSTGRES_DB: "skillradar_e2e",
  JWT_SECRET: "local-only-e2e-signing-secret-never-reuse-000000000000000000000000",
  COOKIE_SECURE: "false",
  CORS_ORIGINS: `http://localhost:${ports.web}`,
  API_HOST_PORT: String(ports.api),
  DB_HOST_PORT: String(ports.db),
  REDIS_HOST_PORT: String(ports.redis),
  WEB_HOST_PORT: String(ports.web),
  WEB_API_BASE_URL: `http://localhost:${ports.api}/api/v1`,
  NEXT_PUBLIC_INCLUDE_SYNTHETIC_JOBS: "true",
  COWORK_AI_MOCK_SCENARIO: "multiple",
  ASSISTANT_MOCK: "true",
  ANTHROPIC_API_KEY: "",
  E2E_PROJECT_NAME: project,
  PLAYWRIGHT_BASE_URL: `http://localhost:${ports.web}`,
  API_BASE_URL: `http://localhost:${ports.api}/api/v1`,
  PYTHON_FOR_E2E:
    process.env.PYTHON_FOR_E2E ??
    [
      resolve(repoRoot, "apps/api/.venv/Scripts/python.exe"),
      resolve(repoRoot, "apps/api/.venv/bin/python"),
    ].find((path) => existsSync(path)) ??
    (process.platform === "win32" ? "python" : "python3"),
};

function run(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: repoRoot,
    env,
    stdio: "inherit",
    ...options,
  });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`${command} exited with status ${result.status}`);
}

function compose(...args) {
  run("docker", ["compose", ...composeFiles, "--project-name", project, ...args]);
}

async function assertPortFree(port) {
  await new Promise((resolvePromise, rejectPromise) => {
    const server = net.createServer();
    server.once("error", () => rejectPromise(new Error(`Required E2E port ${port} is already in use`)));
    server.listen(port, "127.0.0.1", () => server.close(resolvePromise));
  });
}

async function waitFor(url, name) {
  const deadline = Date.now() + 240_000;
  let lastError;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(4_000) });
      if (response.ok) return;
      lastError = new Error(`${name} returned HTTP ${response.status}`);
    } catch (error) {
      lastError = error;
    }
    await delay(2_000);
  }
  throw new Error(`${name} did not become ready: ${lastError}`);
}

let stackStarted = false;
try {
  for (const port of Object.values(ports)) await assertPortFree(port);
  await mkdir(resolve(webDir, "test-results"), { recursive: true });
  stackStarted = true;
  compose("up", "--build", "--detach", "db", "redis", "migrate", "api", "worker", "web");
  await waitFor(`${env.API_BASE_URL}/health/ready`, "API/PostgreSQL/Redis");
  await waitFor(env.PLAYWRIGHT_BASE_URL + "/login", "Next.js web app");
  compose("exec", "-T", "api", "alembic", "check");

  // Verify the broker has an actual worker consumer before UI tests enqueue parse/compare work.
  let workerReady = false;
  for (let attempt = 0; attempt < 12 && !workerReady; attempt += 1) {
    const ping = spawnSync(
      "docker",
      ["compose", ...composeFiles, "--project-name", project, "exec", "-T", "worker", "celery", "-A", "app.workers.celery_app", "inspect", "ping", "--timeout=3"],
      { cwd: repoRoot, env, encoding: "utf8", stdio: "pipe" },
    );
    workerReady = ping.status === 0 && ping.stdout.includes("pong");
    if (!workerReady) await delay(2_000);
  }
  if (!workerReady) throw new Error("Celery worker did not answer inspect ping");

  compose("exec", "-T", "api", "python", "/e2e/seed_job.py");
  // Phase 6: search index for the assistant (shared help pages), and one real forecast run
  // over whatever the disposable database holds. It has far too little history to forecast,
  // so the browser test checks the honest "insufficient data" states.
  compose("exec", "-T", "api", "python", "-m", "app.cli", "index-corpus");
  compose("exec", "-T", "api", "python", "-m", "app.cli", "run-forecast");
  // Invoke npm's CLI through Node so this runner works in PowerShell and POSIX
  // shells without relying on platform-specific command shims.
  if (process.env.npm_execpath) {
    run(process.execPath, [process.env.npm_execpath, "run", "e2e:browser"], { cwd: webDir });
  } else {
    run("npm", ["run", "e2e:browser"], { cwd: webDir, shell: process.platform === "win32" });
  }
} finally {
  if (stackStarted) {
    // The project name is unique to this run; -v removes only this disposable E2E database and
    // Redis volumes. Existing development containers and volumes use a different project name.
    const down = spawnSync(
      "docker",
      ["compose", ...composeFiles, "--project-name", project, "down", "--volumes", "--remove-orphans"],
      { cwd: repoRoot, env, stdio: "inherit" },
    );
    if (down.status !== 0) throw new Error("Could not clean up the isolated E2E Compose project");
  }
}
