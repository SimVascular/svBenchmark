# Generate a solver comparison report

`compare_report.py` writes one Markdown report for an ordered set of cases.
It invokes the neighboring [history](../compare_histor/) and
[nodal](../compare_nodes/) tools using the same Python interpreter. It does
not require the benchmark harness or a solver installation.

## Quick start: Coarctation

[`runs.example.json`](runs.example.json) is ready for the #844 comparison
directory containing `main-6f2675b3/` and `coarctation-candidate/`. It compares
the two `96-procs` outputs through step 1000. For another run pair, adjust
the two run and output paths and the expected final step.

On Sherlock, run the report in a
[scheduled compute shell](https://www.sherlock.stanford.edu/docs/user-guide/running-jobs/#interactive-jobs)
(for example, `sh_dev`), not on a login node. Reading the VTU snapshots can
exceed login-node resource limits. If the comparator is killed by `SIGKILL`,
check where it ran and the job's memory limits; the signal alone does not
identify the cause.

From the svBenchmark clone, set `comparison_run` to that directory and use
the existing Python 3.12 environment for `compare_nodes.py`:

```sh
comparison_run=/path/to/comparison-run
cp -n tools/compare_report/runs.example.json "$comparison_run/runs.json"
.venv/bin/python tools/compare_report/compare_report.py "$comparison_run"
```

The copy does not replace an existing `runs.json`; the report uses whatever
manifest is in the comparison directory. Look for `report.md` next to it.
No activation or reinstall is needed if the environment already works for
`compare_nodes.py`. To set it up for the first time:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r tools/compare_report/requirements.txt
```

The requirements file reuses the nodal comparator's pinned dependencies.
Use the same environment to run the report tests.

## Manifest paths

Each `output_dir` must point directly to the directory containing `histor.dat`
and the saved VTUs. Use a separate output directory for each run attempt.
Absolute paths work everywhere. Relative paths are resolved as follows:

| Key | Relative to |
| --- | --- |
| `run_dir` | Directory containing `runs.json` |
| `output_dir`, `slurm_log` | That run's `run_dir` |
| `performance_summary` | That run's `output_dir` |

List cases in the order you want them to appear. The report generator
validates `runs.json` before it starts any comparisons.

## Optional settings

**Choose the run attempt.** Inside either `baseline` or `candidate`, set
`slurm_log` or `performance_summary` to select a specific file. When omitted,
the script uses a file only if there is exactly one matching `slurm-*.out`
in the run directory or `performance_summary_*.txt` in its output directory,
respectively. Set `scheduler_state` and optionally `scheduler_reason` to record
Slurm's state for the selected attempt. The script does not query Slurm.

**Change the comparison.** Add these options inside a case, alongside
`baseline` and `candidate`. With no overrides, both tools compare exactly.

| To do this | Add this to the case |
| --- | --- |
| Match `flow_*.vtu` instead of `result_*.vtu` in both runs | `"prefix": "flow"` |
| Allow printed residual differences in strict history mode | `"history": {"atol": 1e-8, "rtol": 1e-6}` |
| Compare per-step iteration totals instead of individual history rows | `"history": {"step_summary": true, "nonlinear_count_atol": 1, "linear_total_atol": 2}` |
| Allow an absolute difference for the VTU `Pressure` field | `"nodes": {"field_atol": {"Pressure": 0.001}}` |

Both history modes read the full histories and check steps 1 through
`expected_final_step`. Do not mix strict-mode history tolerances (`atol`,
`rtol`, or `db_atol`) with `step_summary: true`.

## Output

`report.md` starts with a link to the report generator on GitHub and its full
Git commit when the script matches the tracked file at `HEAD`. If the commit
cannot be verified, the report links to the repository and records a SHA-256
fingerprint of the script instead. Git is not required to run the report.
The UTC timestamp records when the report was written, not when the
simulations ran.
The contents list links to each case, in manifest order.

`report.md` records run evidence separately from the comparison outcomes,
including the absolute run and output directories for both solvers.
The reported execution time is the selected performance file's `Solver wall
time`, not Slurm elapsed time. The report links to a byte-for-byte copy of
each summary it uses, under `report-artifacts/<case-id>/<baseline-or-candidate>/`
with the original filename. Missing, ambiguous, unreadable, or mismatched
summaries aren't copied or linked. If completion cannot be confirmed, matching
output does not make the case pass.

The nodal comparison uses up to ten shared numeric steps. With more than ten,
it selects the closest available steps to ten equal slots from 0 to the latest
common step, breaking ties toward the earlier snapshot and always including the
latest snapshot. It compares all VTU point data, including interior nodes.
Each case has one compact nodal table. Rows are grouped by field and
zero-based component, with increasing time steps within each group.
The field label appears on the first row of each group. Scalar fields use
just the name (for example, Pressure); multicomponent fields keep the
subscript (for example, Traction<sub>0</sub>). The point count and applied
tolerances appear above the table. If mesh sizes vary, counts are shown
by step. Rows emitted before a later snapshot error are still displayed.

- **Changed points (%)** is the number of finite differences that are
  nonzero, followed by that count as a percentage of all mesh points.
  If fewer than all points changed but the percentage rounds to 100%,
  it displays as `<100%`.
  **Outside tol.** counts finite differences that exceed the applied tolerance.
- **Non-finite** counts points with a non-finite value on either side or
  a non-finite difference.
- **RMS diff. / baseline RMS** is a percentage of the baseline magnitude
  for that field and component at that step, not a percentage of points
  or a pass/fail threshold. It is `N/A` when the baseline RMS is zero or
  unavailable. Absolute differences and percentages are rounded for display.

The unchanged raw CSV is linked below the table. It retains the comparator's
row order, full precision, applied tolerances, and worst-point diagnostics
such as the VTK index and baseline and candidate values at that point.

Raw outputs and diagnostics are written under `report-artifacts/<case-id>/`.
The Markdown report is still written for missing inputs, incomplete runs,
differences, or comparator errors. The footer reports elapsed time in seconds
for generating the report, including the comparisons. It is separate from
the solvers' wall times. Rerunning the same manifest replaces the report and
the artifacts generated by that invocation.

Exit status is `0` if all cases are confirmed complete and both comparisons
pass, `1` if there are differences or run completion is not confirmed, and
`2` if an input or comparator error prevents a complete comparison.

## Testing

```sh
.venv/bin/python -m unittest discover -s tools/compare_report/tests -v
```
