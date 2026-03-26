// app.js — static frontend for Amplify manual deploy (no build step)

const API_URL = "https://u32xt32687.execute-api.us-west-2.amazonaws.com/analyze";

const runBtn = document.getElementById("runBtn");
const statusEl = document.getElementById("status");
const msgEl = document.getElementById("msg");
const rawEl = document.getElementById("rawJson");
const briefEl = document.getElementById("briefRender");
const pillsEl = document.getElementById("metaPills");
const apiLineEl = document.getElementById("apiLine");

apiLineEl.textContent = `API Endpoint: ${API_URL}`;

function setStatus(text, kind = "") {
  statusEl.textContent = text || "";
  statusEl.className = `status ${kind}`.trim();
}

function setMsg(text) {
  msgEl.textContent = text || "";
}

function esc(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function renderList(items) {
  if (!Array.isArray(items) || items.length === 0) return `<div class="muted">—</div>`;
  return `<ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
}

// Handles cases where API returns Lambda proxy style: { statusCode, body: "..." }
function normalizeResponse(maybe) {
  if (maybe && typeof maybe === "object" && "body" in maybe) {
    const b = maybe.body;
    if (typeof b === "string") {
      try { return JSON.parse(b); } catch { return maybe; }
    }
    return b;
  }
  return maybe;
}

function renderBrief(data) {
  const brief = data?.brief || {};
  const company = data?.company_name ?? "—";
  const briefId = data?.brief_id ?? "—";
  const parquet = data?.parquet_key ?? "—";

  pillsEl.style.display = "flex";
  pillsEl.innerHTML = `
    <div class="pill"><b>Company:</b> ${esc(company)}</div>
    <div class="pill"><b>Brief ID:</b> ${esc(briefId)}</div>
    <div class="pill"><b>Parquet:</b> ${esc(parquet)}</div>
  `;

  briefEl.innerHTML = `
    <div class="sectionTitle">Company Snapshot</div>
    <div class="muted">${esc(brief.company_snapshot || "—")}</div>

    <div class="sectionTitle">Key Talking Points</div>
    ${renderList(brief.key_talking_points)}

    <div class="sectionTitle">Likely Interview Questions</div>
    ${renderList(brief.likely_interview_questions)}

    <div class="sectionTitle">Interviewer Edge</div>
    <div class="muted">${esc(brief.interviewer_edge || "—")}</div>

    <div class="sectionTitle">Red Flags to Avoid</div>
    ${renderList(brief.red_flags_to_avoid)}

    <div class="sectionTitle">Closing Question to Ask</div>
    <div class="muted"><b>${esc(brief.closing_question_to_ask || "—")}</b></div>
  `;
}

async function callApi(payload) {
  const res = await fetch(API_URL, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  const text = await res.text();
  let parsed;
  try { parsed = JSON.parse(text); } catch { parsed = text; }

  const data = normalizeResponse(parsed);

  return { res, data };
}

runBtn.addEventListener("click", async () => {
  const companyName = (document.getElementById("companyName")?.value || "").trim();
  const additionalContext = (document.getElementById("additionalContext")?.value || "").trim();

  if (!companyName) {
    setStatus("Please enter a company name.", "err");
    return;
  }

  const payload = {
    company_name: companyName,
    additional_context: additionalContext || ""
  };

  runBtn.disabled = true;
  setStatus("Generating…", "");
  setMsg("");
  rawEl.textContent = "{}";
  briefEl.innerHTML = "";
  pillsEl.style.display = "none";
  pillsEl.innerHTML = "";

  try {
    const { res, data } = await callApi(payload);

    rawEl.textContent = JSON.stringify(data, null, 2);

    if (!res.ok) {
      setStatus(`HTTP ${res.status}`, "err");
      setMsg("Backend returned an error. See raw JSON below.");
      return;
    }

    setStatus(`HTTP ${res.status} OK`, "ok");
    setMsg("Success — response below.");
    renderBrief(data);

  } catch (err) {
    setStatus("Request failed", "err");
    setMsg("Fetch failed (often CORS). In API Gateway CORS allow Origin=* Headers=* Methods=POST,OPTIONS.");
    rawEl.textContent = JSON.stringify({ error: String(err) }, null, 2);
  } finally {
    runBtn.disabled = false;
  }
});