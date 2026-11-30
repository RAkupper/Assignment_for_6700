"use strict";

const form = document.getElementById("question-form");
const question = document.getElementById("question");
const askButton = document.getElementById("ask-button");
const status = document.getElementById("request-status");
const error = document.getElementById("error");
const readiness = document.getElementById("readiness");
const results = document.getElementById("results");
const sourcesPanel = document.getElementById("sources");
const visaSelect = document.getElementById("visa");
const dateInput = document.getElementById("as-of");
const answerContext = document.getElementById("answer-context");
const answerStale = document.getElementById("answer-stale");

const ASK_LIMIT_MS = 210000; // past Caddy's 200 s, so the proxy's answer arrives first

const LABELS = { // payload values shown as words
  ecfr: "eCFR", federal_register: "Federal Register", regulation: "Regulation",
  in_force: "in force today", superseded: "since replaced", proposed: "proposed, not in force",
  withdrawn: "withdrawn",
};

const PLAIN_ERRORS = { // Caddy's 502 and 504 have no JSON body; FastAPI's 422 detail is a list
  422: "The question could not be read. Check the question and the date, then try again.",
  502: "The service is restarting. Try again in a moment.",
  504: "The answer took too long. Try again in a minute.",
};

function describeFailure(failure) {
  if (failure.name === "TimeoutError") return "The answer took too long. Please try again.";
  if (failure.name === "AbortError" || failure.name === "TypeError") {
    // Network failures: Chrome says "Failed to fetch", Safari "Load failed" or "Fetch is aborted".
    return "Could not reach the service. Check your connection, then try again.";
  }
  return failure.message || "Something went wrong. Please try again.";
}

async function readResponse(response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    let message = typeof body.detail === "string" ? body.detail
      : PLAIN_ERRORS[response.status] ?? `Request failed (HTTP ${response.status}).`;
    const reason = Array.isArray(body.detail) ? body.detail[0]?.msg : undefined;
    if (response.status === 422 && typeof reason === "string" && reason.startsWith("Value error, ")) {
      message = reason.replace("Value error, ", "").replace(/^./, c => c.toUpperCase()) + ".";
    }
    const wait = Number(response.headers.get("Retry-After"));
    if (response.status === 429 && wait > 0) message = `${message.replace(/\.?$/, ".")} Try again in ${wait} seconds.`;
    throw new Error(message);
  }
  return body;
}

async function checkReadiness() {
  readiness.disabled = true;
  try {
    await readResponse(await fetch("/ready", { signal: AbortSignal.timeout(20000) }));
    readiness.textContent = "● Service ready";
    readiness.dataset.ready = "true";
    readiness.title = "Model and retrieval dependencies passed readiness checks. Click to refresh.";
  } catch (failure) {
    readiness.textContent = "○ Check service";
    readiness.dataset.ready = "false";
    readiness.title = describeFailure(failure);
  } finally {
    readiness.disabled = false;
  }
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function label(value) {
  return LABELS[value] ?? String(value).replaceAll("_", " ");
}

function cardTitle(source) {
  // The deepest heading with words, e.g. "On-campus employment"; markers alone like "(A)" are skipped.
  for (const part of source.heading_path.split(" > ").reverse()) {
    const words = part.replace(/^(\([^)]*\)\s*)+/, "").trim();
    if (words) return words;
  }
  return source.provision_id;
}

function renderAnswer(text, sourceCount) {
  const target = document.getElementById("answer");
  target.replaceChildren();
  let start = 0;
  for (const match of text.matchAll(/\[(\d+)\]/g)) {
    target.append(document.createTextNode(text.slice(start, match.index)));
    const number = Number(match[1]);
    if (number >= 1 && number <= sourceCount) {
      const link = element("a", "citation", match[0]);
      link.href = `#source-${number}`;
      link.setAttribute("aria-label", `View source ${number}`);
      link.addEventListener("click", () => {
        const card = document.getElementById(`source-${number}`);
        card.querySelector("details").open = true;
        card.focus({ preventScroll: true });
      });
      target.append(link);
    } else target.append(document.createTextNode(match[0]));
    start = match.index + match[0].length;
  }
  target.append(document.createTextNode(text.slice(start)));
}

