"use strict";

const $ = (id) => document.getElementById(id);
function el(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of kids.flat()) node.append(child instanceof Node ? child : document.createTextNode(child ?? ""));
  return node;
}

const api = (path, options) => fetch(path, options).then(async (response) => {
  if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || response.statusText);
  return response.json();
});

const S = {
  scenarios: [], speed: 10, workers: 4, running: false, pending: false,
  selected: null, current: null, touched: false, valid_speeds: [1, 10, 50, 100], valid_workers: [1, 2, 4, 8],
};
let M;

function resetModel() {
  M = {
    raw: 0, dup: 0, noise: 0, incidents: 0, t: 0, cards: [], lat: [],
    series: [], done: null, started: null,
  };
}
resetModel();

/* ---------- controls ---------- */
function reportControlError(message) {
  const box = $("form-error");
  box.textContent = message;
  box.hidden = !message;
}

function seg(container, values, key, format) {
  container.replaceChildren(...values.map((value) => el("button", {
    type: "button", "aria-pressed": String(S[key] === value),
    disabled: S.running || S.pending,
    onclick: async () => {
      S[key] = value;
      S.touched = true;
      renderControls();
      try {
        await api(key === "speed" ? "/api/speed" : "/api/workers", {
          method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ [key]: value }),
        });
        reportControlError("");
      } catch (error) {
        reportControlError(`Could not save setting: ${error.message}`);
      }
    },
  }, format(value))));
}

function renderControls() {
  seg($("speed"), S.valid_speeds, "speed", (value) => `${value}×`);
  seg($("workers"), S.valid_workers, "workers", String);
  $("scenarios").replaceChildren(...S.scenarios.map((scenario) => el("button", {
    class: "scn", type: "button", disabled: S.running || S.pending,
    "aria-pressed": String(S.selected === scenario.id),
    onclick: () => selectScenario(scenario),
  }, el("b", {}, `Scenario ${scenario.id} · ${scenario.name}`), el("span", {}, scenario.short))));
  $("start").disabled = S.running || S.pending || S.selected == null;
  $("stop").disabled = !S.running;
  $("selection-hint").textContent = S.running
    ? "Simulation running. You can stop it at any time."
    : S.pending ? "Starting simulation…"
      : S.selected == null ? "Select a scenario to configure your run."
        : "Scenario selected. Start when you’re ready.";
}

function selectScenario(scenario) {
  S.selected = scenario.id;
  if (!S.touched) {
    S.speed = scenario.speed ?? S.speed;
    S.workers = scenario.workers ?? S.workers;
  }
  reportControlError("");
  renderControls();
}

async function startRun() {
  const scenario = S.scenarios.find((item) => item.id === S.selected);
  if (!scenario || S.running || S.pending) return;
  S.pending = true;
  reportControlError("");
  renderControls();
  try {
    await api("/api/run", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scenario_id: scenario.id, speed: S.speed, workers: S.workers }),
    });
  } catch (error) {
    S.pending = false;
    reportControlError(`Could not start simulation: ${error.message}`);
    renderControls();
  }
}

$("start").addEventListener("click", startRun);
$("stop").addEventListener("click", async () => {
  try {
    await api("/api/stop", { method: "POST" });
  } catch (error) {
    reportControlError(`Could not stop simulation: ${error.message}`);
  }
});

/* ---------- alarm volume visualization ---------- */
const pulseCount = 52;
const pulseNodes = [];
for (let index = 0; index < pulseCount; index += 1) {
  const pulse = el("i", { class: "alarm-pulse" });
  pulse.style.setProperty("--pulse-height", `${18 + ((index * 37) % 46)}px`);
  pulse.style.setProperty("--pulse-opacity", `${0.3 + ((index * 13) % 60) / 100}`);
  pulse.style.setProperty("--pulse-duration", `${0.55 + ((index * 17) % 90) / 100}s`);
  pulse.style.setProperty("--pulse-delay", `${-((index * 19) % 150) / 100}s`);
  pulseNodes.push(pulse);
}
$("storm-pulses").replaceChildren(...pulseNodes);

