# Generate a solver comparison report

`compare_report.py` writes one Markdown report for an ordered set of cases.
It invokes the neighboring [history](../compare_histor/) and
[nodal](../compare_nodes/) tools using the same Python interpreter. It does
not require the benchmark harness or a solver installation.

## Quick start: Coarctation

### Set up Python

From the root of the svBenchmark clone, create a Python 3.12 virtual
environment and install the pinned nodal comparator dependencies:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r tools/compare_report/requirements.txt
```

If the clone's `.venv` already runs `compare_nodes.py`, skip setup and reuse it.
The commands below use `.venv/bin/python` directly, so no activation is needed.

### Prepare the inputs and run the report

[`runs.example.json`](runs.example.json) shows how to compare two Coarctation
runs through step 1000. The example keeps the two solver runs under the report
directory, but they can also be elsewhere:

```text
comparison-run/       # Report directory: pass this to compare_report.py
  runs.json
  baseline/           # Baseline solver working directory (run_dir)
    output/           # Baseline solver results (output_dir)
  candidate/         # Candidate solver working directory (run_dir)
    output/           # Candidate solver results (output_dir)
```

From the svBenchmark clone, copy the example to your report directory. Edit
the solver paths and the expected final step in `runs.json` to match your
simulations before running the report:

```sh
report_dir=/path/to/comparison-run
cp -n tools/compare_report/runs.example.json "$report_dir/runs.json"
# Edit "$report_dir/runs.json" to match your runs.
.venv/bin/python tools/compare_report/compare_report.py "$report_dir"
```

The copy does not replace an existing `runs.json`; the report uses whatever
manifest is in the comparison directory. Look for `report.md` next to it.

For large VTU files on a shared cluster, run the report on a compute node
with enough memory, not on a login node. If the nodal comparator is killed
by `SIGKILL`, check the scheduler logs and resource limits; the signal alone
does not identify the cause.

## Report and solver directories

The report directory is the command-line argument. The generator reads
`runs.json` there and writes `report.md` and `report-artifacts/` there.

Each `baseline` and `candidate` entry in `runs.json` describes one solver run:

- `run_dir` is where that solver was launched, typically where `solver.xml`
  and the job log are. A relative path starts next to `runs.json`.
- `output_dir` is where that solver wrote `histor.dat` and saved VTUs. A
  relative path starts inside that solver's `run_dir`.

You can also use absolute paths. Keep each run attempt's output in a separate
folder. List cases in the order you want them to appear in the report; the
generator validates `runs.json` before comparing any runs.

## Optional settings

**Choose the run attempt.** Inside either `baseline` or `candidate`, set
`slurm_log` to select a log in the solver's `run_dir`, or `performance_summary`
to select a summary in its `output_dir`. A relative path starts in that
folder; an absolute path can point elsewhere. If you omit these options,
the script uses a log or summary only when it finds exactly one matching
`slurm-*.out` in the run folder or `performance_summary_*.txt` in the output
folder. Set `scheduler_state` and optionally `scheduler_reason` to record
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

The history summary lists unconverged linear solves by equation for each
solver, even when the counts match or are zero. It counts the linear `!` flags
across the full `histor.dat`, not just the steps selected for VTU comparison.
These counts do not add a pass/fail rule. In step-summary mode, the flags are
counted for display but are not compared.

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

The link below the table points to the raw CSV produced by `compare_nodes.py`.
The report preserves the CSV unchanged, including its row order, full precision,
applied tolerances, and worst-point diagnostics such as the VTK index and
baseline and candidate values at that point.

Raw outputs and diagnostics are written under `report-artifacts/<case-id>/`.
The Markdown report is still written for missing inputs, incomplete runs,
differences, or comparator errors. The footer reports elapsed time in seconds
for generating the report, including the comparisons. It is separate from
the solvers' wall times. Rerunning the same manifest replaces the report and
the artifacts generated by that invocation.

Exit status is `0` if all cases are confirmed complete and both comparisons
pass, `1` if there are differences or run completion is not confirmed, and
`2` if an input or comparator error prevents a complete comparison.
If `meshio` or another nodal dependency cannot be imported, the report marks
the case as incomplete and links to the nodal diagnostics. Install the
requirements in the same Python environment used to run the report.

## Testing

Use the same virtual environment as in the quick start.

```sh
.venv/bin/python -m unittest discover -s tools/compare_report/tests -v
```
