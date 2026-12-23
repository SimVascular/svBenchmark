
# svBenchmark

Benchmarking and representative simulation cases for the [SimVascular](https://github.com/SimVascular) project.

This repository provides tools and reference datasets to support the development, testing, and performance assessment of [svMultiPhysics](https://github.com/SimVascular/svMultiPhysics).

## Benchmarking

The repository will host the benchmark harness, benchmark definitions, and supporting tools, including mesh-quality assessment.

The standalone regression comparison tools do not require the benchmark harness:

- [`compare_histor.py`](tools/compare_histor/): Compare convergence histories from two `svMultiPhysics` runs.
- [`compare_nodes.py`](tools/compare_nodes/): Compare saved nodal fields from two `svMultiPhysics` runs.
- [`compare_report.py`](tools/compare_report/): Generate a Markdown comparison report for representative cases.

## Representative Cases

The [`representative-cases/`](representative-cases/) directory contains manifests, documentation, and provenance information for simulation cases used to evaluate solver changes.

The simulation datasets are published as versioned GitHub Release assets rather than stored in Git history.

Each dataset release includes:
- A manifest identifying the cases and their inputs.
- Compressed archives containing the simulation inputs.
- SHA-256 checksums to verify downloaded artifacts.

Published datasets are immutable. Changes to a dataset require a new release version to preserve reproducibility.

## Versioning

Benchmark software and representative-case datasets are versioned independently.

## Contributing

Contributions are welcome through GitHub pull requests. Changes to representative-case datasets must preserve provenance, reproducibility, and applicable data-sharing requirements.