function updateStorm() {
  const visual = $("storm-visual");
  const active = S.running;
  visual.dataset.active = String(active);
  visual.dataset.hot = String(M.raw > 100);
  $("stream-status").classList.toggle("active", active);
  $("stream-status").replaceChildren(el("i"), active ? " ALARMS IN MOTION" : M.done ? " RUN COMPLETE" : " STANDING BY");
  $("storm-total").textContent = fmt(M.raw);
  $("storm-caption").textContent = active
    ? `${fmt(M.raw)} events received · ${fmt(Math.max(0, M.raw - M.dup))} unique`
    : M.done ? "Replay complete · diagnosis ready" : "Waiting for alarm data";
}

/* ---------- rendering ---------- */
let pendingRender = false;
const scheduleRender = () => {
  if (!pendingRender) {
    pendingRender = true;
    requestAnimationFrame(() => { pendingRender = false; render(); });
  }
};
const fmt = (number) => (number ?? 0).toLocaleString("en-US");

function funnelRow(cls, label, subtitle, count, maximum) {
  const width = count <= 0 ? 0 : Math.max(2, 100 * Math.log10(1 + count) / Math.log10(1 + Math.max(maximum, 2)));
  return [
    el("div", { class: `lbl ${cls}` }, label, el("small", {}, subtitle)),
    el("div", { class: `bar ${cls}`, "aria-hidden": "true" }, el("i", { style: `width:${width}%` })),
    el("div", { class: `num ${cls}` }, fmt(count)),
  ];
}

function renderPipeline() {
  const threatCount = Math.max(0, M.raw - M.dup - M.noise);
  const receiveState = M.done || (M.started && M.raw >= M.started.alarm_total) ? "done" : M.started ? "active" : "";
  const filterState = M.done ? "done" : M.raw > 0 ? "active" : "";
  const correlateState = M.done ? "done" : threatCount > 0 ? "active" : "";
  const diagnoseState = M.done ? "done" : M.cards.length ? "done" : "";
  document.querySelectorAll(".pipe-step").forEach((step) => {
    step.dataset.state = ({
      ingest: receiveState, filter: filterState, correlate: correlateState, diagnose: diagnoseState,
    })[step.dataset.phase];
  });
}

function render() {
  const unique = Math.max(0, M.raw - M.dup);
  const threats = Math.max(0, unique - M.noise);
  const rows = [
    ...funnelRow("f-raw", "All alarms", "received from the replay", M.raw, M.raw),
    ...funnelRow("f-uniq", "After de-duplication", "repeated events removed", unique, M.raw),
    ...funnelRow("f-threat", "Relevant signals", "noise filtered out", threats, M.raw),
    ...funnelRow("f-inc", "Root causes", "incidents diagnosed", M.incidents, M.raw),
  ];
  $("funnel").replaceChildren(...rows);

  $("collapse").replaceChildren(M.raw
    ? el("span", {}, el("b", {}, fmt(M.raw)), " alarms reduced to ", el("b", {}, fmt(M.incidents)),
      M.incidents === 1 ? " diagnosed root cause" : " diagnosed root causes",
      M.done && M.done.reduction_pct != null ? ` · ${M.done.reduction_pct}% fewer alarm events to investigate` : "")
    : "Your results will appear here as the simulation runs.");

  const lastLatency = M.lat.length ? M.lat[M.lat.length - 1] : null;
  const done = M.done;
  const metric = (label, value) => el("div", { class: "metric" },
    el("div", { class: "v" }, value), el("div", { class: "k" }, label));
  $("metrics").replaceChildren(
    metric("Repeated alarms removed", fmt(M.dup)),
    metric("Classified as noise", fmt(M.noise)),
    metric("Incidents found", fmt(M.incidents)),
    metric("Diagnosis delay", lastLatency == null ? "—" : `${lastLatency.toFixed(1)} ms`),
    metric("Processing rate", done ? `${fmt(Math.round(done.throughput_aps))} /s` : "—"),
    metric("Alarm reduction", done ? `${done.reduction_pct}%` : "—"),
  );
  $("elapsed").textContent = M.started ? `${M.t.toFixed(1)} s elapsed` : "";
  $("result-count").textContent = `${M.incidents} ${M.incidents === 1 ? "incident" : "incidents"}`;
  updateStorm();
  renderPipeline();
  renderCards();
  renderImpact();
  renderVerdict();
}

