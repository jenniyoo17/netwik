# Live demo script (about 8 minutes)

Before you start: `docker compose up --build`, open http://localhost:8000, and check that the badge says **Real pipeline connected**. Do one full dry run the day before.

## 1. Scope (30 s)
Say: "This project covers alarm intake, processing and root cause. We replay recorded and synthetic alarms as a live stream. It is a replay, not a live operator network, and everything it suggests is advisory only." Point at the scope notice at the top of the page.

## 2. Scenario 1: fiber cut storm (1 min)
Select **Scenario 1**, then click **Start simulation**. Watch the alarm-volume animation and live reduction counters update. When analysis finishes, show the single incident and its plain-language explanation, then expand the technical explanation if useful. Point at the expected-result check. Click **Looks right** to show that feedback is logged and nothing else happens.

## 3. Scenarios 2, 3 and 4 (2 min)
* **2, tower power outage:** root is the power cluster; radio alarms are symptoms.
* **3, bad config push:** no physical node failed, so the root is `NMS-CONFIG`, the configuration-push node. Say why that matters: nobody should drive to a site.
* **4, noise and flapping:** thousands of alarms, zero incidents. Point at the duplicate and noise counters, then show that no root cause was reported.

## 4. Scenario 5 and the speedup (3 min)
Select **100×** and **1** worker, choose **Scenario 5**, click **Start simulation**, and note the runtime. Repeat with **8** workers. Then open **Performance** and show the speedup, efficiency, throughput and latency charts. Say the speedup is below linear and explain overhead and Amdahl's law. Show the input-size sweep and name the crossover point.

For a larger computed test, use **Held-out evaluation** on the Performance page. Select an unrun dataset and worker count. The page runs a serial baseline and the selected-worker pipeline on the same million-alarm synthetic stream, then reports classifier metrics and root-cause exact match. State clearly that the holdouts are synthetic and do not establish accuracy on real telecom data. See [HELDOUT_EVALUATION.md](HELDOUT_EVALUATION.md).

## 5. Honest close (1 min)
Show the results table. State what was measured, the core count of the demo machine, and the limits: public data replayed, BGL is supercomputer data not telecom, injected data is synthetic, and 90% reduction / 85% accuracy are goals, not claims.

## Reference counts (deterministic scenario inputs)

| Scenario | Raw alarms | Incidents | Expected root |
|---|---|---|---|
| 1 Fiber cut | 242 | 1 | FIB-BLR-2 |
| 2 Power outage | 90 | 1 | PWR-HYD-2 (silent: inferred from symptoms) |
| 3 Config push | 50 | 1 | NMS-CONFIG |
| 4 Noise | 3,913 | 0 | none |
| 5 Concurrent + burst | 24,212 | 2 | FIB-HYD-3 and PWR-BLR-3 |

Always read the numbers off the screen. Member 1's final engine may remove a different number of duplicates.

## If something goes wrong
* **Run stuck:** click **Stop run**, then start again.
* **Page blank after restart:** reload; the WebSocket reconnects by itself.
* **No speedup visible:** check the CPU note on the Benchmarks page; workers beyond the core count cannot help.
* **Offline venue:** all fonts and Chart.js are bundled, no internet needed.
