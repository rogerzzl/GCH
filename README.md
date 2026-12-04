# GCH calibration experiments: code and data

This archive accompanies the manuscript *Auditable Calibration Experiments for Geoscientific Models With Language Model Agents* by Zhanliang Zhu, Yichen Zhao, Ziwei Li, Liujun Zhu, Yuchen Liu, Junliang Jin and Jianyun Zhang, submitted to *Geophysical Research Letters*.

The general calibration harness (GCH) separates two steps of model calibration. Language-model agents translate a calibration task into a calibration specification (parameter domains and transformations, constraints, observation mappings, objectives and search settings), together with a model-specific runner when one is needed. GCH checks the specification against two declarations that the engine also reads, a model graph and a validation convention, and executes it with established numerical optimizers. GCH builds on the Knowledge Infrastructure for Scientific Simulation (KISS; Li et al., 2026, https://doi.org/10.48550/arXiv.2605.17856).

The archive contains the GCH calibration engine; the specifications, runners, declarations and numerical records of the four experiments analysed in the main text; scripts that recompute the main-text statistics from those records; and the scripts and source data of Figures 2–4.

## Contents

```
GCH_calibration_archive/
├── framework/
│   ├── calibration_kit/          GCH engine: specification loading and checks, objectives, optimizer
│   │                             backends (SPOTPY, pymoo), hold-out assessment, front-member selection, tests
│   ├── ki_tools_common/          metric implementations used by the runners (NSE, KGE, PBIAS, RMSE, r)
│   └── validation_convention.py  reader for validation conventions
├── experiments/
│   ├── 1_six_families/                 Section 2.2, Table 1, Figure 2
│   ├── 2_fsm2_knowledge_repair/        Section 2.3, Figure 3
│   ├── 3_vic_paired_search/            Section 2.4, Figure 4a
│   └── 4_gr4j_repeated_formulations/   Section 2.4, Figure 4b
├── figures/                      scripts, source data and rebuilt Figures 2–4
├── requirements.txt
├── LICENSE                       MIT licence for the code
└── SHA256SUMS.txt                checksums of all files
```

## Experiments

### 1_six_families: WOFOST, HBV, SUMMA, VIC, MODFLOW 6 and CRHM

Each model folder follows the layout that the engine reads:

- `ki/calibration.yaml`: calibration specification prepared by the agent.
- `ki/dag.yaml`: model graph (parameters, units, outputs, compatible observations and permitted metrics).
- `ki/docs/validation_convention.yaml`: validation convention (assessment criteria and their sources).
- `ki/tools/calib_run.py`: runner that evaluates one parameter vector.
- `records/eval_metrics_cache_*.jsonl`: every evaluated parameter vector with its metrics and scoring period.
- `records/rerun_conv_report.json`: the reported search, with the final Pareto front, the selected member, the validation assessment of each component and the default-parameter baseline.
- `records/rerun.log`: console output of the reported search.

`run_six_family_search.py` is the driver of the six searches (NSGA-II, seed 0, budget declared in each specification). `summarize_components.py` lists the 23 variable–metric components and their acceptance (16 accepted; all components accepted only for MODFLOW 6).

### 2_fsm2_knowledge_repair: FSM2 at Mt Rose

- `specifications/`: the 15 agent-written specifications. K1–K5 were prepared with structured knowledge, R1–R5 with raw model documentation and M1–M5 with the model name and a common task schema.
- `first_pass_validity.json`: first-pass checks of each specification, including the problems that stopped a specification before search.
- `runs/<run>/`: the 21 original and repaired searches. Each folder holds the executed specification (`contract_executed.yaml`), the proposals (`PROPOSALS.jsonl`), the evaluated metrics (`eval_metrics_cache_*.jsonl`), the selected parameters and their calibration and validation metrics. The suffix `_r4target` marks the target repair (output name SWE to snw) and `_r4units` the unit repair (timescales from hours to seconds).
- `code/`: the prescribed repair rules (`repair_rules.py`, constants in `confirm_common.py`) and the FSM2 parameter definitions (`fsm2_canon.py`).
- `runner/calib_run.py`: the common runner used by all searches.
- `reference_defaults/metrics_holdout.json`: validation metrics of the compiled default parameters.
- `campaign_manifest_excerpt.json`: repair whitelist declared before the agent sessions.

`summarize_fsm2.py` reports first-pass execution (5/5 K, 3/5 R, 0/5 M), the detected errors, validation NSE of the structured-knowledge specifications and validation NSE before and after the eight unit repairs.

### 3_vic_paired_search: fixed DDS versus a continuing agent, VIC at Tangnaihai

- `specification/`: the fixed six-parameter formulation used by both arms.
- `campaign_manifest_excerpt.json`: the design declared before the first block (statistic, non-inferiority margin, checkpoints, restart rule).
- `attempts/attempt_<UTC time>_<arm>_rep<block>_p<process>/`: `ao` is the fixed DDS arm and `il` the continuing agent. `trace.jsonl` lists every calibration evaluation (parameters and metrics) and `summary.json` gives the validation result of the calibration-selected vector, the checkpoint values and, for the agent arm, the numbers of language-model calls and rejected proposals. `design.json` in the fixed-DDS folders holds the five initial vectors shared by both arms of a block. The ten interrupted agent attempts contain only `CRASH.json` and are excluded from the analysis.
- `analysis_paired_blocks.json`: output of the original paired-block analysis.
- `code/`: DDS arm, objective, initial design, search domain and runner call.

`paired_statistics.py` recomputes the median paired validation-NSE difference (−0.003; 95% block-bootstrap interval −0.007 to 0.002), the checkpoint comparison at 30, 60, 100 and 150 evaluations, the number of agent calls per block and the excluded evaluations of the interrupted attempts.

### 4_gr4j_repeated_formulations: GR4J at catchment L0123001

- `specifications/` and `specifications_executed/`: the five agent-written formulations (C1–C5) and the versions executed by the engine.
- `panel_manifest.json`: the 21-search design declared in advance, including the six matched NSE repeats of the two KGE formulations.
- `declarations/dag.yaml`: GR4J model graph.
- `runner/`: runner (`calib_run.py`) and airGR wrapper (`run_gr4j.py`).
- `runs/<run>/`: selected parameters, metrics over 1990–1999 and the engine report of each search.

`endpoint_statistics.py` recomputes the NSE range of the 15 NSE-objective endpoints (9.22 × 10⁻⁴), the largest range across seeds of one formulation (2.29 × 10⁻⁴) and the effect of replacing KGE with NSE.

## Rebuilding the figures

```
pip install -r requirements.txt
python figures/make_all_figures.py
```

Each figure is written to `figures/Figure_<n>/output/`. Figure 2 checks every plotted component against `experiments/1_six_families/*/records/rerun_conv_report.json`. Figure 4a recomputes the median paired difference and its block-bootstrap interval and checks them against the published values. On the system used for the manuscript the scripts reproduce the published PNG files exactly; other systems may render fonts differently. Figure 1 is a schematic and has no source data.

## Running the engine and the scripts

The engine needs Python 3.10 or later with NumPy, PyYAML, SPOTPY (DDS, SCE-UA) and pymoo (NSGA-II). The tests use synthetic objectives and need no model:

```
cd framework
python -m pytest calibration_kit
```

On Windows, set `PYTHONUTF8=1` before running the tests and the experiment scripts, because some modules read files with the platform default encoding.

Repeating a calibration requires the model software, the input data and the computing environment of the original study. Runners and records refer to that environment through placeholders that replace the original absolute paths: `<model_server>` (model installations and prepared inputs), `<data_store>` (observation and forcing archives), `<study_workspace>` (working directories of the reported runs), `<toolkit>` (the knowledge-infrastructure toolkit), `<home>` (user directories) and `<sandbox>` (the read-only folder seen by the agents in the FSM2 sessions). These must be mapped to local copies.

## Model software and data sources

Observations, forcing data, model input files and executables come from third parties and are not redistributed here.

| Case | Model | Observations | Forcing and other inputs |
|---|---|---|---|
| WOFOST, Kellogg Biological Station | PCSE 6.0.12 (WOFOST 7.2) | KBS LTER maize grain yield and aboveground biomass (publication use requires permission from KBS LTER) | NASA POWER weather; HWSD v1.2 soil |
| HBV, Moyie River | HBV-bmi 1.5.2 | HYDAT station 08NH120 (Environment and Climate Change Canada); CanSWE station BCE-2C10P | NASA POWER meteorology |
| SUMMA, Moyie River | SUMMA | as for HBV | NASA POWER meteorology |
| VIC, Xixian | VIC 5.1.0 with Lohmann routing | Discharge at CNGF station 50225601 (Chinese hydrological yearbook data, not redistributable); GLEAM v4.2a monthly evaporation | China Meteorological Forcing Dataset (CMFD) |
| MODFLOW 6, Sagehen Creek | MODFLOW 6 with the Sagehen example model; flopy 3.10.0 | USGS NWIS daily discharge, station 10343500 | Sagehen example model inputs |
| CRHM, Blue River | CRHM 1.3.5 | HYDAT station 08LB038; CanSWE station BCE-1E02P | NASA POWER meteorology |
| FSM2, Mt Rose | FSM2 | SNOTEL station 652 snow water equivalent (USDA NRCS) | SNOTEL meteorology at Mt Rose |
| VIC, Tangnaihai | VIC 5.1.0 with Lohmann routing | Discharge at Tangnaihai (Chinese hydrological yearbook data, not redistributable) | CMFD |
| GR4J, catchment L0123001 | airGR 1.7.8 (R) | Example data set L0123001 distributed with airGR | same data set |

## Scope and editing notes

- The archive covers the analyses of the main text. Inputs and transcripts of the language-model sessions are not included; the archive contains the specifications and runners that the agents produced and the numerical records of their execution.
- Absolute paths of the original computing environment were replaced by the placeholders listed above. Development comments naming review tools and fields describing the language-model sessions were removed; the FSM2 and VIC manifests are excerpts, and the VIC agent summaries keep counts of calls and proposals. For the Xixian VIC case, per-period sums, minima, maxima and means of the restricted discharge record were removed from the records, the specification and the runner. All other numerical values are unchanged. SHA-256 values recorded inside the files refer to the original versions and do not match edited files; `SHA256SUMS.txt` lists the checksums of the files as archived.

## Licence

Code (`framework/`, runners, scripts and figure builders) is released under the MIT licence (`LICENSE`). Specifications, declarations, records, source data and documentation are released under the Creative Commons Attribution 4.0 International licence (CC BY 4.0).

## Citation

Please cite the manuscript and this archive (DOI shown on its Zenodo record):

Zhu, Z., Zhao, Y., Li, Z., Zhu, L., Liu, Y., Jin, J., & Zhang, J. (2026). Auditable calibration experiments for geoscientific models with language model agents. Submitted to *Geophysical Research Letters*.
