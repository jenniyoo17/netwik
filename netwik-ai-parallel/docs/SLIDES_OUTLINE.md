# Presentation outline (10 slides)

1. **Problem:** one failure produces hundreds of alarms; operators drown in symptoms.
2. **Scope:** intake, processing, root cause only; replay of public and synthetic data, said openly.
3. **Pipeline:** replay -> partition -> window and dedup -> classify -> incidents -> root cause -> dashboard (use the diagram in README).
4. **Where parallelism is used:** the four stages and the strategy for each (table from the work plan).
5. **Data:** Huawei alarms, Loghub BGL (labelled supercomputer data), synthetic injector (tagged `synthetic=True`).
6. **Demo scenarios:** the five scenarios with expected root causes.
7. **Live demo:** screenshots as backup (collapse funnel, incident card, expected vs detected).
8. **Parallel results:** speedup, efficiency, throughput, latency charts from Member 1's CSV; crossover point.
9. **Why not linear:** overhead, serial fraction, Amdahl's law, core count of the test machine.
10. **Limits and next steps:** replay not live data, targets are goals, advisory only; what would be needed for a real operator network.

Speaker split suggestion: Member 1 slides 3, 4, 8, 9; Member 2 slides 5 and the classifier/RCA metrics; Member 3 slides 1, 2, 6, 7, 10.
