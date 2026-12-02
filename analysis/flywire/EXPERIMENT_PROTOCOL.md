# Phase 5.13C comparative simulation protocol

**Status.** Prepared for review on 2026-12-02. Formal execution requires explicit approval. Phase 5.13B frozen inputs start at `c22ccdc8419e6f8656dec6a680b59fa5c6e118e8`. Use the existing runtime export and [circuit policy](RUNTIME.md), scenario files, controller parameters, MQTT revision 10 and edge safety logic.

## Navigation

Compare the hybrid with the baseline and designed SNN separately in each existing scenario. Each cell contains three blocks of 50 trials, for 150 per controller and scenario and 1,350 total. Blocks preserve the historical 50-trial batch scale and sample new environmental realizations. The earlier seeds 1, 2 and 3 specify overlapping consecutive historical batches, so those ranges are not used here.

| Scenario | Duration after boot | Inclusive simulator seed blocks |
| --- | ---: | --- |
| default | 60 s | 10000–10049, 10100–10149, 10200–10249 |
| obstacles | 90 s | 11000–11049, 11100–11149, 11200–11249 |
| two_sources | 90 s | 12000–12049, 12100–12149, 12200–12249 |

At zero-based scenario `s`, block `b` and within-block index `i`, start at position `i % len(start_positions)` and use brain seed `500000 + 1000*s + 50*b + i`. Each triplet uses the same starts and simulator and brain seeds. Within triplets rotate baseline, designed and hybrid by `(s+b+i) % 3`. Each distinct environmental seed spawns eight local simulator RNG streams. Brain and robot start fresh on each trial. Persistence, automatic sleep and the brain logger are disabled. Navigation retains the shipped hunger settings.

The primary endpoint is reaching a source as defined by the scenario. Estimate hybrid-minus-comparator absolute arrival risk differences from paired binary outcomes and use the two-sided exact McNemar test on discordant pairs. Secondary outcomes include path length, collisions, escapes and time. Success-only time describes a selected subset whose composition can differ by controller. Also report capped time, assigning the full scenario duration to non-arrivals. The existing CSV also retains fallback duration, threats and minimum distance. [McNemar](https://doi.org/10.1007/BF02295996)

## Associative learning

Use the existing awake learning scenario with 8 pre-test, 15 training and 8 post-test trials, a 60 s trial limit after boot and 0.15 m arrival radius. Training starts near the lit source in all arms. A lit arrival delivers immediate punishment (−1), reward (+1) or no reinforcement (control). Reinforced trials retain the existing 2 s hold. Tests are unreinforced. Hunger is held at zero as in the historical awake protocol. Each independent agent starts with naive weights and keeps its weights across the 31 robot boots. Persistence and automatic sleep are disabled. Each circuit has 30 agents per arm, giving 180 agents and 5,580 trials. Thirty retains 15 matched indices per lamp side while bounding the more expensive agent-level study. Both sample sizes are fixed design choices. There is no model-based power or equivalence claim.

For agent index `k=0…29` and within-agent trial `j=1…31`, use simulator seed `200000+1000*k+j` and brain seed `600000+k`. Mirror the entire arena at odd indices. Rotate the ordered six arms left by `(k // 2 + 3*(k % 2)) % 6`, starting with designed punishment, hybrid punishment, designed reward, hybrid reward, designed control and hybrid control. Each arm occupies each execution position five times overall and two or three times per lamp side. The manifest enumerates every unit and its exact order.

Preference index (PI) is `(lit-dark)/(lit+dark)` among arrivals. If no source is approached in either test phase, that agent's corresponding PI and change remain undefined. The primary learning contrast per matched index is `(ΔPI_hybrid,punish − ΔPI_hybrid,control) − (ΔPI_designed,punish − ΔPI_designed,control)`. Estimate its mean and test the signs of complete contrasts with a two-sided exact sign test. Individual trials are repeated observations within an agent. Report missing PI, lit and dark rates, overall approach and non-arrival using all technically valid agents. A fall in lit approaches alongside a fall in overall approach warrants a different interpretation from redistribution toward the dark cue. Reward contrasts, secondary behavioral measures and weight changes are exploratory.

For primary effect sizes, use marginal 95% percentile intervals from 10,000 paired bootstrap draws, stratified by navigation block or lamp side, with analysis seed 51303. Use Holm adjustment across the six navigation tests and one punishment test, at familywise alpha 0.05. Exclude only unavailable pairs or quadruples from their matched contrasts and report denominators. Track behavioral non-arrivals separately from infrastructure-invalid attempts. Statistical non-significance does not establish equivalence. [Efron](https://doi.org/10.1214/aos/1176344552), [Holm](https://www.ime.usp.br/~abe/lista/pdf4R8xPVzCnX.pdf#page=2)

The hybrid has 681 punishment-associated plastic edges and one reward-associated edge. Use the exact local raw weights at initialization and phase boundaries, indexed by runtime projection and dopamine gate/compartment. Record the number of targeted edges changed and summed train and post changes from pre, with agent-level summaries. A null reward observation could reflect the single eligible link, restricted MBON readout or a behavioral ceiling. Engineered sensory, light, steering and motor interfaces, approximate dopamine gates and normalized anatomical budgets limit anatomical attribution and biological generalization.

## Reliability, reproducibility and execution

Run awake lockstep with the existing 2,000 ms wait on an exclusive local broker. Flag any lockstep timeout, free-run entry, stale/unmatched reply, message loss, disconnect, stopped brain worker, unexpected sleep, reinforcement-delivery mismatch or incomplete output as infrastructure-invalid. The brain uses the production worker and MQTT client in-process, allowing direct read-only weights. Preserve per-attempt evidence. Retry at most once with the exact same identity and seeds, restarting a whole agent if any of its trials failed. The runner skips verified complete units on resume. Known invalid attempts exhaust that unit at two. Unexpected exceptions record the partial attempt and stop the run for diagnosis. Formal analysis waits until all planned units have completed or exhausted their attempts. Behavioral non-arrivals remain in the dataset and do not trigger retries. No interim or performance-based stopping. Any approved post-launch input or methodology change requires a new experiment version.

`manifest.json` records the clean source commit, effective configurations and seed overrides, runtime circuit and policy hashes, FlyWire structural-export manifest hash, scenario hashes, versions and all identities. Under `units/<id>/attempt-NN/`, expect `trials.csv`, `reliability.jsonl`, a learning-only `weights.json` and an atomic `result.json` with file hashes or an invalid reason. Interrupted attempts may contain partial files. Formal analysis writes `analysis.json`. All outputs live under ignored `.local/experiments/`. Commissioning uses a separate directory and cannot feed formal analysis.

Start `infra\start-broker.cmd local` in a separate shell on an idle broker. From the repository root in PowerShell, use the existing brain environment. Run the last two commands only after review and explicit approval.

```powershell
New-Item -ItemType Directory -Force .tmp | Out-Null
$env:TEMP = $env:TMP = (Resolve-Path .tmp).Path
$env:MQTT_HOST = '127.0.0.1'
$flywireOut = '.local/experiments/flywire-513c-v1'
.\brain\.venv\Scripts\python.exe -B sim/tools/compare_flywire.py plan --out $flywireOut
.\brain\.venv\Scripts\python.exe -B sim/tools/compare_flywire.py run --approved --out $flywireOut
.\brain\.venv\Scripts\python.exe -B sim/tools/compare_flywire.py analyze --out $flywireOut
```
