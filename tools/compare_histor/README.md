# Compare convergence histories

Compare the `histor.dat` files from a baseline and candidate run of the same
case. Use the same inputs, time steps, and MPI layout for both runs. Run the
commands below from the svBenchmark repository root.

## Setup and usage

Use Python 3.12, the version standardized for the regression tools and
available on our HPC systems. The script uses only the standard library,
so no virtual environment is required:

```text
python3.12 tools/compare_histor/compare_histor.py [-h | --help] [--expect-steps N]
    [--atol VALUE] [--rtol VALUE] [--db-atol N] BASELINE_HISTOR CANDIDATE_HISTOR
python3.12 tools/compare_histor/compare_histor.py --step-summary [--show-all-steps] [--expect-steps N]
    [--nonlinear-count-atol N] [--linear-total-atol N] BASELINE_HISTOR CANDIDATE_HISTOR
```

Pass the two `histor.dat` files in baseline, candidate order. By default, the comparison
checks logged steps, equation and iteration rows, convergence flags, and
printed residuals. It ignores elapsed time and solver time percentage.
`--expect-steps N` requires a fresh run to contain steps 1 through N.

For each run and equation, the summary counts rows with the `!` flag in the
linear solve block, not the nonlinear residual-growth flag. Counts are shown
even when both runs agree or the count is zero. The counts are diagnostic:
strict mode still compares the flags row by row, and `--step-summary` reports
the counts without comparing the flags.

The tool compares the time steps marked saved (`s`) as a separate set. It
reports steps marked only in one run. An extra nonlinear iteration is still
reported as an iteration difference, not as a saved-step difference if both
runs mark the same step.

Use `--atol` and/or `--rtol` to allow differences in the **printed residuals**
only. The history tool adds the two allowances: a residual passes if its
absolute difference is at most `atol + rtol * abs(baseline)`. An omitted
tolerance contributes zero. Steps, iteration counts, and convergence flags
must still match exactly.

Both printed dB columns must also match exactly by default. Use `--db-atol 1`
to allow an absolute difference of at most one in either column. This option
takes a nonnegative integer and does not change the residual checks.

Non-finite residuals (`NaN` or infinity) in either run are reported separately
from history differences, with the step, equation, iteration, and residual
name. They fail the check (exit status 1), even when both runs have a
non-finite value in the same place.

Warnings that exceed the nonlinear iteration limit (`Max_iterations`) are
reported separately from the nonlinear `!` residual-growth flag. Each warning
is tied to its preceding iteration row by time step, equation, iteration,
and occurrence. A warning in only one run at that location returns exit
status 1. Matching warnings are still shown but do not fail the comparison
by themselves. A warning without a matching preceding row is a parse error
(exit status 2).

Use `--step-summary` to compare iteration counts instead of individual rows.
For each logged time step and equation, the tool compares both runs' nonlinear
row counts and the sums of their linear iterations. By default, it prints
only changed or missing counts, including changes within tolerance. Add
`--show-all-steps` to print matching counts too without changing the checks. Use
`--nonlinear-count-atol N` and `--linear-total-atol N` to allow separate
absolute count differences. Both tolerances are nonnegative integers and
default to zero. A missing step or equation, or a count difference above
either tolerance, returns exit status 1.

Summary mode still checks expected and saved steps, non-finite residuals,
and `Max_iterations` warnings. It does not compare row order, finite
residual values, dB values, or per-row convergence flags, and cannot be
combined with `--atol`, `--rtol`, or `--db-atol`. A passing summary does
not imply matching residual histories or saved solutions.

## Absolute and relative tolerances

The tool compares a candidate value with the corresponding baseline value.
With no tolerance options, the numeric values must match exactly.

- **Absolute tolerance (`atol`)** allows a fixed difference in the same units as
  the value being compared. It can allow small differences even when the
  baseline is zero.
- **Relative tolerance (`rtol`)** allows a difference proportional to the
  magnitude of the baseline: `rtol * abs(baseline)`. For example, `0.001`
  means 0.1%. A relative tolerance alone allows no difference at a zero
  baseline.

The tool adds the allowances: a finite difference passes if it is at most
`atol + rtol * abs(baseline)`. An omitted tolerance and an explicit zero both
contribute zero. With no positive tolerance, exact matching is required.

## Exit status and tests

Exit status is 0 when the comparison passes, 1 when a check fails, and 2
when the comparison cannot be run or completed.

```sh
python3.12 -m unittest discover -s tools/compare_histor/tests -v
```
