# Representative Cases

This directory contains metadata and documentation for representative svMultiPhysics simulation cases used to assess numerical consistency and solver performance across versions.

The representative cases are independent of the benchmark harness and benchmark definitions, at least initially.

Simulation inputs are distributed as versioned GitHub Release assets, not committed to the Git repository.

## Datasets

Each dataset release contains:

- One ZIP archive per representative case.
- A SHA-256 checksum file for each archive.
- A combined `SHA256SUMS` file.
- A manifest describing the cases, their provenance, and simulation configurations.

The initial dataset, `rep-cases-v1.0.0`, contains five representative cases:

1. Healthy Aorta — rigid wall
2. Coarctation — pre-stent
3. Cardiac Ventricle — idealized left-ventricle electromechanics
4. Compliant-Wall Aorta — ALE, including fluid and solid meshes
5. Fontan P3 — tuned CFD only; hepatic flow distribution and scalar transport are not included

The [case manifest](manifest.json) lists the archives, solver inputs,
provenance, and SHA-256 digests. Appendix F of the
[svMultiPhysics paper](https://arxiv.org/html/2607.19631v2) describes the
Cardiac Ventricle case and cites a related
[Zenodo deposit](https://doi.org/10.5281/zenodo.24486617) for simulation inputs.

## Versioning

Representative-case datasets are versioned independently of the benchmark software.

Release tags use the format `rep-cases-vMAJOR.MINOR.PATCH`, beginning with `rep-cases-v1.0.0`.

Published release assets must not be replaced or modified. Changes to simulation inputs require a new dataset release.

## Download and Verification

Download the case archives and the corresponding `SHA256SUMS` file from the
selected GitHub release.

Verify their integrity:

```bash
shasum -a 256 -c SHA256SUMS
```

## Provenance

The case manifest records the origin, configuration, and identity of each dataset.

Only files necessary to reproduce the simulations should be included in the archives. Source medical images, patient identifiers, and private metadata must not be published.
