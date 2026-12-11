const API_BASE = String(window.__BHARATOPS_CONFIG__?.apiBaseUrl || "").replace(/\/+$/, "");
const API = `${API_BASE}/api/v1`;
const REQUEST_TIMEOUT_MS = 10000;
const $ = (id) => document.getElementById(id);
let activeRunId = null;
let reviewerAuthorization = null;
let demoInfo = { public_demo_mode: false, live_agents_enabled: true };
const WORKFLOW_STORAGE_KEY = "bharatops.activeRunId";
const ROLE_LABELS = {
  invoice_extraction: "Invoice extraction",
  procurement_verification: "Procurement verification",
  risk_analysis: "Risk analysis",
  decision_planning: "Decision planning",
  reconciliation_reporting: "Reconciliation reporting",
};
const SCENARIO_LABELS = {
  "inv-correct-001": "Matched",
  "inv-amount-002": "Price mismatch",
  "inv-quantity-005": "Qty mismatch",
  "inv-duplicate-003": "Duplicate",
  "inv-vendor-004": "Vendor mismatch",
  "inv-no-grn-006": "Missing GRN",
  "inv-incomplete-007": "Incomplete",
};
const sleep = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

async function request(path, options = {}) {
  const { headers: extraHeaders = {}, ...requestOptions } = options;
  const method = String(requestOptions.method || "GET").toUpperCase();
  const attempts = method === "GET" ? 4 : 1;
  const defaultHeaders = method === "GET" ? {} : { "Content-Type": "application/json" };
  let lastError;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    const controller = new AbortController();
    const shouldTimeout = method === "GET" || path.endsWith("/agents");
    const timeoutId = shouldTimeout ? window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS) : null;
    try {
      const response = await fetch(`${API}${path}`, {
        ...requestOptions,
        headers: { ...defaultHeaders, ...extraHeaders },
        signal: controller.signal,
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = body.detail;
        const error = new Error(typeof detail === "object" ? detail.message : detail || `Request failed (${response.status})`);
        error.status = response.status;
        if (response.status < 500 || attempt + 1 === attempts) throw error;
        lastError = error;
      } else {
        return body;
      }
    } catch (error) {
      lastError = error.name === "AbortError"
        ? new Error(`Request timed out after ${REQUEST_TIMEOUT_MS / 1000} seconds.`)
        : error;
      if (lastError.status && lastError.status < 500) throw lastError;
      if (attempt + 1 === attempts) throw lastError;
    } finally {
      if (timeoutId !== null) window.clearTimeout(timeoutId);
    }
    await sleep(Math.min(1500, 200 * (2 ** attempt)));
  }
  throw lastError || new Error("Request failed after bounded retries.");
}

function setApiState(ok, text) {
  const state = $("api-state");
  state.textContent = text;
  state.className = `api-state ${ok ? "ok" : "fail"}`;
}

function applyDemoModeUI(info) {
  demoInfo = info || { public_demo_mode: false, live_agents_enabled: true };
  const badge = $("demo-mode-badge");
  if (badge) {
    badge.innerHTML = demoInfo.public_demo_mode
      ? `<i></i> Public Demo · Deterministic &amp; Simulated (No Live LLM)`
      : `<i></i> Synthetic environment`;
  }
  if ($("workflow-eyebrow") && $("workflow-heading")) {
    if (demoInfo.public_demo_mode) {
      $("workflow-eyebrow").textContent = "PUBLIC DEMO · DETERMINISTIC SIMULATION";
      $("workflow-heading").textContent = "Simulated exception analysis";
      $("agent-status").textContent = "Deterministic demo mode (TrueForge/Ollama offline)";
      $("agent-results").innerHTML = `<p class="empty-note">Run reconciliation, then run deterministic exception analysis. Results are simulated only — no live LLM, MCP, or real payment runs.</p>`;
    } else {
      $("workflow-eyebrow").textContent = "TRUEFORGE WORKFLOW";
      $("workflow-heading").textContent = "Specialist agents";
    }
  }
  const picks = $("scenario-picks");
  if (picks && Array.isArray(info?.scenarios) && info.scenarios.length) {
    picks.innerHTML = info.scenarios.map((item) => {
      const shortLabel = SCENARIO_LABELS[item.invoice_id] || item.invoice_id;
      return `<button type="button" class="scenario-chip" data-invoice-id="${escapeHtml(item.invoice_id)}" title="${escapeHtml(item.description)}">${escapeHtml(shortLabel)} (${escapeHtml(item.invoice_id)})</button>`;
    }).join("");
    picks.querySelectorAll("[data-invoice-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("invoice-id").value = btn.dataset.invoiceId;
      });
    });
  }
}