function renderSources(sources) {
  sourcesPanel.replaceChildren();
  document.getElementById("source-count").textContent = `${sources.length} ${sources.length === 1 ? "passage" : "passages"}`;
  if (!sources.length) sourcesPanel.append(element("p", "hint", "No matching evidence passed the search filters."));
  sources.forEach((source, index) => {
    const number = index + 1;
    const card = element("article", "source-card");
    card.id = `source-${number}`;
    card.tabIndex = -1;
    const title = element("h3", "source-title");
    title.append(element("span", "source-number", `[${number}]`), element("span", "", cardTitle(source)));
    const meta = element("p", "source-meta", `${source.provision_id} · ${label(source.source)} · ${label(source.authority)} · ${label(source.status)}`);
    card.append(title, meta);
    if (source.url) {
      const link = element("a", "source-link", "View on eCFR ↗");
      Object.assign(link, { href: source.url, target: "_blank", rel: "noopener noreferrer" });
      link.setAttribute("aria-label", `Open ${source.provision_id} on eCFR in a new tab`);
      card.append(link);
    }
    const details = document.createElement("details");
    details.append(element("summary", "", "Read evidence"));
    if (source.parent_text) details.append(element("p", "parent-text", source.parent_text));
    details.append(element("p", "source-text", source.text));
    card.append(details);
    sourcesPanel.append(card);
  });
}

function today() {
  return new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD in the user's time zone
}

function describeRequest(payload) {
  const visa = payload.visa_type ?? "all visa types";
  const when = payload.as_of ? `rules as of ${payload.as_of}` : "rules in force today";
  return `For: "${payload.question}" · ${visa} · ${when}`;
}

function startTimer() {
  const started = Date.now();
  const show = () => {
    const seconds = Math.round((Date.now() - started) / 1000);
    status.textContent = `Finding evidence and writing a cited answer… ${seconds} s (usually 10 to 40 s)`;
  };
  show();
  const timer = setInterval(show, 1000);
  return () => clearInterval(timer);
}

async function ask({ remember = true } = {}) {
  const text = question.value.trim();
  if (!/\p{L}/u.test(text)) {
    error.textContent = "Type a question with at least one word.";
    error.hidden = false;
    question.focus();
    return;
  }
  error.hidden = true;
  results.hidden = true;
  answerStale.hidden = true;
  document.getElementById("empty-state").hidden = true;
  askButton.disabled = true;
  const payload = { question: text };
  if (visaSelect.value) payload.visa_type = visaSelect.value;
  if (dateInput.value) payload.as_of = dateInput.value;
  if (remember) { // in the tab's history, not the URL, so the question never leaves the browser
    history.pushState({ q: text, visa: visaSelect.value, date: dateInput.value }, "", location.pathname);
  }
  const stopTimer = startTimer();
  try {
    const body = await readResponse(await fetch("/ask", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload), signal: AbortSignal.timeout(ASK_LIMIT_MS),
    }));
    renderSources(body.sources);
    renderAnswer(body.answer, body.sources.length);
    const headings = {
      answered: "Here is what the sources say.",
      model_unavailable: "No written answer right now.",
    };
    document.getElementById("answer-heading").textContent = headings[body.status] ?? "Review the available evidence.";
    answerContext.textContent = describeRequest(payload);
    const hasReferences = document.querySelector("#answer .citation") !== null;
    document.getElementById("answer-note").textContent = body.status === "insufficient_evidence"
      ? "The index did not return enough evidence for this question."
      : body.status === "model_unavailable" ? "The passages below matched your question. Try again in a minute for a written answer."
      : hasReferences ? "Select a numbered citation to inspect its source passage."
      : "The model did not add inline citations. Retrieved evidence is listed alongside for review.";
    results.hidden = false;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    results.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
    status.textContent = "";
  } catch (failure) {
    error.textContent = describeFailure(failure);
    error.hidden = false;
    status.textContent = "";
  } finally {
    stopTimer();
    status.textContent = "";
    askButton.disabled = false;
  }
}

function restore(state) {
  // The back button and a reload bring the question back from the tab's history.
  question.value = state?.q ?? "";
  if (state) visaSelect.value = state.visa;
  dateInput.value = state?.date ?? "";
  if (question.value) ask({ remember: false });
  else { results.hidden = true; document.getElementById("empty-state").hidden = false; }
}

form.addEventListener("submit", event => {
  event.preventDefault();
  ask();
});

question.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit(); // runs the form's own checks, such as the date range
  }
});

for (const control of [question, visaSelect, dateInput]) {
  control.addEventListener("input", () => { if (!results.hidden) answerStale.hidden = false; });
}

document.querySelectorAll("[data-question]").forEach(button => button.addEventListener("click", () => {
  const typed = question.value.trim();
  if (typed && typed !== button.dataset.question && !confirm("Replace your question with this example?")) return;
  question.value = button.dataset.question;
  question.focus();
}));

dateInput.max = today();
window.addEventListener("popstate", event => restore(event.state));
readiness.addEventListener("click", checkReadiness);
checkReadiness();
restore(history.state);
