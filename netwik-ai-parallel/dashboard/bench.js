"use strict";
const $ = (id) => document.getElementById(id);
const api = (p, o) => fetch(p, o).then(async (r) => { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText); return r.json(); });
Chart.defaults.color = "#9fb1c2";
Chart.defaults.borderColor = "#26384a";
Chart.defaults.font.family = '"Plex Sans", system-ui, sans-serif';
const COLORS = ["#59d5d0", "#ff786f", "#79a9ff", "#f5bd61", "#b89cff"];
const charts = {};
let DATA = null;
let evalTimer = null;
let EVALUATION = null;

function lineChart(id, title, series, xTitle) {
  charts[id]?.destroy();
  charts[id] = new Chart($(id), { type: "line", data: { datasets: series }, options: {
    maintainAspectRatio: false, animation: false,
    scales: { x: { type: "linear", title: { display: true, text: xTitle || "workers" }, ticks: { precision: 0 } }, y: { beginAtZero: true } },
    plugins: { legend: { position: "bottom" } } } });
}
const ds = (label, pts, i, extra = {}) => ({ label, data: pts, borderColor: COLORS[i % 5], backgroundColor: COLORS[i % 5], borderWidth: 2, pointRadius: 4, tension: 0, ...extra });

function draw() {
  const rows = DATA[$("source").value] || [];
  const table = $("table");
  if (!rows.length) {
    for (const k of Object.keys(charts)) charts[k].destroy();
    table.replaceChildren(Object.assign(document.createElement("div"), { className: "empty", textContent:
      $("source").value === "member1"
        ? "No Member 1 results yet. Drop benchmarks/results/benchmark.csv with columns: " + DATA.expected_columns.join(", ") + " (speedup and efficiency are optional)."
        : "No quick results yet. Press “Run quick benchmark”." }));
    return;
  }
  const sizes = [...new Set(rows.map((r) => r.input_size))].sort((a, b) => a - b);
  const bySize = (s) => rows.filter((r) => r.input_size === s).sort((a, b) => a.workers - b.workers);
  const mk = (field) => sizes.map((s, i) => ds(`${Number(s).toLocaleString()} alarms`, bySize(s).map((r) => ({ x: r.workers, y: r[field] })), i));
  const maxW = Math.max(...rows.map((r) => r.workers));
  lineChart("c-speed", "", [...mk("speedup"), ds("Ideal (linear)", [{ x: 1, y: 1 }, { x: maxW, y: maxW }], 4, { borderDash: [6, 4], pointRadius: 0, borderColor: "#8793a8", backgroundColor: "#8793a8" })]);
  lineChart("c-eff", "", mk("efficiency"));
  lineChart("c-thr", "", mk("throughput_aps"));
  lineChart("c-lat", "", [...sizes.map((s, i) => ds(`p50, ${Number(s).toLocaleString()} alarms`, bySize(s).map((r) => ({ x: r.workers, y: r.latency_ms_p50 })), i)),
    ...sizes.map((s, i) => ds(`p95, ${Number(s).toLocaleString()} alarms`, bySize(s).map((r) => ({ x: r.workers, y: r.latency_ms_p95 })), i, { borderDash: [3, 3] }))]);

  const cols = ["input_size", "workers", "runtime_s", "speedup", "efficiency", "throughput_aps", "latency_ms_p50", "latency_ms_p95"];
  const t = document.createElement("table");
  t.innerHTML = "<thead><tr>" + cols.map((c) => `<th class="n">${c}</th>`).join("") + "</tr></thead>";
  const tb = document.createElement("tbody");
  rows.sort((a, b) => a.input_size - b.input_size || a.workers - b.workers).forEach((r) => {
    const tr = document.createElement("tr");
    cols.forEach((c) => { const td = document.createElement("td"); td.className = "n"; td.textContent = r[c] ?? "n/a"; tr.append(td); });
    tb.append(tr);
  });
  t.append(tb); table.replaceChildren(t);
}

async function load() {
  [DATA, EVALUATION] = await Promise.all([api("/api/benchmarks"), api("/api/evaluations")]);
  const stub = DATA.engine.pipeline === "stub";
  $("engine-chip").textContent = stub ? "Stand-in pipeline (Member 1's parallel engine not connected)" : "Parallel engine connected";
  $("engine-chip").className = "chip " + (stub ? "syn" : "ok");
  $("intro").textContent = stub
    ? "Quick runs measure the stand-in pipeline (with Member 2's real classifier and ranker), not Member 1's final parallel engine."
    : "Quick runs measure the connected parallel engine.";
  $("cpu-note").textContent = `This machine reports ${DATA.cpu_count} CPU core${DATA.cpu_count > 1 ? "s" : ""}. ` +
    "Running more workers than cores cannot give more speed, so speedup beyond the core count should not be expected.";
  if (!DATA.member1.length && DATA.quick.length) $("source").value = "quick";
  draw();
  renderEvaluation(EVALUATION);
  if (EVALUATION.status.running) pollEvaluation();
}