async function loadDemoInfo() {
  try {
    const info = await request("/demo/info");
    applyDemoModeUI(info);
  } catch (_) {
    // Keep default labels if demo info endpoint is unavailable.
  }
}

async function loadSummary() {
  try {
    const data = await request("/dashboard/summary");
    $("metric-processed").textContent = data.invoices_processed;
    $("metric-matched").textContent = data.matched_invoices;
    $("metric-flagged").textContent = data.flagged_invoices;
    $("metric-pending").textContent = data.pending_approvals;
    setApiState(true, demoInfo.public_demo_mode ? "Public demo API connected · synthetic DB" : "API connected · live data");
  } catch (error) {
    setApiState(false, `API temporarily unavailable - ${error.message}`);
  }
}

function renderResult(data) {
  if (activeRunId && activeRunId !== data.run_id && sessionStorage.getItem(WORKFLOW_STORAGE_KEY) === activeRunId) {
    sessionStorage.removeItem(WORKFLOW_STORAGE_KEY);
  }
  activeRunId = data.run_id;
  const result = $("result");
  result.className = "result";
  const title = data.invoice?.invoice_number || data.invoice?.invoice_id || "Invoice";
  const findings = data.findings || [];
  const workflowButtonLabel = demoInfo.public_demo_mode
    ? "Run deterministic exception analysis (Simulated)"
    : "Run five specialist agents";
  result.innerHTML = `<div class="result-top"><span class="result-title">${escapeHtml(title)} · ${formatMoney(data.invoice?.total_paise)}</span><span class="status ${escapeHtml(data.classification)}">${escapeHtml(data.classification)}</span></div>
    <p class="muted">Vendor: ${escapeHtml(data.vendor?.name || "Unavailable")} · PO: ${escapeHtml(data.purchase_order?.po_number || "Missing")} · GRN: ${escapeHtml(data.goods_receipt?.grn_number || "Missing")}</p>
    ${findings.length ? `<ul class="finding-list">${findings.map((f) => `<li><span class="finding-code">${escapeHtml(f.code)}</span>${escapeHtml(JSON.stringify(f.evidence))}</li>`).join("")}</ul>` : `<p class="muted">Invoice, PO and GRN checks passed. ${escapeHtml(data.recommended_next_action)}</p>`}
    <p class="muted">Run ID: <code>${escapeHtml(data.run_id)}</code></p>
    <button id="run-agents" class="button secondary" type="button">${escapeHtml(workflowButtonLabel)}</button>
    ${data.classification === "MATCHED" ? `<button id="request-approval" class="button secondary" type="button">Request human approval</button>` : ""}`;
  const approvalButton = $("request-approval");
  if (approvalButton) approvalButton.addEventListener("click", () => createApproval(data.run_id));
  $("run-agents").addEventListener("click", () => runAgentReview(data.run_id));
}

