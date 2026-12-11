# Integration guide: merging three members' code, and renaming Nidaan to Netwik

This guide is written so you can do the work yourself and understand every step. Each step has **What**, **Why**, **Check** (how you know it worked) and, where it applies, **What went wrong when I did it**. A finished merged copy exists as an *answer key*: try each step first, and only look at the answer key when you are stuck.

(This guide describes the process *before* the rename, so it still uses the old name in its commands. `tools/rename_project.py` skips this file on purpose.)

---

## 0. The mindset

Integration is not "copy files into one folder". It is **finding every place where one person's code makes an assumption about another person's code, and making those assumptions true.**

Four rules that make you reliable:

1. **Baseline first.** Run each piece alone before merging. Then any failure after merging is an *integration* problem, not a bug someone already had.
2. **Merge one seam at a time.** After each change, run the tests and commit. If something breaks you know exactly which change did it.
3. **Green tests do not prove the right code is running.** Prove it directly (Step 6 shows a real example).
4. **Write down decisions.** Whoever owns a thing decides it (Member 2 owns the graph, so everyone uses Member 2's node names).

Tools you need: Python 3.11+, Git, a terminal (on Windows use *Git Bash*, so the commands below work unchanged). Python on Windows may be `py` or `python` instead of `python3`.

---

## 1. Set up version control (10 minutes)

**What**

```bash
mkdir netwik-work && cd netwik-work
unzip ../nidaan-ai-parallel.zip          # Member 3's work -> folder nidaan-ai-parallel/
unzip ../netwik-ai.zip -d m1-ref         # Member 1's work, kept aside as read-only reference
unzip ../nidaan-ai-mem2.zip -d m2-ref    # Member 2's work, kept aside as read-only reference
cd nidaan-ai-parallel
git init -b main
git add -A
git commit -m "Member 3 as delivered"
python3 -m venv .venv && source .venv/bin/activate     # Windows Git Bash: source .venv/Scripts/activate
pip install -r requirements.txt
```

**Why.** Git is your undo button and your lab notebook. With a commit after every step you can always run `git diff` to see what you changed, and `git restore .` to throw away a bad experiment. A virtual environment (`.venv`) keeps this project's libraries separate from everything else on your computer.

**Check.** `git log --oneline` shows one commit. `pip list` shows fastapi and networkx.

---

## 2. Baseline: does each piece work alone?

**What.** Run each member's own tests in their own folder. (After Step 1 your folders look like this: `netwik-work/` contains `nidaan-ai-parallel/` (your working copy), `m1-ref/nidaan-ai-parallel/` and `m2-ref/nidaan-ai-parallel/`.)

```bash
cd ../m1-ref/nidaan-ai-parallel && python3 -m pytest -q      # expect: 29 passed
cd ../../m2-ref/nidaan-ai-parallel && pip install -r requirements-member2.txt && python3 -m pytest -q tests   # expect: 23 passed
cd ../../nidaan-ai-parallel && python3 -m pytest -q          # expect: 43 passed (Member 3)
```

**Why.** If a member's code was already broken, you want to know *now*, and know it is theirs to fix.

**Check.** 29 + 23 + 43 passed, zero failures. If a number differs, stop and find out why before going on.

---

## 3. Find the seams (the most valuable skill in this guide)

A **seam** is any place where two members' code meets. Find them with three questions.

**Q1. Which files exist in more than one zip?** Same filename, different author = a conflict waiting to happen.

```bash
cd ..    # up into netwik-work
diff m1-ref/nidaan-ai-parallel/src/common/schema.py m2-ref/nidaan-ai-parallel/src/common/schema.py | head -40
diff -rq m1-ref/nidaan-ai-parallel nidaan-ai-parallel | grep "differ"
```

**Q2. What does each member import from the others?**

```bash
grep -rn "from src\.\(ingest\|ml\|rca\|simulator\|stubs\|api\)" nidaan-ai-parallel/src | head -30
grep -rn "from src.common.schema import" m1-ref m2-ref nidaan-ai-parallel --include=*.py
```

**Q3. What names and formats do they agree on?** Read the contract (`docs/INTERFACES.md`) and then check the real code, not the contract, because contracts drift.

What I found by asking those questions:

| # | Seam | What was wrong | Who decides |
|---|---|---|---|
| 1 | `src/common/schema.py` | Three different files. Member 3 imported `validate`, which Member 1's file did not have. Member 2 used `ts_seconds`, `LAYER_INDEX`, `validate_alarm`. | Joint: keep ONE file |
| 2 | The dependency graph | Member 3's node names (`SITE-North-000`) did not exist in Member 2's graph (`TWR-BLR-01`). | Member 2 (graph owner) |
| 3 | Replay speed "as fast as possible" | Member 3 used `0`; Member 1's `replay()` rejects 0 and wants `math.inf`. | Member 1 |
| 4 | `from src.ingest import replay` | In Member 1's code `replay` is a *file* (module) that contains a *function* with the same name. | Member 1's layout |
| 5 | Common-cause root name | Contract said `COMMON-CAUSE:CONFIG_MISMATCH`; Member 2's code uses the graph node `NMS-CONFIG`. | Member 2 |
| 6 | Classifier input | Member 2's features depend on the whole batch given to `classify`. | Member 2's design |
| 7 | Missing piece | Member 1 delivered `replay` only. There is no `run_pipeline` yet. | Member 1 (still to do) |

**Why.** Seams are where integration bugs live. A bug inside one member's file is small and local. A mismatch between two members' files can stay invisible until the demo.

---

## 4. Build the merged tree, one member at a time

Work on a branch so `main` stays clean.

```bash
cd nidaan-ai-parallel
git switch -c integrate
M1=../m1-ref/nidaan-ai-parallel
M2=../m2-ref/nidaan-ai-parallel

# --- Member 1: replay, its tests, sample data
mkdir -p src/ingest && cp $M1/src/ingest/*.py src/ingest/
cp $M1/tests/test_replay.py tests/
cp $M1/data/sample_alarms.csv data/ 2>/dev/null || (mkdir -p data && cp $M1/data/sample_alarms.csv data/)
cp $M1/pytest.ini .

# --- Member 2: ml, rca, data scripts, model, tests
cp -r $M2/src/ml $M2/src/rca src/
cp -r $M2/models .
cp $M2/data/*.py $M2/data/DATASETS.md data/
cp $M2/tests/test_*.py tests/
cp $M2/README_MEMBER2.md docs/MEMBER2.md
```

**Why copy and not "overwrite everything"?** Each `cp` line is a deliberate decision about whose file wins. Notice that we did **not** copy anyone's `schema.py` yet. That is Step 5.

**Check.** `git status` lists new folders. Do not run the tests yet; they would fail on the schema, and now you know why.

---

## 5. One schema for everyone

**What.** Start from Member 1's version (it is the strictest: it validates on creation and accepts messy CSV values like `"critical"` for severity). Then add the names the other two members import:

```bash
cp ../m1-ref/nidaan-ai-parallel/src/common/schema.py src/common/schema.py
cat >> src/common/schema.py <<'EOF'


# ---- additions so that all three members' code runs against this ONE file ----
LAYER_INDEX = {name: i for i, name in enumerate(LAYERS)}   # Member 2 (features)
ts_seconds = parse_ts                                       # Member 2's name for parse_ts


def validate(alarm: "Alarm") -> None:                       # Member 3's name
    """Raise ValueError if an alarm breaks the schema (re-runs the checks in __post_init__)."""
    alarm.__post_init__()


validate_alarm = validate                                   # Member 2's name
EOF
python3 -m pytest -q tests/test_replay.py tests/test_features.py tests/test_classifier.py tests/test_data.py tests/test_graph_ranking.py tests/test_pool.py
```

**Why start from the strict one?** A strict version accepts less, so code written against it works against looser versions, but not the other way round. Adding *aliases* (same function, second name) is the cheapest way to satisfy three authors without editing three code bases.

**Check.** `52 passed` (29 from Member 1 + 23 from Member 2), running against the single shared schema. That is real evidence the schemas are compatible.

Commit: `git add -A && git commit -m "Merge Member 1 and 2 code on one shared schema"`

---

## 6. Run your own tests, then prove the right code is running

```bash
python3 -m pytest -q tests/test_simulator.py tests/test_pipeline_integration.py tests/test_api.py
```

Everything passes, but **do not trust it yet**. Ask the app which engine it is using:

```bash
python3 -c "from src.simulator.engine import engine_info; print(engine_info())"
```

**What went wrong when I did it.** It printed `{'replay': 'fallback', ...}`: Member 3's adapter silently ignored Member 1's real replay, and every test still passed, because the fallback behaves the same. The cause is seam 4: `src.ingest.replay` is a *module*, so `getattr(src.ingest, "replay")` finds nothing (or the module), never the function.

**Fix** (`src/simulator/engine.py`): import the module path, then take the function:

```python
fn = getattr(importlib.import_module("src.ingest.replay"), "replay")   # module "src.ingest.replay" -> function "replay"
```

Also fix seam 3 in `src/simulator/runner.py`:

```python
def replay_speed(speed):             # our UI uses 0 for "max"; Member 1's replay wants math.inf
    return math.inf if not speed else float(speed)
# ... pipeline(replay(sc.alarms, replay_speed(speed)), ...)
```

**Why.** This is the most common integration failure in real projects: *fallbacks that hide failures*. Write a test that fails when the fallback is used (see `test_real_member_code_is_wired_in_not_the_fallbacks`).

**Check.** `engine_info()` shows `'replay': 'member1'`.

---

## 7. Put the scenarios on Member 2's graph

**What.** Our scenario configs must target nodes that exist in *Member 2's* graph, with Member 2's ground truth. In `scenarios/scenario_N.json` set:

| Scenario | Fault target | Expected root (Member 2's `scenario_truth.py`) |
|---|---|---|
| 1 Fiber cut | `FIB-BLR-2` | `FIB-BLR-2` |
| 2 Power outage | `PWR-HYD-2` | `PWR-HYD-2` |
| 3 Config push | scattered towers | `NMS-CONFIG` |
| 4 Noise | none | none |
| 5 Concurrent | `FIB-HYD-3` and `PWR-BLR-3` | both |

`src/simulator/topology.py` becomes a thin wrapper around Member 2's `build_demo_topology`, and `src/simulator/injector.py` follows Member 2's alarm conventions (read the docstring at the top of `src/rca/scenario_truth.py`): real faults have severity 4, noise severity 1 to 2, and the alarm's `layer` is the *fault domain*.

**Why.** The graph's owner defines the vocabulary. If every member invented node names we would need translation code forever.

**Add a contract test** so that if Member 2 ever changes their ground truth, *your* tests fail loudly:

```python
def test_expected_roots_match_member2_ground_truth():
    from src.rca.scenario_truth import SCENARIOS
    ours   = {sid: sorted(load_scenario(sid).expected_roots) for sid in IDS}
    theirs = {i + 1: sorted(v["roots"]) for i, v in enumerate(SCENARIOS.values())}
    assert ours == theirs
```

---

## 8. Make the pipeline call Member 2's real functions

In the stand-in pipeline (`src/stubs/pipeline.py`) replace the fake classifier and ranker with:

```python
from src.ml.classifier import classify, init_worker
from src.rca.ranking import rank_root_causes
```

Two design points, each learned the hard way:

**(a) Send whole batches to the pool, never slices of a batch.** Member 2's features (`type_freq`, `burst_size`, `sites_affected`) are computed from the batch they are given. If you cut one batch into "one slice per worker", the features change and the answers then depend on how many workers you chose. Instead: one *whole batch* per task, with batch boundaries that do not depend on the worker count. Then serial and parallel give identical results (we test this).

**(b) The classifier's default cut-off (0.5) let a few noise alarms through.** In scenario 4 a few dozen severity-2 alarms scored 0.50 to 0.56 inside a dense burst. Real fault alarms scored at least 0.67. So the pipeline uses `p_threat >= 0.6`.

> **Honesty point.** I chose 0.6 by looking at these same demo scenarios, so it is optimistic. The proper fix is for Member 2 to tune the threshold on held-out data and report it. Say this in your report.

**Check.** All five scenarios give `match: True`:

```bash
python3 - <<'EOF'
from src.simulator.runner import run_scenario
for sid in range(1, 6):
    s = run_scenario(sid, 0, 1, lambda e: None)
    print(sid, s["match"], s["raw"], "->", s["incidents"], s["detected_roots"])
EOF
```

Expected: 242→1, 90→1, 50→1, 3913→0, 24212→2.

---

## 9. Prove parallel equals serial

```python
# save as check_parallel.py and run: python3 check_parallel.py
from src.simulator.runner import run_scenario
if __name__ == "__main__":            # REQUIRED: worker processes re-import this file (see note below)
    results = []
    for workers in (1, 2, 4):
        s = run_scenario(5, 0, workers, lambda e: None)
        results.append((s["raw"], s["duplicates"], s["noise"], s["incidents"], tuple(sorted(s["detected_roots"]))))
        print(workers, results[-1], s["runtime_s"], "s")
    assert len(set(results)) == 1, "parallel result differs from serial!"
    print("serial == parallel")
```

**Why.** A parallel program that is fast but gives different answers is wrong. This check is the foundation for every speedup claim.

**Note on `if __name__ == "__main__"`.** On Windows and macOS, Python starts worker processes with *spawn*: each worker imports your script again from the top. Without the guard each worker would try to start more workers. If you ever see `RuntimeError: ... start a new process before the current process has finished its bootstrapping phase`, this is why.

**Timing honesty.** If your computer has 1 or 2 cores you will not see a speedup, and on small inputs the parallel run can be *slower* because starting processes costs time. That is expected, and it is exactly what Amdahl's law and the crossover point in your report are about. Check `python3 -c "import os; print(os.cpu_count())"`.

Commit your work.

---

## 10. Rename Nidaan to Netwik

**What** (always look before you change):

```bash
python3 tools/rename_project.py . --dry-run     # prints what WOULD change; changes nothing
python3 tools/rename_project.py .               # now do it
grep -rIn -i nidaan . --exclude-dir=.git --exclude-dir=.venv --exclude-dir=vendor | grep -v INTEGRATION_GUIDE | grep -v rename_project
```

The last command should print nothing: no remaining old name.

Then the things a script cannot do from inside the folder:

```bash
cd ..
mv nidaan-ai-parallel netwik-ai-parallel        # the top folder itself
cd netwik-ai-parallel
git add -A && git commit -m "Rename project Nidaan -> Netwik"
python3 -m pytest -q                            # prove nothing broke
```

What the rename touches, and why it matters:

* **Titles and docs** (README, dashboard pages): what people see.
* **Environment variables**: `NIDAAN_MODEL_PATH`, `NIDAAN_REQUIRE_MODEL`, `NIDAAN_LOG_DIR` become `NETWIK_...`. If you have set any in your shell or in Docker, update those too, otherwise the code will silently use defaults.
* **The binary model file is not edited.** A text replace would corrupt it. The script skips anything that is not readable text.
* **GitHub:** also rename the repository in *Settings → General → Repository name*, then update your remote: `git remote set-url origin <new url>`. GitHub redirects the old URL for a while, but update it anyway.
* **Your presentation, report and the PDF work plan** still say Nidaan. Edit them by hand.

**Why a script instead of find-and-replace in an editor?** It is repeatable (run it again on a teammate's branch), it has a safety preview (`--dry-run`), it handles capitalisations (`Nidaan`, `nidaan`, `NIDAAN`) consistently, and it leaves binary files alone.

---

## 11. Run it and look at it yourself

```bash
python3 -m uvicorn src.api.main:app --port 8000
```

Open http://localhost:8000 and check, in order:

1. The badge says *Stand-in pipeline (Member 1's parallel engine not connected)*. That is true and expected.
2. Click Scenario 1. You see 242 raw alarms fall through the funnel to 1 incident rooted at `FIB-BLR-2`, a "Match" verdict, and sites ranked by subscribers.
3. Scenario 2 finds `PWR-HYD-2` even though that feeder raised no alarm. The engine inferred it from the towers' symptoms.
4. Scenario 4 ends with 0 incidents (that is the *correct* answer).
5. Scenario 5 at 100x finds both faults.
6. Click Accept on a card, then look at `logs/feedback.jsonl`. One line was added. Nothing else happened.
7. Open http://localhost:8000/benchmark.

**Docker** (not tested by me; I had no Docker in my sandbox):

```bash
docker compose up --build
```

If the build fails, read the *first* error line, not the last. Likely causes: the `scikit-learn==1.9.1` pin (it is pinned on purpose, because the model file is a pickle made with that version), or Docker not running.

---

## 12. What is still not done (be honest in your report)

| Item | Owner | Status |
|---|---|---|
| `src/pipeline/__init__.py` with `run_pipeline` (the real **parallel** engine: sharding by site hash, worker pool, serial baseline) | **Member 1** | **Not delivered.** This is the heart of the parallel programming marks. The stand-in is *not* a substitute. |
| `benchmarks/results/benchmark.csv`, plots, Amdahl and crossover write-up | Member 1 | Not delivered |
| Tune the threat threshold on held-out data | Member 2 | Open (see Step 8b) |
| Real BGL and Huawei data downloaded, cleaned and tested | Member 2 | Their README says these were **not** run; the model is trained on synthetic data only |
| Run benchmarks on a machine with many cores | whoever has one | Not done: my sandbox had 1 core |
| Screenshots, final slides | Member 3 | Not done |
| Docker build, Python 3.11 run, real-browser check | you | I could not run these |

Member 1 needs to know the exact contract: `run_pipeline(source, workers, emit, topology_cfg, stop=None)` returning the dict in `docs/INTERFACES.md`, emitting the JSON events listed there. Once `src/pipeline/__init__.py` exists, `engine.py` picks it up automatically and the badge turns green.

---

## 13. Habits that make you a confident developer

**Reading an error.** Read the *last* line first (what went wrong), then walk up the traceback to the first line that is in *your* code (where). Do not skim.

**Shrink the problem.** When something fails, make the smallest possible reproduction: one function, one input, in a 5-line script. Half of all bugs reveal themselves while you are shrinking them.

**Useful commands**

```bash
python3 -m pytest -x -q                 # stop at the first failure
python3 -m pytest -q -k "storm"         # run only tests whose name contains "storm"
python3 -m pytest tests/test_api.py::test_validation -x   # one test
git diff                                # what did I change since the last commit?
git restore path/to/file                # throw away my edits to one file
grep -rn "name_i_am_looking_for" src    # find where something is defined or used
python3 -c "import x; print(x.__file__)"   # which copy of a module am I really importing?
```

**Print, then read.** `print(type(x), x)` beats guessing. For deeper cases, put `breakpoint()` on a line and run: you get an interactive prompt (`p variable`, `n` next line, `c` continue).

**Test the test.** After you write a test, break the code on purpose and check the test fails. A test that cannot fail proves nothing (Step 6's story).

**Separate "my code is wrong" from "my check is wrong".** I once tested whether a library version existed for Python 3.11, got "not found", and almost changed the pin. The real problem was my check used an outdated platform flag. When a result surprises you, test the tester.

**Exercises (do these without AI)**

1. Add a sixth scenario: a fibre cut on `FIB-HYD-1` (it should cover all three segments' towers). Predict the expected root *before* you run it.
2. Change `window_gap` in `src/stubs/pipeline.py` from 8 to 1. Which scenario breaks and why? Explain it in two sentences.
3. Write a test that proves a worker count of 8 gives the same answer as 1 for scenario 2.
4. Make `/api/state` also return the model's `kind` (`random_forest` or `rule_baseline`). Find the right file with `grep`.
5. Read `src/ml/features.py` and explain, on paper, why `burst_size` depends on the batch passed in.

**Where to learn more (official docs, free):** Python `multiprocessing` and `concurrent.futures`; Pro Git (git-scm.com/book); pytest "Getting started"; FastAPI tutorial; Real Python's articles on virtual environments and imports.
