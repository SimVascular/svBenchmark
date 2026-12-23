#!/usr/bin/env python3
"""Generate a Markdown comparison report for two svMultiPhysics runs per case."""

import argparse
import csv
import hashlib
import html
import json
import math
import re
import shlex
import signal
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from urllib.parse import quote


TOOLS = Path(__file__).resolve().parents[1]
SOURCE_URL = "https://github.com/SimVascular/svBenchmark"
ROLES = ("baseline", "candidate")
STEP_ROW = re.compile(r"^\s*\w+\s+(\d+)-\d+s?\s+\S+\s+[\[!]")
NODE = re.compile(
    r"(?m)^\s*(?:\[svMultiPhysics\] )?node (\S+) ranks (\S+)/(\d+) "
    r"architecture os (\S+) machine (\S+) cpu (.*?) logical_cpus "
)
VERSION = re.compile(
    r"(?m)^\[svMultiPhysics\] (?:rank \d+/(\d+) )?version \S+ tag \S+ "
    r"commit (\S+) configuration \S+(?: build_type (\S+))?"
)
HISTORY_SUMMARY = re.compile(
    r"^(?:baseline: \d+ logged steps|candidate: \d+ logged steps|"
    r"  \S+: \d+ nonlinear rows,|  Missing or unexpected steps;|"
    r"Max_iterations warnings:|(?:History|Iteration summary) differences:|Non-finite residuals:)"
)
KILLED_LOG = re.compile(
    r"(?im)^.*(?:DUE TO TIME LIMIT|DUE TO PREEMPTION|CANCELLED AT|"
    r"oom[_ -]kill|out of memory|(?:srun:|slurmstepd:).*\b(?:killed|terminated by signal)\b).*$"
)
CRASH_LOG = re.compile(
    r"(?im)^.*(?:\[svMultiPhysics\] ERROR:|segmentation fault|"
    r"srun:.*exited with exit code [1-9]\d*|MPI_ABORT).*$"
)


@dataclass
class Run:
    directory: Path
    output: Path
    log: Path | None
    summary: Path | None
    scheduler_state: str
    scheduler_reason: str


@dataclass
class AttemptFile:
    path: Path
    data: bytes
    text: str


@dataclass
class Result:
    status: int
    reason: str = ""
    output: Path | None = None
    diagnostics: Path | None = None

    @property
    def label(self):
        if self.status == 0:
            return "passed"
        if self.status == 1:
            return "differences"
        return "comparison error" if self.output else "not compared"


def git_read(directory, *args):
    return subprocess.check_output(["git", *args], cwd=directory, stderr=subprocess.DEVNULL,
                                   timeout=5)


