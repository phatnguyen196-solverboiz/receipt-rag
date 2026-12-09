"use strict";

const form = document.querySelector("#question-form");
const question = document.querySelector("#question");
const submit = form.querySelector("button");
const scenarioPanel = document.querySelector("#scenarios");
const status = document.querySelector("#status");
const resultPanel = document.querySelector("#result");
const labels = { matched: "Matched to receipts", review: "Review required", insufficient_evidence: "Evidence missing" };
let requestNumber = 0;

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function readable(value) {
  return value === null ? "Unknown" : value;
}

function makeLine(line, currency) {
  const block = node("section", "order-line");
  const heading = node("div", "line-head");
  heading.append(node("h3", "", line.item), node("span", "order-ref", `Line ${line.id}`));
  const metrics = node("dl", "metrics");
  for (const [title, field] of [["Ordered", "ordered"], ["Received", "received"], ["Gross billed", "gross_billed"], ["Net billed", "net_billed"]]) {
    const metric = node("div", "metric");
    metric.append(node("dt", "", title), node("dd", "", readable(line[field])));
    metrics.append(metric);
  }
  const money = node("p", "net-amount", `Net invoice amount ${line.net_amount === null ? "unknown" : `${currency} ${line.net_amount}`}`);
  const trail = node("div", "trail");
  const detail = node("div", "source-detail");
  detail.setAttribute("aria-live", "polite");
  const sourceButtons = [];

  function showSource(record, selected) {
    for (const button of sourceButtons) button.setAttribute("aria-pressed", String(button === selected));
    detail.classList.toggle("exception", record.disposition !== "Included");
    detail.replaceChildren(node("strong", "", `${record.citation} / ${record.disposition}`), node("p", "", record.excerpt));
    if (record.reason) detail.append(node("p", "", record.reason));
  }

  for (const record of line.evidence) {
    const button = node("button", "source");
    button.type = "button";
    button.append(node("strong", "", record.citation), node("span", "", record.label));
    button.addEventListener("click", () => showSource(record, button));
    sourceButtons.push(button);
    trail.append(button);
  }
  const firstException = line.evidence.findIndex(record => record.disposition !== "Included");
  const initial = Math.max(0, firstException);
  showSource(line.evidence[initial], sourceButtons[initial]);
  block.append(heading, metrics, money, node("h4", "source-title", "Source lines"), trail, detail);
  return block;
}

function render(result) {
  const report = node("article", "report");
  const header = node("div", "report-head");
  if (result.status === "abstained") {
    header.append(node("h2", "supplier", "Choose an order"), node("p", "answer", result.answer[0]));
    if (result.candidates.length) header.append(node("p", "route", result.candidates.join(" / ")));
    report.append(header);
    resultPanel.replaceChildren(report);
    return;
  }

  const top = node("div", "report-top");
  const identity = node("div");
  identity.append(node("p", "order-ref", result.order_id), node("h2", "supplier", result.supplier));
  top.append(identity, node("span", `pill ${result.status}`, labels[result.status]));
  header.append(top);
  for (const statement of result.answer) header.append(node("p", "answer", statement));
  if (result.observations.length) {
    const observations = node("ul", "observations");
    for (const observation of result.observations) observations.append(node("li", "", observation));
    header.append(observations);
  }
  header.append(node("p", "route", `${result.route} · ${result.router}`));
  report.append(header);
  for (const line of result.lines) report.append(makeLine(line, result.currency));
  resultPanel.replaceChildren(report);
}

async function ask() {
  const query = question.value.trim();
  if (!query) {
    status.textContent = "Enter a question about the synthetic ledger.";
    question.focus();
    return;
  }
  const current = ++requestNumber;
  submit.disabled = true;
  resultPanel.setAttribute("aria-busy", "true");
  status.textContent = "Retrieving source lines…";
  try {
    const response = await fetch("/api/ask", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: query }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    if (current !== requestNumber) return;
    render(data);
    status.textContent = "";
  } catch (error) {
    if (current === requestNumber) status.textContent = error.message || "The local server could not be reached.";
  } finally {
    if (current === requestNumber) {
      submit.disabled = false;
      resultPanel.removeAttribute("aria-busy");
    }
  }
}

function markScenario() {
  for (const button of scenarioPanel.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.question === question.value.trim()));
  }
}

async function loadScenarios() {
  try {
    const response = await fetch("/api/scenarios");
    if (!response.ok) throw new Error();
    const data = await response.json();
    for (const scenario of data.scenarios) {
      const button = node("button", "scenario", scenario.title);
      button.type = "button";
      button.dataset.question = scenario.question;
      button.addEventListener("click", () => {
        question.value = scenario.question;
        markScenario();
        ask();
      });
      scenarioPanel.append(button);
    }
    markScenario();
  } catch {
    scenarioPanel.replaceChildren(node("p", "route", "Sample cases are unavailable."));
  }
}

form.addEventListener("submit", event => {
  event.preventDefault();
  ask();
});
question.addEventListener("input", markScenario);
loadScenarios();
ask();