function renderEvaluation(data) {
  EVALUATION = data;
  const select = $("eval-dataset");
  const previous = select.value;
  const activeId = data.status.running ? data.status.dataset_id : null;
  select.replaceChildren(...data.datasets.map((dataset) => {
    const stateLabel = dataset.status === "unseen" ? "UNRUN" : dataset.status.toUpperCase();
    const label = `Scenario ${dataset.scenario_id} · ${dataset.scenario_name} · Holdout ${String(dataset.replicate).padStart(2, "0")} · ${Number(dataset.alarm_count).toLocaleString()} alarms · ${stateLabel}`;
    return Object.assign(document.createElement("option"), {
      value: dataset.dataset_id, textContent: label,
      disabled: dataset.status !== "unseen" && dataset.dataset_id !== activeId,
    });
  }));
  const canKeepPrevious = data.datasets.some((dataset) =>
    dataset.dataset_id === previous && (dataset.status === "unseen" || dataset.dataset_id === activeId));
  if (canKeepPrevious) select.value = previous;
  else {
    const firstUnseen = data.datasets.find((dataset) => dataset.status === "unseen");
    select.value = firstUnseen ? firstUnseen.dataset_id : "";
  }

  const running = Boolean(data.status.running);
  const selected = data.datasets.find((dataset) => dataset.dataset_id === select.value);
  $("eval-run").disabled = running || !selected || selected.status !== "unseen";
  $("eval-workers").disabled = running;
  $("eval-dataset").disabled = running;
  $("eval-progress").hidden = !running && !data.status.error;

  if (running) {
    const phaseName = data.status.phase === "parallel"
      ? `Parallel pass · ${data.status.workers} worker${data.status.workers === 1 ? "" : "s"}`
      : data.status.phase === "serial" ? "Serial baseline"
        : "Starting evaluation";
    $("eval-status").textContent = `${phaseName} · ${Number(data.status.raw || 0).toLocaleString()} / ${Number(data.status.target || 0).toLocaleString()} alarms`;
    $("eval-percent").textContent = `${data.status.progress_pct || 0}%`;
    $("eval-progress-fill").style.width = `${data.status.progress_pct || 0}%`;
  } else if (data.status.error) {
    $("eval-status").textContent = `Evaluation failed: ${data.status.error}`;
    $("eval-percent").textContent = "";
    $("eval-progress-fill").style.width = "0";
  }

  const result = data.status.result || data.completed?.[data.completed.length - 1]?.result;
  if (result) renderEvaluationResult(result);
  else if (!running && !data.status.error) $("eval-result").replaceChildren();
  renderEvaluationHistory(data.completed || []);
}

function renderEvaluationResult(result) {
  const confusion = result.classifier;
  const matched = result.root_cause_exact_match;
  const values = [
    ["Classifier accuracy", `${confusion.accuracy_pct}%`, `${Number(confusion.alarms_scored).toLocaleString()} unique alarms scored`],
    ["Precision / recall / F1", `${confusion.precision_pct}% / ${confusion.recall_pct}% / ${confusion.f1_pct}%`, "Classifier threat-vs-noise metrics"],
    ["Root-cause exact match", matched ? "MATCH" : "MISMATCH", `Expected: ${result.expected_roots.join(", ") || "no root"} · found: ${result.detected_roots.join(", ") || "no root"}`],
    ["Speedup", `${result.speedup}×`, `Serial ${result.serial_wall_s}s · selected ${result.parallel_wall_s}s`],
    ["Parallel efficiency", `${result.efficiency_pct}%`, `${result.selected_workers} worker${result.selected_workers === 1 ? "" : "s"}`],
    ["Throughput", `${Number(result.throughput_alarms_per_s).toLocaleString()} alarms/s`, "End-to-end wall-time denominator"],
    ["Filtered before diagnosis", `${Number(result.duplicates_removed).toLocaleString()} duplicates · ${Number(result.noise_filtered).toLocaleString()} noise`, `${Number(result.threat_alarms).toLocaleString()} threat alarms retained`],
    ["Diagnosis latency p50 / p95", `${result.latency_p50_ms ?? "—"} / ${result.latency_p95_ms ?? "—"} ms`, `${result.incidents} incident${result.incidents === 1 ? "" : "s"}`],
  ];
  const cards = values.map(([label, value, note]) => {
    const card = document.createElement("div");
    card.className = "eval-metric";
    const strong = document.createElement("b");
    strong.textContent = value;
    const title = document.createElement("span");
    title.textContent = label;
    const detail = document.createElement("span");
    detail.textContent = note;
    card.append(strong, title, detail);
    return card;
  });
  const panel = document.createElement("section");
  panel.className = "eval-result";
  const title = document.createElement("h2");
  title.textContent = `${result.dataset_id} · ${result.scenario_name}`;
  const summary = document.createElement("p");
  summary.textContent = `${Number(result.alarm_count).toLocaleString()} generated alarms · ${result.source.replace(/_/g, " ")} · serial baseline compared with ${result.selected_workers} worker${result.selected_workers === 1 ? "" : "s"}.`;
  const metrics = document.createElement("div");
  metrics.className = "eval-metrics";
  metrics.append(...cards);
  const caveat = document.createElement("p");
  caveat.className = "eval-caveat";
  caveat.textContent = `${confusion.scope}. Ground truth was generated with this synthetic dataset; these scores do not estimate accuracy on real telecom data. Speedup uses wall time, including generation, replay, and worker startup.`;
  panel.append(title, summary, metrics, caveat);
  $("eval-result").replaceChildren(panel);
}