def generator_details(script):
    script = script.resolve()
    lines = [f"Report generator: [svBenchmark]({SOURCE_URL}) "
             "(`tools/compare_report/compare_report.py`)."]
    try:
        source = script.read_bytes()
    except OSError:
        return [*lines, "Report generator commit: unavailable (could not read the script)."]

    try:
        checkout = Path(git_read(script.parent, "rev-parse", "--show-toplevel")
                        .decode("utf-8").rstrip("\r\n"))
        commit = git_read(checkout, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
        relative = script.relative_to(checkout).as_posix()
        tracked = git_read(checkout, "cat-file", "blob", f"{commit}:{relative}")
    except (OSError, ValueError, subprocess.SubprocessError):
        reason = "could not verify the script against Git HEAD"
    else:
        if tracked == source:
            source_url = f"{SOURCE_URL}/blob/{commit}/{quote(relative)}"
            return [f"Report generator: [`{script.name}`]({source_url}).",
                    f"Report generator commit: `{commit}`."]
        reason = "the script differs from Git HEAD"

    return [*lines, f"Report generator commit: unavailable ({reason}).",
            f"Report generator SHA-256: `{hashlib.sha256(source).hexdigest()}`."]


def object_with_keys(value: object, keys: set[str], name: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    unknown = value.keys() - keys
    if unknown:
        raise ValueError(f"{name}: unknown keys: {', '.join(sorted(unknown))}")
    return value


def string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def load_run(root: Path, data: object, name: str) -> Run:
    data = object_with_keys(data, {
        "run_dir", "output_dir", "slurm_log", "performance_summary",
        "scheduler_state", "scheduler_reason",
    }, name)
    directory = root / string(data.get("run_dir"), f"{name}.run_dir")
    output = directory / string(data.get("output_dir"), f"{name}.output_dir")
    log = directory / string(data["slurm_log"], "slurm_log") if "slurm_log" in data else None
    summary = (output / string(data["performance_summary"], "performance_summary")
               if "performance_summary" in data else None)
    state = string(data["scheduler_state"], "scheduler_state") if "scheduler_state" in data else ""
    reason = string(data["scheduler_reason"], "scheduler_reason") if "scheduler_reason" in data else ""
    return Run(directory, output, log, summary, state.upper(), reason)


def read_manifest(root: Path) -> Iterator[tuple[str, int, dict[str, Run], str, list[str], list[str]]]:
    data = object_with_keys(json.loads((root / "runs.json").read_text(encoding="utf-8")),
                            {"cases"}, "runs.json")
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases must be a nonempty array")
    seen = set()
    for entry in cases:
        case = object_with_keys(entry, {
            "id", "expected_final_step", *ROLES, "prefix", "history", "nodes",
        }, "case")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", case_id):
            raise ValueError("case id must use lowercase letters, digits, underscores or hyphens")
        if case_id in seen:
            raise ValueError(f"duplicate case id: {case_id}")
        seen.add(case_id)
        final = case.get("expected_final_step")
        if type(final) is not int or final < 1:
            raise ValueError(f"{case_id}: expected_final_step must be a positive integer")
        runs = {role: load_run(root, case.get(role), f"{case_id}.{role}") for role in ROLES}
        prefix = string(case.get("prefix", "result"), f"{case_id}.prefix")
        hist_opts = history_options(case.get("history", {}), final)
        node_opts = node_options(case.get("nodes", {}), prefix)
        yield case_id, final, runs, prefix, hist_opts, node_opts


def tolerance(value: object, key: str, *, integer: bool = False) -> str:
    if integer:
        valid = type(value) is int and value >= 0
    else:
        valid = ((type(value) is int or type(value) is float)
                 and 0 <= value <= sys.float_info.max and math.isfinite(value))
    if not valid:
        raise ValueError(f"{key} must be a nonnegative {'integer' if integer else 'finite number'}")
    return str(value)


def history_options(data: object, final: int) -> list[str]:
    count_keys = ("nonlinear_count_atol", "linear_total_atol")
    strict_keys = ("atol", "rtol", "db_atol")
    data = object_with_keys(data, {*strict_keys, *count_keys, "step_summary"}, "history")
    summary = data.get("step_summary", False)
    if type(summary) is not bool:
        raise ValueError("history.step_summary must be a boolean")
    if any(key in data for key in (strict_keys if summary else count_keys)):
        raise ValueError("history options do not match the selected comparison mode")
    args = ["--expect-steps", str(final)]
    if summary:
        args.append("--step-summary")
    for key in (*strict_keys, *count_keys):
        if key in data:
            args.extend(("--" + key.replace("_", "-"),
                         tolerance(data[key], key, integer=key not in ("atol", "rtol"))))
    return args


def node_options(data: object, prefix: str) -> list[str]:
    data = object_with_keys(data, {"field_atol", "field_rtol"}, "nodes")
    args = ["--prefix", prefix]
    for key, values in data.items():
        if not isinstance(values, dict):
            raise ValueError(f"nodes.{key} must map a field name to a tolerance")
        for field, value in sorted(values.items()):
            if not field or field != field.strip() or "=" in field:
                raise ValueError(f"invalid field name: {field!r}")
            args.extend(("--" + key.replace("_", "-"), f"{field}={tolerance(value, key)}"))
    return args


def discover_steps(directory, prefix):
    pattern = re.compile(rf"{re.escape(prefix)}_(\d+)\.vtu")
    steps = set()
    for path in directory.iterdir():
        match = pattern.fullmatch(path.name)
        if match and path.is_file():
            step = int(match[1])
            if step in steps:
                raise ValueError(f"{directory}: multiple snapshots for step {step}")
            steps.add(step)
    return steps


def select_steps(common):
    steps = sorted(set(common))
    if len(steps) <= 10:
        return steps
    latest = steps[-1]
    selected = []
    start = 0
    for slot in range(1, 10):
        # Compare integer distances from slot * latest / 10, keeping ties exact.
        stop = len(steps) - (10 - slot)
        index = min(range(start, stop), key=lambda i: abs(10 * steps[i] - slot * latest))
        selected.append(steps[index])
        start = index + 1
    return [*selected, latest]


def attempt_file(path, directory, pattern):
    if path is None:
        matches = sorted(p for p in directory.glob(pattern) if p.is_file())
        if not matches:
            return None, f"no {pattern} file"
        if len(matches) != 1:
            return None, f"multiple {pattern} files; select the attempt explicitly"
        path = matches[0]
    try:
        data = path.read_bytes()
        text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        return AttemptFile(path, data, text), ""
    except (OSError, UnicodeError) as error:
        return None, str(error)


def latest_step(path):
    try:
        with path.open(encoding="utf-8") as lines:
            return max((int(match[1]) for line in lines if (match := STEP_ROW.match(line))),
                       default=None)
    except (OSError, UnicodeError):
        return None


def metric(text, name):
    match = re.search(rf"(?m)^[ \t]*{re.escape(name)}:[ \t]*(\S[^\r\n]*)", text)
    return match[1].strip() if match else ""


def run_state(run, log, summary, latest, final):
    scheduler = run.scheduler_state.rstrip("+").split(" ", 1)[0]
    if scheduler in {"RUNNING", "COMPLETING", "SUSPENDED"}:
        return "running", run.scheduler_reason or f"Slurm {run.scheduler_state}"
    if scheduler in {"PENDING", "CONFIGURING", "REQUEUED", "RESV_DEL_HOLD"}:
        return "pending", run.scheduler_reason or f"Slurm {run.scheduler_state}"
    killed, crashed = KILLED_LOG.search(log), CRASH_LOG.search(log)
    if scheduler in {"CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "PREEMPTED", "NODE_FAIL", "BOOT_FAIL", "DEADLINE"}:
        return "killed", run.scheduler_reason or f"Slurm {run.scheduler_state}"
    if killed:
        return "killed", killed[0].strip()
    if crashed or scheduler in {"FAILED", "SPECIAL_EXIT"}:
        return "crashed", run.scheduler_reason or (crashed[0].strip() if crashed else f"Slurm {run.scheduler_state}")
    solver_status = metric(summary or log, "Status").lower()
    if solver_status == "stopped early":
        return "stopped early", metric(summary or log, "Reason") or "solver reported an early stop"
    if solver_status == "completed" or scheduler == "COMPLETED":
        steps = metric(summary or log, "Time steps")
        reached = latest if latest is not None else (int(steps) if steps.isdecimal() else None)
        source = "solver reported completion" if solver_status == "completed" else "Slurm COMPLETED"
        if reached == final:
            return "completed", source
        if reached is not None and reached < final:
            return "stopped early", f"{source} at step {reached} of {final}"
        return "unknown", f"{source}, but expected final step {final} could not be confirmed"
    return "unknown", run.scheduler_reason or "no conclusive scheduler or solver state"


def md(value):
    escaped = html.escape(str(value), quote=False)
    return re.sub(r"([\\|`*_\[\]~])", r"\\\1", escaped).replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")


def run_details(run: Run, final: int) -> tuple[str, str, str, str, list[str], AttemptFile | None]:
    log_file, log_problem = attempt_file(run.log, run.directory, "slurm-*.out")
    summary_file, summary_problem = attempt_file(run.summary, run.output, "performance_summary_*.txt")
    log = log_file.text if log_file else ""
    summary = summary_file.text if summary_file else ""
    log_start, summary_start = metric(log, "Started at"), metric(summary, "Started at")
    if summary and log_start and summary_start and log_start != summary_start:
        summary, summary_problem = "", "performance summary does not match the Slurm log attempt"
    latest = latest_step(run.output / "histor.dat")
    state, reason = run_state(run, log, summary, latest, final)
    version = VERSION.search(log)
    commit = metric(summary or log, "Source commit") or (version[2] if version else "")
    if not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", commit):
        commit = "not available"
    build = metric(summary or log, "Build type") or (version[3] if version else None)
    layout = list(dict.fromkeys(NODE.findall(summary or log)))
    if not layout:
        layout = list(dict.fromkeys(NODE.findall(log)))
    ranks = metric(summary or log, "MPI ranks")
    if not ranks:
        totals = {node[2] for node in layout} or {m[1] for m in VERSION.finditer(log) if m[1]}
        ranks = f"{totals.pop()} ranks" if len(totals) == 1 else ""
        if ranks and layout:
            ranks += f" on {len({node[0] for node in layout})} logged node(s)"
    wall = metric(summary, "Solver wall time")
    if not re.fullmatch(r"\d+(?:\.\d+)? s", wall):
        wall = "not available"
        summary_problem = summary_problem or "missing or invalid Solver wall time"
    architecture = "; ".join(dict.fromkeys(f"{os} {machine}" for _, _, _, os, machine, _ in layout))
    cpus = "; ".join(dict.fromkeys(node[5] for node in layout))
    mapping = "; ".join(f"{host}: ranks {span}/{total}" for host, span, total, *_ in layout)
    details = [
        f"  - Run directory: {md(run.directory.resolve())}",
        f"  - Output directory: {md(run.output.resolve())}",
        f"  - Commit: `{commit}`; build type: {md(build or 'not available')}",
        f"  - Architecture: {md(architecture or 'not available')}; CPU: {md(cpus or 'not available')}",
        f"  - MPI layout: {md(ranks or 'not available')}" + (f" ({md(mapping)})" if mapping else ""),
        f"  - Latest logged step: {latest if latest is not None else 'not available'} / {final}",
    ]
    if log_problem:
        details.append(f"  - Slurm log: {md(log_problem)}")
    return state, reason, wall, summary_problem, details, summary_file if summary else None


def archive_summary(summary: AttemptFile, directory: Path, root: Path) -> str:
    path = directory / summary.path.name
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path.write_bytes(summary.data)
    except OSError as error:
        return f"Performance summary not archived: {md(error)}"
    return f"[Performance summary]({quote(path.relative_to(root).as_posix())})"


def invoke(script, positional, options, output, diagnostics):
    try:
        command = [sys.executable, str(TOOLS / script), *map(str, positional), *options]
        with output.open("wb") as stdout, diagnostics.open("wb") as stderr:
            result = subprocess.run(command, stdout=stdout, stderr=stderr, check=False)
    except OSError as error:
        return Result(2, str(error))
    code = result.returncode
    reason = ""
    if code < 0:
        try:
            name = signal.Signals(-code).name
        except ValueError:
            name = f"signal {-code}"
        reason = f"comparator was killed by {name}"
    elif code > 1:
        reason = f"comparator exited with status {code}"
    return Result(code, reason, output, diagnostics)


def result_lines(result, root, label, *, unavailable=False, output_label=None):
    outcome = "not compared" if unavailable else result.label
    lines = [f"**{label}: {outcome}.**" + (f" {md(result.reason)}." if result.reason else "")]
    if result.output and output_label:
        lines.extend(["", f"[{output_label}]({result.output.relative_to(root).as_posix()})"])
    if result.diagnostics and result.diagnostics.stat().st_size:
        lines.extend(["", f"[{label} diagnostics]({result.diagnostics.relative_to(root).as_posix()})", ""])
        for line in result.diagnostics.read_text(encoding="utf-8", errors="replace").splitlines():
            lines.append(f"> {md(line)}")
    return lines


def percentage(value, reference):
    if value in (None, "") or reference in (None, ""):
        return "N/A"
    value, reference = Decimal(value), Decimal(reference)
    if not value.is_finite() or not reference.is_finite() or reference <= 0:
        return "N/A"
    return f"{value / reference * 100:.4g}%" if value else "0%"


def display_difference(value):
    value = float(value) if value else math.nan
    return f"{value:.5g}" if math.isfinite(value) else "N/A"


def nodal_table(path):
    required = {
        "field", "component_zero_based", "step", "nodes", "changed_finite",
        "outside_tolerance_finite", "nonfinite", "max_abs_difference", "rms_difference",
        "applied_atol", "applied_rtol",
    }
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            return []
        if not required.issubset(reader.fieldnames):
            return ["Compact nodal table unavailable for this CSV format. See the raw CSV below."]
        rows = list(reader)
    if not rows:
        return []

    multi_component = {row["field"] for row in rows if int(row["component_zero_based"]) != 0}
    node_counts = {int(row["step"]): int(row["nodes"]) for row in rows}
    counts = set(node_counts.values())
    if len(counts) == 1:
        mesh = f"**Mesh:** {counts.pop():,} points per compared snapshot."
    else:
        per_step = "; ".join(f"{step}: {count:,}" for step, count in sorted(node_counts.items()))
        mesh = f"**Mesh points by step:** {per_step}."

    applied = {(row["field"], row["applied_atol"] or "0", row["applied_rtol"] or "0")
               for row in rows}
    overrides = [f"{md(field)} (`atol={atol}`, `rtol={rtol}`)"
                 for field, atol, rtol in sorted(applied) if float(atol) or float(rtol)]
    tolerances = ("; ".join(overrides) + "; exact for other fields."
                  if overrides else "exact matching for all fields.")

    table = [
        mesh, "", f"**Tolerances:** {tolerances}", "",
        "| Field | Step | Changed points (%) | Outside tol. | Non-finite | "
        "Max abs. diff. | RMS diff. | RMS diff. / baseline RMS |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    previous_group = None
    for row in sorted(rows, key=lambda row: (row["field"], int(row["component_zero_based"]),
                                            int(row["step"]))):
        name, component = row["field"], int(row["component_zero_based"])
        group = (name, component)
        field = ""
        if group != previous_group:
            field = md(name)
            if name in multi_component:
                field += f"<sub>{component}</sub>"
        previous_group = group
        changed = int(row["changed_finite"])
        nodes = int(row["nodes"])
        changed_percentage = percentage(changed, nodes)
        if 0 <= changed < nodes and Decimal(changed_percentage.removesuffix("%")) == 100:
            changed_percentage = "<100%"
        values = (
            field, str(int(row["step"])),
            f"{changed:,} ({changed_percentage})",
            f"{int(row['outside_tolerance_finite']):,}", f"{int(row['nonfinite']):,}",
            display_difference(row["max_abs_difference"]), display_difference(row["rms_difference"]),
            percentage(row["rms_difference"], row.get("baseline_rms")),
        )
        table.append("| " + " | ".join(values) + " |")
    return table


def generate_case(root, case_id, final, runs, prefix, hist_opts, node_opts):
    artifacts = root / "report-artifacts" / case_id
    artifacts.mkdir(parents=True, exist_ok=True)
    report = [f"## {case_id}", "", "### Solver runs", ""]
    states = []
    for role in ROLES:
        state, reason, wall, wall_problem, details, summary = run_details(runs[role], final)
        if summary is not None:
            details.append(f"  - {archive_summary(summary, artifacts / role, root)}")
        states.append(state)
        wall_note = f" ({md(wall_problem)})" if wall_problem else ""
        report.extend([
            f"- **{role.capitalize()}: {state}** ({md(reason)}). Solver wall time: {wall}{wall_note}",
            *details,
        ])

    output_dirs = [runs[role].output for role in ROLES]
    history = invoke("compare_histor/compare_histor.py", [p / "histor.dat" for p in output_dirs],
                     hist_opts, artifacts / "history.txt", artifacts / "history.stderr.txt")
    report.extend(["", "### History comparison", "", f"Options: {md(shlex.join(hist_opts))}", ""])
    have_history = history.status in (0, 1)
    report.extend(result_lines(history, root, "History", unavailable=not have_history,
                               output_label="Raw history output"))
    if have_history and history.output is not None:
        report.extend(["", *(f"- {md(line.strip())}" for line in history.output.read_text(
            encoding="utf-8", errors="replace").splitlines() if HISTORY_SUMMARY.match(line))])

    report.extend(["", "### Nodal comparison", ""])
    selected = []
    nodal = Result(2, "no saved step is common to both runs")
    try:
        left, right = (discover_steps(path, prefix) for path in output_dirs)
    except (OSError, ValueError) as error:
        nodal = Result(2, str(error))
    else:
        selected = select_steps(left & right)
        for role, steps in zip(ROLES, (left - right, right - left)):
            report.append(f"- Saved only in {role}: " + (", ".join(map(str, sorted(steps))) or "none"))
        if selected:
            node_opts = [*node_opts, "--steps", *map(str, selected)]
            nodal = invoke("compare_nodes/compare_nodes.py", output_dirs, node_opts,
                           artifacts / "nodes.csv", artifacts / "nodes.stderr.txt")
    report.extend([f"- Selected steps: {', '.join(map(str, selected)) or 'none'}",
                   f"- Options: {md(shlex.join(node_opts))}", ""])
    report.extend(result_lines(nodal, root, "Nodal"))
    if nodal.output:
        report.extend(["", *nodal_table(nodal.output), "",
                       f"[Raw nodal CSV]({nodal.output.relative_to(root).as_posix()})"])
    if any(result.status not in (0, 1) for result in (history, nodal)):
        outcome, status = "comparison incomplete", 2
    elif states != ["completed", "completed"]:
        outcome, status = "run completion not confirmed", 1
    elif history.status or nodal.status:
        outcome, status = "differences found", 1
    else:
        outcome, status = "passed", 0
    return [*report[:2], f"**Case outcome: {outcome}.**", "", *report[2:], ""], status


def main():
    started = perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_directory", type=Path, help="directory containing runs.json")
    root = parser.parse_args().run_directory.resolve()
    metadata = generator_details(Path(__file__))
    report = []
    status = 0
    try:
        cases = list(read_manifest(root))
        report.extend(["**Contents**", ""])
        report.extend(f"- [{md(case_id)}](#{case_id})" for case_id, *_ in cases)
        report.append("")
        for case in cases:
            lines, case_status = generate_case(root, *case)
            report.extend(lines)
            status = max(status, case_status)
    except (OSError, ValueError, csv.Error) as error:
        report.append(f"**Could not finish report:** {md(error)}")
        status = 2
    generated_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata.append(f"Report generated at (UTC): `{generated_at}`")
    header = ["# svMultiPhysics comparison report", "", "\\\n".join(metadata), ""]
    body = "\n".join([*header, *report]).rstrip()
    elapsed = perf_counter() - started
    try:
        (root / "report.md").write_text(
            f"{body}\n\n**Report generation time:** {elapsed:.2f} s\n", encoding="utf-8",
        )
    except OSError as error:
        parser.exit(2, f"{error}\n")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
