# Compare saved nodal solutions

Compare VTU snapshots from a baseline and candidate run of the same case.
Use the same inputs, time steps, and MPI layout for both runs. Run the
commands below from the svBenchmark repository root.

## Setup and usage

Use Python 3.12 on local and HPC systems to keep the comparison environment
consistent. The pinned NumPy 2.0.2 release has Python 3.12 wheels but no
wheels for Python 3.13 or later.

The nodal script requires `meshio` and NumPy. Set up a virtual environment
before running it:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r tools/compare_nodes/requirements-regression.txt
```

When sharing results that need to be reproduced, record `python --version`
and `python -m pip freeze` from the environment used to run the comparison.

```text
python tools/compare_nodes/compare_nodes.py BASELINE_OUTPUT CANDIDATE_OUTPUT
    [-h | --help] [--steps STEP [STEP ...]] [--prefix PREFIX]
    [--field-atol FIELD=VALUE]... [--field-rtol FIELD=VALUE]...
```

Pass the directories that directly contain the output snapshots, such as
`baseline/96-procs` and `candidate/96-procs`, in that order. The script
searches only those directories, not their subdirectories. It looks for
`result_<step>.vtu` by default. Use `--prefix` if both runs use a different
`Name_prefix_of_saved_VTK_files` setting, for example `--prefix flow` for
`flow_<step>.vtu`. The script compares all saved steps by default;
`--steps` selects specific snapshots.

The tool uses zero-based VTK point indices to pair nodes. Point coordinates
and order, cell types, and cell connectivity and order must match exactly;
the tool does not reorder either mesh.

At each selected snapshot, the nodal script checks every component at every
node for all shared nodal fields, including primary solution fields (such as
velocity and pressure) and derived outputs (such as stress and wall shear
stress). Tolerance options change how a field passes, not whether it is
compared. Fields without a tolerance are checked for exact equality.
The tool expects floating-point nodal fields from solver output and rejects
integer point data, including integer ID arrays.
Cell data and quantities not written to the snapshots are not compared.

A field present in only one snapshot is reported to standard error with the
time step and the side missing it. The script still writes CSV results for
shared fields and continues with later snapshots. A field-set mismatch
returns exit status 1 even when all shared fields match.

Per-field options apply to all components of the named field and can be
repeated for different fields. The absolute and relative allowances add
together for each value, so a positive absolute tolerance can allow a small
difference even at a zero baseline. An explicit zero can be paired with a
positive tolerance for the same field. Unknown field names and repeated
settings of the same tolerance type for a field are errors.

The report is written as CSV to standard output. Redirect it with
`> nodal_differences.csv` to keep a copy. The report includes per-component
differences, worst nodes, and the applied tolerances, and counts changed values
separately from values outside tolerance.

`baseline_rms` is the root mean square of the finite baseline nodal values
for that step and field component, independent of candidate values. It is
blank if the baseline component has no finite values. It gives context for
`rms_difference` but does not change any tolerance checks.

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
when the comparison cannot be run or completed. A passing comparison can
still contain differences within tolerance.

Run the tests in the same virtual environment:

```sh
python -m unittest discover -s tools/compare_nodes/tests -v
```
