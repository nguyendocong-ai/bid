#!/usr/bin/env node

const fs = require("fs");
const http = require("http");
const path = require("path");
const { spawn } = require("child_process");

const PORT = Number.parseInt(process.env.CODEX_SERVICE_PORT || "8765", 10);
const HOST_ROOT = process.env.CODEX_SERVICE_HOST_ROOT || "/host";

function sendJson(response, statusCode, payload) {
  response.writeHead(statusCode, { "Content-Type": "application/json" });
  response.end(JSON.stringify(payload));
}

function readBody(request) {
  return new Promise((resolve, reject) => {
    let body = "";
    request.on("data", (chunk) => {
      body += chunk.toString("utf8");
      if (body.length > 1024 * 1024) {
        reject(new Error("Request body too large."));
        request.destroy();
      }
    });
    request.on("end", () => resolve(body));
    request.on("error", reject);
  });
}

function hostPathToContainerPath(hostPath) {
  if (typeof hostPath !== "string" || !hostPath.startsWith("/")) {
    throw new Error("cwd must be an absolute host path.");
  }

  return path.posix.join(HOST_ROOT, hostPath.replace(/^\/+/, ""));
}

function runCodex(args) {
  return new Promise((resolve, reject) => {
    const child = spawn("codex", args, { env: process.env });
    let stdout = "";
    let stderr = "";

    child.stdout.on("data", (chunk) => {
      stdout += chunk.toString("utf8");
    });

    child.stderr.on("data", (chunk) => {
      stderr += chunk.toString("utf8");
    });

    child.on("error", reject);
    child.on("close", (code) => {
      resolve({
        exit_code: code ?? 1,
        stdout,
        stderr,
      });
    });
  });
}

async function handlePrompt(request, response) {
  const rawBody = await readBody(request);
  const payload = rawBody ? JSON.parse(rawBody) : {};

  if (typeof payload.prompt !== "string" || !payload.prompt.trim()) {
    sendJson(response, 400, { error: "prompt is required." });
    return;
  }

  const cwd = typeof payload.cwd === "string" ? payload.cwd : "/";
  const containerCwd = hostPathToContainerPath(cwd);
  if (!fs.existsSync(containerCwd) || !fs.statSync(containerCwd).isDirectory()) {
    sendJson(response, 400, { error: `cwd does not exist: ${cwd}` });
    return;
  }

  const readOnly = Boolean(payload.read_only);
  const json = Boolean(payload.json);
  const yolo = Boolean(payload.yolo);
  const skipGitRepoCheck = payload.skip_git_repo_check !== false;
  const model =
    typeof payload.model === "string" && payload.model.trim()
      ? payload.model.trim()
      : null;

  const args = ["exec"];
  if (skipGitRepoCheck) {
    args.push("--skip-git-repo-check");
  }
  args.push("-C", containerCwd);

  if (yolo) {
    args.push("--yolo");
  } else {
    args.push("--sandbox", readOnly ? "read-only" : "workspace-write");
  }

  if (json) {
    args.push("--json");
  }

  if (model) {
    args.push("--model", model);
  }

  args.push(payload.prompt);

  const result = await runCodex(args);
  sendJson(response, 200, result);
}

const server = http.createServer(async (request, response) => {
  try {
    if (request.method === "GET" && request.url === "/health") {
      sendJson(response, 200, { ok: true });
      return;
    }

    if (request.method === "POST" && request.url === "/prompt") {
      await handlePrompt(request, response);
      return;
    }

    sendJson(response, 404, { error: "Not found." });
  } catch (error) {
    sendJson(response, 500, { error: error.message });
  }
});

server.listen(PORT, "0.0.0.0", () => {
  console.log(`Codex service listening on port ${PORT}`);
});