function renderCards() {
  const box = $("cards");
  if (!M.cards.length) {
    box.replaceChildren(el("div", { class: "empty" },
      el("span", { class: "empty-icon", "aria-hidden": "true" }, "⌁"),
      el("b", {}, M.done ? "No root cause found" : "No diagnosis yet"),
      el("span", {}, M.done
        ? "The system did not identify a fault in this run. For the noise scenario, that is the expected result."
        : "Start a simulation and the root cause will appear here in plain language.")));
    return;
  }
  const existing = new Set([...box.querySelectorAll("[data-id]")].map((node) => node.dataset.id));
  if (box.querySelector(".empty")) box.replaceChildren();
  for (const card of M.cards) {
    if (!existing.has(card.incident_id)) box.append(cardElement(card));
  }
}

function plainExplanation(card) {
  if (card.root === "NMS-CONFIG" || card.mechanism === "common_cause_change") {
    return "Many separate sites raised similar alarms at almost the same time. Since one physical link does not explain that spread, the system traced the shared pattern to a network configuration change.";
  }
  if (card.root.startsWith("FIB-")) {
    return `Several towers downstream of fiber link ${card.root} reported trouble. Because those sites share this link, it is the likely common source—not a separate failure at every tower.`;
  }
  if (card.root.startsWith("PWR-")) {
    return `Several towers connected to power feeder ${card.root} lost service. The feeder itself may not report an alarm during an outage, so the system inferred the likely cause from the affected towers.`;
  }
  if (card.root.startsWith("TWR-")) {
    return `The alarm pattern points to tower ${card.root} as the likely starting point. The other affected signals appear consistent with symptoms around that site.`;
  }
  const layer = (card.root_layer || "network").replace(/_/g, " ");
  return `The affected sites share a dependency on ${card.root}, a ${layer} component. Their symptoms line up with a problem around this component, making it the most likely common cause.`;
}

function cardElement(card) {
  const feedbackStatus = el("span", { class: "muted", "aria-live": "polite" });
  const accept = el("button", { class: "btn", type: "button" }, "Looks right");
  const reject = el("button", { class: "btn", type: "button" }, "Not quite");
  const buttons = [accept, reject];
  const sendFeedback = async (verdict) => {
    buttons.forEach((button) => { button.disabled = true; });
    try {
      await api("/api/feedback", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          incident_id: card.incident_id, verdict, scenario_id: S.current, root: card.root,
        }),
      });
      feedbackStatus.textContent = verdict === "accept" ? "Thanks — marked as helpful." : "Thanks — marked for review.";
      await refreshFeedback();
    } catch (error) {
      buttons.forEach((button) => { button.disabled = false; });
      feedbackStatus.textContent = `Feedback could not be saved: ${error.message}`;
    }
  };
  accept.addEventListener("click", () => sendFeedback("accept"));
  reject.addEventListener("click", () => sendFeedback("reject"));

  const causePath = el("div", { class: "path", "aria-label": "Cause to symptom path" });
  (card.path || []).forEach((node, index) => {
    if (index) causePath.append(el("span", { class: "sep", "aria-hidden": "true" }, "→"));
    causePath.append(el("span", { class: `node${index === 0 ? " cause" : ""}` }, node));
  });
  const score = Math.round((card.confidence || 0) * 100);
  const kind = card.root_kind ? card.root_kind.replace(/_/g, " ") : (card.root_layer || "network component");

  return el("article", { class: "card", "data-id": card.incident_id },
    el("header", {},
      el("span", { class: "root" }, card.root),
      el("span", { class: "chip" }, kind),
      card.synthetic && el("span", { class: "chip syn" }, "simulated"),
      el("span", { class: "result-count mono" }, card.incident_id)),
    el("div", { class: "conf" },
      el("span", {}, `Heuristic ranking score ${score}%`),
      el("span", { class: "track", "aria-hidden": "true" }, el("i", { style: `width:${score}%` })),
      el("span", {}, `${fmt(card.alarm_count)} alarms · ${(card.affected_sites || []).length} sites · ${card.latency_ms} ms to diagnose`)),
    el("p", { class: "plain-language" },
      el("b", {}, "In plain language"),
      plainExplanation(card)),
    el("div", { class: "small muted" }, "Cause → affected network path"),
    causePath,
    el("details", { class: "technical" },
      el("summary", {}, "Show technical explanation"),
      el("p", {}, card.explanation || "No additional explanation was provided.")),
    el("div", { class: "advice" },
      el("b", {}, "Suggested next check · advisory only"),
      card.advisory || "No suggestion available."),
    el("div", { class: "fb" }, accept, reject, feedbackStatus));
}