function renderAgentWorkflow(data) {
  const workflow = data.agent_workflow || {};
  const roles = workflow.roles || {};
  const trace = workflow.trace || {};
  const isSimulatedDemo = workflow.execution_mode === "PUBLIC_DEMO_SIMULATED" || data.execution_mode === "PUBLIC_DEMO_SIMULATED";
  const labels = [
    ["invoice_extraction", "Invoice extraction"],
    ["procurement_verification", "Procurement verification"],
    ["risk_analysis", "Risk analysis"],
    ["decision_planning", "Decision planning"],
    ["reconciliation_reporting", "Reconciliation reporting"],
  ];
  const rows = labels.map(([key, label]) => {
    const output = roles[key] || {};
    const status = isSimulatedDemo
      ? "SIMULATED"
      : (key === "invoice_extraction" ? output.backend_validation?.status || "COMPLETED" : "COMPLETED");
    const calls = (trace[key]?.tool_calls || []).map((call) => call.name).join(", ");
    const detailText = isSimulatedDemo ? "Deterministic simulation (no TrueForge/Ollama)" : (calls ? `MCP: ${calls}` : "");
    return `<li><strong>${escapeHtml(label)}</strong><span class="status ${escapeHtml(status)}">${escapeHtml(status)}</span>${detailText ? `<small>${escapeHtml(detailText)}</small>` : ""}</li>`;
  }).join("");
  const report = data.agent_report || {};
  const checkpoint = workflow.approval_checkpoint || {};
  const status = isSimulatedDemo
    ? "Simulated deterministic analysis complete (No live AI)"
    : (checkpoint.status === "PAUSED" ? "TrueForge waiting for your decision" : workflow.status || "Completed");
  $("agent-status").textContent = status;
  const checkpointText = isSimulatedDemo
    ? (checkpoint?.status === "PUBLIC_DEMO_GATE"
        ? "Public demo approval gate is pending. Use the Approval Center to record an authenticated SIMULATED_ONLY decision (no real payment or TrueForge call)."
        : "Simulated deterministic analysis only. Live TrueForge/Ollama agents did not execute.")
    : (checkpoint.status === "PAUSED"
        ? `TrueForge paused tool ${escapeHtml(checkpoint.tool_name)}. Use the BharatOps approval center to approve, reject, or investigate; the app will resume TrueForge after that decision.`
        : "No TrueForge tool call is currently waiting for approval.");
  const exceptions = Array.isArray(report.exception_analysis) ? report.exception_analysis : [];
  const exceptionHtml = exceptions.length
    ? `<ul class="finding-list">${exceptions.map((ex) => `<li><span class="finding-code">${escapeHtml(ex.code)}</span>${escapeHtml(ex.explanation)} <em>${escapeHtml(ex.simulated_resolution)}</em></li>`).join("")}</ul>`
    : "";
  $("agent-results").innerHTML = `<ul class="agent-list">${rows}</ul>${exceptionHtml}<p class="muted"><strong>Report:</strong> ${escapeHtml(report.summary || "No report returned.")}</p><p class="muted">Approval state: ${escapeHtml(report.approval_status || "NOT_REQUESTED")} · Simulated action: ${escapeHtml(data.simulated_action_status || report.simulated_action_status || "NOT_EXECUTED")}</p><p class="muted">${checkpointText}</p>`;
}

function formatMoney(paise) {
  if (typeof paise !== "number") return "Amount incomplete";
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(paise / 100);
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}

async function runReconciliation(event) {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  $("run-error").hidden = true;
  try {
    const result = await request("/runs", { method: "POST", body: JSON.stringify({ invoice_id: $("invoice-id").value.trim() }) });
    renderResult(result);
    await loadSummary();
    await loadApprovals();
  } catch (error) {
    $("run-error").textContent = error.message;
    $("run-error").hidden = false;
  } finally {
    button.disabled = false;
  }
}

