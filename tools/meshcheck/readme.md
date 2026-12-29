# meshcheck

A standalone library for mesh checking. Checks are mainly based on `vtk` data
objects. Checks return structured objects for later visualization.

## Requirements

- Python 3.12+
- VTK 9.4+ 

## Setup (uv)

```bash
cd tools/meshcheck
uv sync
```

## Setup (venv)

```bash
cd tools/meshcheck
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
```