function renderImpact() {
  const rows = M.cards.flatMap((card) =>
    (card.affected_sites || []).map((site) => ({ ...site, incident: card.incident_id })));
  if (!rows.length) {
    $("impact").replaceChildren(el("div", { class: "empty compact" }, "No affected sites yet."));
    return;
  }
  rows.sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0) || a.site_id.localeCompare(b.site_id));
  const top = rows.slice(0, 8);
  const maximum = Math.max(...top.map((row) => row.priority ?? 0), 1);
  $("impact").replaceChildren(
    el("table", {},
      el("thead", {}, el("tr", {},
        el("th", {}, "Site"), el("th", {}, "Region"), el("th", { class: "n" }, "Subscribers"))),
      el("tbody", {}, top.map((row) => el("tr", {},
        el("td", { class: "mono" }, row.site_id),
        el("td", {}, row.region || "—"),
        el("td", { class: "n" }, row.subscribers == null ? "—"
          : el("span", { title: "Relative impact priority" },
            el("i", { class: "prio", style: `width:${Math.max(3, Math.round(28 * (row.priority ?? 0) / maximum))}px` }),
            fmt(row.subscribers))))))),
    el("p", { class: "small muted" }, `Top ${top.length} of ${fmt(rows.length)} affected sites · bars show relative priority.`));
}

function renderVerdict() {
  const done = M.done;
  const box = $("verdict");
  if (!done) {
    box.replaceChildren(el("span", { class: "muted small" },
      M.started ? "Comparing diagnosis with the expected outcome…" : "Shown after the simulation."));
    return;
  }
  const expected = done.expected_roots;
  const detected = done.detected_roots;
  const expectedText = expected.length ? expected.join(", ") : "No incident expected";
  const detectedText = detected.length ? detected.join(", ") : "No root cause detected";
  box.replaceChildren(
    el("span", { class: `chip ${done.match ? "ok" : "bad"}` }, done.match ? "EXPECTED RESULT" : "REVIEW RESULT"),
    el("table", {},
      el("tbody", {},
        el("tr", {}, el("th", {}, "Expected"), el("td", { class: "mono" }, expectedText)),
        el("tr", {}, el("th", {}, "Found"), el("td", { class: "mono" }, detectedText)))),
  );
}