async function uploadInvoice(event) {
  event.preventDefault();
  const file = $("invoice-file").files[0];
  if (!file) return;
  const button = event.submitter;
  button.disabled = true;
  $("upload-state").textContent = "Uploading and extracting synthetic invoice…";
  try {
    const form = new FormData();
    form.append("file", file);
    const response = await fetch(`${API}/invoices/upload`, { method: "POST", body: form });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail?.message || `Upload failed (${response.status})`);
    $("invoice-id").value = body.invoice_id;
    const warning = body.extraction.extraction_warning ? ` · review: ${body.extraction.extraction_warning}` : "";
    $("upload-state").textContent = `Stored ${body.invoice_id} · extraction ${body.extraction.extraction_status} · confidence ${Math.round((body.extraction.confidence || 0) * 100)}% · SHA-256 ${body.source_sha256.slice(0, 12)}…${warning}`;
  } catch (error) {
    $("upload-state").textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function runAgentReview(runId) {
  const button = $("run-agents");
  if (button) button.disabled = true;
  $("agent-status").textContent = demoInfo.public_demo_mode ? "Running deterministic simulation..." : "Starting five roles...";
  $("agent-results").innerHTML = `<p class="empty-note">${demoInfo.public_demo_mode ? "Running deterministic exception analysis (no live LLM or TrueForge)." : "Starting one workflow. Status checks never submit or restart the run."}</p>`;
  sessionStorage.setItem(WORKFLOW_STORAGE_KEY, runId);
  try {
    await request(`/runs/${encodeURIComponent(runId)}/agents`, { method: "POST", body: "{}" });
  } catch (error) {
    $("agent-status").textContent = "Checking whether the workflow started...";
    $("agent-results").innerHTML = `<p class="empty-note">${escapeHtml(error.message)}. Checking status without resubmitting.</p>`;
  }
  await monitorAgentWorkflow(runId);
  if (button) button.disabled = false;
}

function renderAgentProgress(data) {
  const isSimulated = data.execution_mode === "PUBLIC_DEMO_SIMULATED";
  const rows = (data.roles || []).map((role) => {
    const label = ROLE_LABELS[role.key] || role.key;
    const statusLabel = isSimulated && role.status === "COMPLETED" ? "SIMULATED" : role.status;
    const details = isSimulated
      ? "Deterministic simulated check (no live LLM/MCP)"
      : `MCP calls: ${role.mcp_calls} - retries: ${role.mcp_retries}`;
    return `<li><strong>${escapeHtml(label)}</strong><span class="status ${escapeHtml(statusLabel)}">${escapeHtml(statusLabel)}</span><small>${escapeHtml(details)}</small></li>`;
  }).join("");
  const current = data.current_role === "preparing_agents" ? "Preparing TrueForge agents" : data.current_role === "approval_checkpoint" ? "Waiting for TrueForge approval pause" : ROLE_LABELS[data.current_role] || data.current_role || "Waiting for workflow status";
  $("agent-status").textContent = data.status === "RUNNING" ? `Running - ${current}` : data.status;
  const error = data.status === "BLOCKED" ? `<p class="error">Workflow blocked (${escapeHtml(data.error_code || "UNKNOWN_ERROR")}): ${escapeHtml(data.error_message || "No additional details were recorded.")} Completed roles are saved; retry resumes from the first incomplete role.</p>` : "";
  $("agent-results").innerHTML = `<ul class="agent-list">${rows}</ul>${error || `<p class="muted">Role progress and counts are saved. Polling reads status only; it will not start another run.</p>`}`;
}

async function monitorAgentWorkflow(runId) {
  const runButton = $("run-agents");
  if (runButton) runButton.disabled = true;
  let consecutiveFailures = 0;
  let delay = 1000;
  let nextDashboardRefresh = Date.now() + 6000;
  let nextApprovalRefresh = Date.now() + 12000;
  while (true) {
    try {
      const status = await request(`/runs/${encodeURIComponent(runId)}/agents/status`);
      consecutiveFailures = 0;
      delay = 1000;
      renderAgentProgress(status);
      if (status.status === "COMPLETED") {
        if (!status.result || !status.report_ready) {
          $("agent-status").textContent = "Report missing";
          $("agent-results").innerHTML = `<p class="error">The workflow stopped without a stored final report. This run is not complete.</p>`;
          if (runButton) runButton.disabled = false;
          return;
        }
        renderAgentWorkflow(status.result);
        sessionStorage.removeItem(WORKFLOW_STORAGE_KEY);
        await loadSummary();
        await loadApprovals();
        if (runButton) runButton.disabled = false;
        return;
      }
      if (status.status === "BLOCKED" || status.status === "NOT_STARTED") {
        if (runButton) runButton.disabled = false;
        return;
      }
      if (Date.now() >= nextDashboardRefresh) {
        await loadSummary();
        nextDashboardRefresh = Date.now() + 6000;
      }
      if (Date.now() >= nextApprovalRefresh) {
        await loadApprovals();
        nextApprovalRefresh = Date.now() + 12000;
      }
      await sleep(1500);
    } catch (error) {
      consecutiveFailures += 1;
      $("agent-status").textContent = `Status interrupted - retry ${consecutiveFailures}/5`;
      if (consecutiveFailures >= 5) {
        $("agent-results").innerHTML = `<p class="error">Could not recover workflow status: ${escapeHtml(error.message)}. The workflow was not restarted; refresh to check the saved state.</p>`;
        if (runButton) runButton.disabled = false;
        return;
      }
      await sleep(delay);
      delay = Math.min(8000, delay * 2);
    }
  }
}


async function createApproval(runId) {
  try {
    const approval = await request(`/runs/${encodeURIComponent(runId)}/approval`, { method: "POST", body: "{}" });
    await loadApprovals();
    alert(`Approval request ${approval.approval_id} is pending. No simulated action has run.`);
  } catch (error) {
    alert(error.message);
  }
}

async function decide(approvalId, runId, decision) {
  const reason = decision === "approve" ? "Approved in the BharatOps dashboard." : decision === "reject" ? "Rejected in the BharatOps dashboard." : "Requested further investigation in the BharatOps dashboard.";
  try {
    await request(`/approvals/${encodeURIComponent(approvalId)}/decision`, {
      method: "POST",
      headers: { Authorization: reviewerAuthorization },
      body: JSON.stringify({ decision, run_id: runId, reason }),
    });
    await loadApprovals();
    await loadSummary();
    await loadActiveRunReport();
  } catch (error) {
    alert(error.message);
    await loadApprovals();
  }
}

async function loadActiveRunReport() {
  if (!activeRunId) return;
  try {
    const status = await request(`/runs/${encodeURIComponent(activeRunId)}/agents/status`);
    if (status.result?.agent_workflow) renderAgentWorkflow(status.result);
  } catch (_) {
    // A reconciliation can exist before its agent workflow has started.
  }
}

async function loadApprovals() {
  try {
    const data = await request("/approvals?status=pending");
    const items = data.approvals;
    $("approval-count").textContent = items.length;
    $("approvals").innerHTML = items.length ? items.map((item) => `<article class="approval-card"><div class="approval-meta"><strong>Simulated action · ${escapeHtml(item.approval_id.slice(0, 8))}</strong><span class="status PENDING">PENDING</span></div><p>Run <code>${escapeHtml(item.run_id)}</code><br>Expires ${escapeHtml(new Date(item.expires_at).toLocaleString())}</p><div class="approval-actions"><button class="button primary" data-id="${escapeHtml(item.approval_id)}" data-run-id="${escapeHtml(item.run_id)}" data-decision="approve" ${reviewerAuthorization ? "" : "disabled"}>Approve</button><button class="button danger" data-id="${escapeHtml(item.approval_id)}" data-run-id="${escapeHtml(item.run_id)}" data-decision="reject" ${reviewerAuthorization ? "" : "disabled"}>Reject</button><button class="button secondary" data-id="${escapeHtml(item.approval_id)}" data-run-id="${escapeHtml(item.run_id)}" data-decision="investigate" ${reviewerAuthorization ? "" : "disabled"}>Investigate</button></div></article>`).join("") : `<p class="empty-note">No pending approvals.</p>`;
    $("approvals").querySelectorAll("[data-decision]").forEach((button) => button.addEventListener("click", () => decide(button.dataset.id, button.dataset.runId, button.dataset.decision)));
  } catch (error) {
    $("approvals").innerHTML = `<p class="empty-note">Could not load approvals: ${escapeHtml(error.message)}</p>`;
  }
}

function basicAuthorization(username, password) {
  const bytes = new TextEncoder().encode(`${username}:${password}`);
  let binary = "";
  bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
  return `Basic ${btoa(binary)}`;
}

async function signInReviewer(event) {
  event.preventDefault();
  const username = $("reviewer-username").value.trim();
  const password = $("reviewer-password").value;
  const candidate = basicAuthorization(username, password);
  try {
    const session = await request("/reviewer/session", { headers: { Authorization: candidate } });
    reviewerAuthorization = candidate;
    $("reviewer-state").textContent = `Signed in as ${session.identity}. Credentials stay in this page's memory.`;
    $("reviewer-password").value = "";
    $("reviewer-logout").hidden = false;
    await loadApprovals();
  } catch (error) {
    reviewerAuthorization = null;
    $("reviewer-state").textContent = error.message;
    await loadApprovals();
  }
}

function signOutReviewer() {
  reviewerAuthorization = null;
  $("reviewer-state").textContent = "Not signed in. Approval decisions require reviewer credentials.";
  $("reviewer-logout").hidden = true;
  $("reviewer-password").value = "";
  loadApprovals();
}

$("run-form").addEventListener("submit", runReconciliation);
$("upload-form").addEventListener("submit", uploadInvoice);
$("reviewer-login").addEventListener("submit", signInReviewer);
$("reviewer-logout").addEventListener("click", signOutReviewer);
async function initializeDashboard() {
  await loadDemoInfo();
  await loadSummary();
  await loadApprovals();
  const savedRunId = sessionStorage.getItem(WORKFLOW_STORAGE_KEY);
  if (!savedRunId) return;
  activeRunId = savedRunId;
  request(`/runs/${encodeURIComponent(savedRunId)}/report`).then(renderResult).catch(() => {});
  monitorAgentWorkflow(savedRunId);
}

initializeDashboard();