function renderEvaluationHistory(completed) {
  const history = $("eval-history");
  if (!completed.length) {
    history.replaceChildren();
    return;
  }
  const recent = [...completed].slice(-10).reverse();
  const rows = recent.map(({ result }) => {
    const row = document.createElement("tr");
    const values = [
      result.dataset_id, result.scenario_name, `${result.classifier.accuracy_pct}%`,
      result.root_cause_exact_match ? "Match" : "Mismatch", `${result.speedup}×`,
    ];
    for (const value of values) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    return row;
  });
  const heading = document.createElement("h2");
  heading.textContent = "Completed holdout runs";
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const header = document.createElement("tr");
  for (const label of ["Dataset", "Scenario", "Classifier accuracy", "Root match", "Speedup"]) {
    const cell = document.createElement("th");
    cell.textContent = label;
    header.append(cell);
  }
  thead.append(header);
  const tbody = document.createElement("tbody");
  tbody.append(...rows);
  table.append(thead, tbody);
  const wrapper = document.createElement("div");
  wrapper.className = "scroll-x";
  wrapper.append(table);
  history.replaceChildren(heading, wrapper);
}

async function refreshEvaluation() {
  try {
    renderEvaluation(await api("/api/evaluations"));
  } catch (error) {
    $("eval-progress").hidden = false;
    $("eval-status").textContent = `Could not read evaluation status: ${error.message}`;
    $("eval-percent").textContent = "";
  }
}

function pollEvaluation() {
  if (evalTimer) clearInterval(evalTimer);
  evalTimer = setInterval(async () => {
    await refreshEvaluation();
    if (!EVALUATION?.status.running) {
      clearInterval(evalTimer);
      evalTimer = null;
    }
  }, 1000);
}

async function startEvaluation() {
  const datasetId = $("eval-dataset").value;
  const workers = Number($("eval-workers").value);
  $("eval-run").disabled = true;
  try {
    await api("/api/evaluations/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dataset_id: datasetId, workers }),
    });
    await refreshEvaluation();
    pollEvaluation();
  } catch (error) {
    $("eval-progress").hidden = false;
    $("eval-status").textContent = `Could not start evaluation: ${error.message}`;
    $("eval-percent").textContent = "";
    $("eval-run").disabled = false;
  }
}

$("eval-run").addEventListener("click", startEvaluation);
async function start(body) {
  try { await api("/api/benchmarks/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); }
  catch (e) { $("progress").textContent = "Could not start: " + e.message; return; }
  $("run").disabled = $("sweep").disabled = true;
  const timer = setInterval(async () => {
    const d = await api("/api/benchmarks");
    const st = d.status;
    $("progress").textContent = st.error ? "Failed: " + st.error : st.running ? "Running: " + st.progress : "Finished.";
    if (!st.running) { clearInterval(timer); $("run").disabled = $("sweep").disabled = false; DATA = d; $("source").value = "quick"; draw(); }
  }, 1000);
}
$("run").addEventListener("click", () => start({ scenario_id: 5, workers: [1, 2, 4, 8], scales: [1] }));
$("sweep").addEventListener("click", () => start({ scenario_id: 5, workers: [1, 2, 4, 8], scales: [0.25, 1, 4, 16] }));
$("source").addEventListener("change", draw);
load();