/* ---------- stream events ---------- */
function onEvent(event) {
  switch (event.type) {
    case "scenario_started":
      resetModel();
      M.started = event;
      S.current = event.scenario_id;
      S.selected = event.scenario_id;
      S.pending = false;
      S.running = true;
      $("state").textContent = "The alarm stream is live.";
      $("hero-subtitle").textContent = `${event.name} · replaying at ${event.speed || "maximum"}× with ${event.workers} processing worker${event.workers === 1 ? "" : "s"}.`;
      $("syn-chip").hidden = !event.synthetic;
      setEngine(event.engine);
      reportControlError("");
      renderControls();
      break;
    case "raw_count":
      M.raw = event.value;
      M.t = event.t;
      $("state").textContent = M.raw > 100 ? "Alarm storm detected — finding the signal." : "Receiving network alarms…";
      $("hero-subtitle").textContent = `${fmt(M.raw)} alarm events received. The pipeline is removing repeats and looking for related symptoms.`;
      M.series.push({ t: event.t, raw: event.value, inc: M.incidents });
      break;
    case "filtered":
      M.dup = event.duplicates;
      M.noise = event.noise;
      break;
    case "incident_count":
      M.incidents = event.value;
      M.series.push({ t: event.t, raw: M.raw, inc: event.value });
      break;
    case "incident_card":
      M.cards.push(event);
      $("state").textContent = "A likely root cause has been identified.";
      $("hero-subtitle").textContent = "The symptoms have been grouped into an incident. Review the plain-language explanation below.";
      break;
    case "latency_ms":
      M.lat.push(event.value);
      break;
    case "scenario_done":
      M.done = event;
      S.running = false;
      S.pending = false;
      M.raw = event.raw;
      M.incidents = event.incidents;
      M.dup = event.duplicates;
      M.noise = event.noise;
      $("state").textContent = event.match ? "Simulation complete — expected cause found." : "Simulation complete — review the result.";
      $("hero-subtitle").textContent = `${event.name} · ${fmt(event.raw)} alarms processed in ${event.runtime_s} seconds.`;
      renderControls();
      break;
    case "error":
      S.running = false;
      S.pending = false;
      $("state").textContent = "Simulation could not complete.";
      $("hero-subtitle").textContent = event.message;
      reportControlError(event.message);
      renderControls();
      break;
    default:
      return;
  }
  scheduleRender();
}

function setEngine(engine) {
  const chip = $("engine-chip");
  const fallback = engine && (engine.pipeline === "stub" || engine.replay === "fallback");
  chip.textContent = fallback ? "STAND-IN ACTIVE" : "REAL PIPELINE CONNECTED";
  chip.className = `chip ${fallback ? "syn" : "ok"}`;
}

let socket;
function connect() {
  socket = new WebSocket(`${location.protocol === "https:" ? "wss://" : "ws://"}${location.host}/ws`);
  socket.onmessage = (message) => {
    try {
      onEvent(JSON.parse(message.data));
    } catch (error) {
      $("hero-subtitle").textContent = `Could not read a live event: ${error.message}`;
    }
  };
  socket.onclose = () => setTimeout(connect, 1200);
  socket.onerror = () => socket.close();
}

async function refreshFeedback() {
  try {
    const feedback = await api("/api/feedback");
    $("fb-count").textContent = feedback.total
      ? `${feedback.total} logged · ${feedback.accept} helpful · ${feedback.reject} needs review`
      : "No feedback logged yet.";
  } catch (error) {
    $("fb-count").textContent = `Feedback unavailable: ${error.message}`;
  }
}

async function initialize() {
  try {
    const [scenarios, state] = await Promise.all([api("/api/scenarios"), api("/api/state")]);
    Object.assign(S, {
      scenarios, speed: state.settings.speed, workers: state.settings.workers,
      running: state.running, valid_speeds: state.valid_speeds, valid_workers: state.valid_workers,
    });
    $("cpu-note").textContent = `Scenario defaults apply until changed. This machine reports ${state.cpu_count || "unknown"} CPU cores.`;
    setEngine(state.engine);
    if (state.running && state.current) {
      S.selected = state.current.scenario_id;
      $("state").textContent = "Rejoining the active simulation…";
      $("hero-subtitle").textContent = "Live updates will appear as the current run progresses.";
    }
    renderControls();
    render();
    refreshFeedback();
    connect();
  } catch (error) {
    $("state").textContent = "Could not connect to the simulation service.";
    $("hero-subtitle").textContent = error.message;
    reportControlError(error.message);
  }
}

initialize();
