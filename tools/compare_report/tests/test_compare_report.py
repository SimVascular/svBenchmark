import csv
import hashlib
import json
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Literal, NotRequired, TypedDict
from unittest.mock import patch

import meshio

try:
    from tools.compare_report import compare_report as REPORT
except ModuleNotFoundError as error:
    if error.name not in {"tools", "tools.compare_report"}:
        raise
    # Direct file execution does not put the checkout root on sys.path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from tools.compare_report import compare_report as REPORT


SCRIPT = Path(__file__).resolve().parents[1] / "compare_report.py"
Role = Literal["baseline", "candidate"]
ROLES: tuple[Role, Role] = ("baseline", "candidate")

COMMIT = "6f2675b3a0711a80d45e63c8d07312214d254b84"
NODE = "node n01 ranks 0-23/96 architecture os Linux machine x86_64 cpu Test CPU logical_cpus 32"
VERSION = f"[svMultiPhysics] rank 0/96 version 1.0.0.3 tag untagged commit {COMMIT} configuration default build_type Release"
WARNING = (
    "[svMultiPhysics] WARNING: The number of nonlinear iterations (1) has exceeded the maximum "
    "number set by the value of the Add_equation/Max_iterations parameter in the svMultiPhysics solver input file."
)


class RunFixture(TypedDict):
    run_dir: str
    output_dir: str
    scheduler_state: NotRequired[str]
    scheduler_reason: NotRequired[str]
    slurm_log: NotRequired[str]
    performance_summary: NotRequired[str]


class CaseFixture(TypedDict):
    id: str
    expected_final_step: int
    baseline: RunFixture
    candidate: RunFixture
    prefix: NotRequired[str]
    history: NotRequired[dict[str, bool | int | float]]
    nodes: NotRequired[dict[str, dict[str, float]]]


class GeneratorDetailsTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_only_reports_commit_when_script_matches_head(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            script = repo / "compare_report.py"

            def git(*args):
                return subprocess.check_output([
                    "git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args,
                ], cwd=repo, text=True).strip()

            git("init", "-q")
            script.write_text("# github source\n")
            git("add", script.name)
            git("commit", "-qm", "Add test generator")
            commit = git("rev-parse", "HEAD")
            details = "\n".join(REPORT.generator_details(script))
            self.assertIn(f"Report generator commit: `{commit}`.", details)
            self.assertIn(f"{REPORT.SOURCE_URL}/blob/{commit}/compare_report.py", details)

            script.write_text("# modified source\n")
            details = "\n".join(REPORT.generator_details(script))
            self.assertNotIn(commit, details)
            self.assertIn("the script differs from Git HEAD", details)
            self.assertIn(hashlib.sha256(script.read_bytes()).hexdigest(), details)

            copied = repo / "copied_report.py"
            copied.write_bytes(script.read_bytes())
            details = "\n".join(REPORT.generator_details(copied))
            self.assertIn("could not verify the script against Git HEAD", details)
            self.assertNotIn(commit, details)

    def test_missing_git_uses_script_fingerprint(self):
        with patch.object(REPORT, "git_read", side_effect=FileNotFoundError):
            details = "\n".join(REPORT.generator_details(SCRIPT))
        self.assertIn("Report generator commit: unavailable", details)
        self.assertIn(hashlib.sha256(SCRIPT.read_bytes()).hexdigest(), details)


class SnapshotSelectionTest(unittest.TestCase):
    def test_regular_coarctation_schedule(self):
        self.assertEqual(REPORT.select_steps(range(20, 1001, 20)), list(range(100, 1001, 100)))

    def test_sparse_schedule_retains_latest_and_breaks_ties_toward_earlier_step(self):
        steps = [9, 11, *range(20, 101, 10)]
        self.assertEqual(REPORT.select_steps(steps), [9, *range(20, 101, 10)])
        steps = [*range(80, 90), 100]
        selected = REPORT.select_steps(steps)
        self.assertEqual(selected, sorted(set(selected)))
        self.assertEqual(len(selected), 10)
        self.assertEqual(selected[-1], 100)
        self.assertEqual(REPORT.select_steps([0, 5, 19]), [0, 5, 19])
        self.assertEqual(REPORT.select_steps([]), [])


class NodalTableTest(unittest.TestCase):
    def render(self, *rows, baseline_rms=True):
        columns = [
            "field", "step", "component_zero_based", "changed_finite", "nodes",
            "outside_tolerance_finite", "nonfinite", "custom", "applied_rtol",
            "applied_atol", "rms_difference", "max_abs_difference",
        ]
        if baseline_rms:
            columns.append("baseline_rms")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nodes.csv"
            with path.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(columns)
                writer.writerows(rows)
            original = path.read_bytes()
            table = "\n".join(REPORT.nodal_table(path))
            self.assertEqual(path.read_bytes(), original)
            return table

    def test_groups_fields_then_numeric_components_and_steps(self):
        def row(field, step, component):
            return field, step, component, 2, 1000, 0, 1, "raw only", "", "0.1", "1e-8", "2e-8", "0.01"

        report = self.render(row("Velocity", 100, 10), row("Velocity", 100, 2),
                             row("A|B", 100, 0), row("Velocity", 2, 2), row("Velocity", 2, 0))
        rows = [line for line in report.splitlines() if line.startswith("| ")][2:]
        self.assertEqual(rows, [
            r"| A\|B | 100 | 2 (0.200%) | 0 | 1 | 2e-08 | 1e-08 | 0.000100% |",
            "| Velocity<sub>0</sub> | 2 | 2 (0.200%) | 0 | 1 | 2e-08 | 1e-08 | 0.000100% |",
            "| Velocity<sub>2</sub> | 2 | 2 (0.200%) | 0 | 1 | 2e-08 | 1e-08 | 0.000100% |",
            "|  | 100 | 2 (0.200%) | 0 | 1 | 2e-08 | 1e-08 | 0.000100% |",
            "| Velocity<sub>10</sub> | 100 | 2 (0.200%) | 0 | 1 | 2e-08 | 1e-08 | 0.000100% |",
        ])
        self.assertEqual(report.count("1,000 points per compared snapshot"), 1)
        self.assertEqual(report.count("Velocity (`atol=0.1`, `rtol=0`)"), 1)
        self.assertNotIn("raw only", report)
        self.assertNotIn("applied_atol", report)

    def test_varying_counts_and_unavailable_rms_ratios(self):
        report = self.render(
            ("Pressure", 100, 0, 1, 5, 1, 0, "", "", "0.0", "0.4", "1", "0"),
            ("Pressure", 1000, 0, 0, 20, 0, 20, "", "0.0", "", "", "", "1"),
        )
        self.assertIn("**Mesh points by step:** 100: 5; 1000: 20.", report)
        self.assertIn("**Tolerances:** exact matching for all fields.", report)
        self.assertIn("| Pressure | 100 | 1 (20.0%) | 1 | 0 | 1 | 0.4 | N/A |", report)
        self.assertIn("|  | 1000 | 0 (0%) | 0 | 20 | N/A | N/A | N/A |", report)

    def test_older_csv_without_baseline_rms_still_renders(self):
        report = self.render(
            ("Pressure", 1, 0, 0, 5, 0, 0, "", "", "", "0.0", "0.0"), baseline_rms=False,
        )
        self.assertIn("| Pressure | 1 | 0 (0%) | 0 | 0 | 0 | 0 | N/A |", report)

    def test_changed_percentage_does_not_round_partial_changes_to_100_percent(self):
        report = self.render(
            ("Pressure", 100, 0, 270386, 270397, 270386, 0, "", "", "", "0.99999", "1", "1"),
            ("Pressure", 200, 0, 270397, 270397, 270397, 0, "", "", "", "1", "1", "1"),
            ("Pressure", 300, 0, 9991, 10000, 9991, 0, "", "", "", "1", "1", "1"),
        )
        self.assertIn("| Pressure | 100 | 270,386 (<100%) | 270,386 | 0 | 1 | 0.99999 | 100.0% |",
                      report)
        self.assertIn("|  | 200 | 270,397 (100%) |", report)
        self.assertIn("|  | 300 | 9,991 (99.91%) |", report)

    def test_rms_percentage_handles_extreme_finite_values(self):
        self.assertEqual(REPORT.percentage("1e308", "1e308"), "100%")
        self.assertEqual(REPORT.percentage("1e-300", "1e300"), "1.00e-598%")
        self.assertEqual(REPORT.percentage(0, 0), "N/A")


class ManifestTest(unittest.TestCase):
    def test_coarctation_example_is_a_minimal_working_manifest(self):
        example = SCRIPT.with_name("runs.example.json").read_text(encoding="utf-8")
        self.assertEqual(set(json.loads(example)["cases"][0]),
                         {"id", "expected_final_step", "baseline", "candidate"})
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "runs.json").write_text(example, encoding="utf-8")
            [(case_id, final, runs, prefix, hist_opts, node_opts)] = REPORT.read_manifest(root)
            self.assertEqual((case_id, final, prefix), ("coarctation", 1000, "result"))
            self.assertEqual(runs["baseline"].output, root / "baseline/output")
            self.assertEqual(runs["candidate"].output, root / "candidate/output")
            self.assertEqual(hist_opts, ["--expect-steps", "1000"])
            self.assertEqual(node_opts, ["--prefix", "result"])


class ReportTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.case: CaseFixture = {
            "id": "example",
            "expected_final_step": 2,
            "baseline": {"run_dir": "control", "output_dir": "96-procs"},
            "candidate": {"run_dir": "branch", "output_dir": "96-procs"},
        }
        self.write_run("baseline", "100.001")
        self.write_run("candidate", "52.512")

    @staticmethod
    def history_row(step, residual="1.0", equation="NS"):
        return f" {equation} {step}-1s 1.0 [ 0 1.0 1.0 {residual} ] [ 2 0 42 ]\n"

    def write_run(self, role: Role, wall: str, final: int = 2) -> None:
        fixture = self.case[role]
        run = self.root / fixture["run_dir"]
        output = run / fixture["output_dir"]
        output.mkdir(parents=True, exist_ok=True)
        (run / "slurm-123.out").write_text(f"{VERSION}\n[svMultiPhysics] {NODE}\n")
        (run / "solver.xml").write_text("<svMultiPhysicsFile/>\n")
        (output / "histor.dat").write_text("".join(self.history_row(step) for step in range(1, final + 1)))
        (output / "performance_summary_20261220T000000Z.txt").write_text(
            "[svMultiPhysics] Performance summary\n"
            f"  Source commit: {COMMIT}\n  Build type: Release\n  Status: completed\n"
            f"  MPI ranks: 96 on 4 nodes\n  Time steps: {final}\n"
            f"  Solver wall time: {wall} s\n  Compute nodes:\n    {NODE}\n"
        )

    def output(self, role: Role) -> Path:
        run = self.case[role]
        return self.root / run["run_dir"] / run["output_dir"]

    def vtu(self, role: Role, step: int, *, pressure: float = 0.0, prefix: str = "result",
            extra: bool = False, shifted: bool = False) -> None:
        meshio.write_points_cells(
            self.output(role) / f"{prefix}_{step:03d}.vtu",
            [[float(shifted), 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0.25, 0.25, 0.25]],
            [("tetra", [[0, 1, 2, 4], [0, 1, 4, 3], [0, 4, 2, 3], [4, 1, 2, 3]])],
            point_data={"Pressure": [0., 0., 0., 0., pressure],
                        **({"Extra": [0.] * 5} if extra else {})},
        )

    def run_report(self, expected_status: int, cases: list[CaseFixture] | None = None, /,
                   **manifest_properties: object) -> str:
        manifest = {"cases": cases or [self.case], **manifest_properties}
        (self.root / "runs.json").write_text(json.dumps(manifest))
        result = subprocess.run([sys.executable, str(SCRIPT), str(self.root)],
                                text=True, capture_output=True, check=False)
        report = (self.root / "report.md").read_text()
        self.assertEqual(result.returncode, expected_status, report + result.stderr)
        return report

    def artifact(self, name):
        return self.root / "report-artifacts" / "example" / name

    def test_interior_point_difference_and_summary(self):
        self.vtu("baseline", 1)
        self.vtu("candidate", 1, pressure=1.0)
        self.vtu("baseline", 2)
        self.vtu("candidate", 2)
        report = self.run_report(1)
        self.assertRegex(report,
                         r"(?m)^Report generator: [^\n]+\\\nReport generator commit: [^\n]+\\\n"
                         r"(?:Report generator SHA-256: [^\n]+\\\n)?"
                         r"Report generated at \(UTC\): `\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z`"
                         r"\n\n\*\*Contents\*\*")
        self.assertIn(REPORT.SOURCE_URL, report)
        self.assertIn("Case outcome: differences found", report)
        self.assertIn("Baseline: completed", report)
        self.assertIn("Candidate: completed", report)
        for role in ROLES:
            output = self.output(role).resolve()
            self.assertIn(f"Run directory: {REPORT.md(output.parent)}", report)
            self.assertIn(f"Output directory: {REPORT.md(output)}", report)
        self.assertIn(COMMIT, report)
        self.assertIn(r"Linux x86\_64", report)
        self.assertIn("Test CPU", report)
        self.assertIn("96 on 4 nodes (n01: ranks 0-23/96)", report)
        self.assertIn("100.001 s", report)
        self.assertIn("52.512 s", report)
        self.assertIn("Latest logged step: 2 / 2", report)
        self.assertIn("baseline: 2 logged steps (1-2)", report)
        self.assertIn("NS: 2 nonlinear rows, 4 linear iterations", report)
        self.assertIn("History: passed", report)
        self.assertIn("History differences: 0", report)
        self.assertIn("Nodal: differences", report)
        self.assertIn("Selected steps: 1, 2", report)
        self.assertIn("report-artifacts/example/history.txt", report)
        self.assertIn("report-artifacts/example/nodes.csv", report)
        self.assertIn("**Mesh:** 5 points per compared snapshot.", report)
        self.assertIn("**Tolerances:** exact matching for all fields.", report)
        self.assertIn("| Pressure | 1 | 1 (20.0%) | 1 | 0 | 1 | 0.44721 | N/A |", report)
        self.assertLess(report.index("| Pressure |"), report.index("[Raw nodal CSV]"))
        self.assertNotIn("worst_node", report)
        standalone = subprocess.run([
            sys.executable, str(REPORT.TOOLS / "compare_nodes/compare_nodes.py"),
            str(self.output("baseline")), str(self.output("candidate")),
            "--prefix", "result", "--steps", "1", "2",
        ], capture_output=True, check=False)
        self.assertEqual(standalone.returncode, 1)
        self.assertEqual(self.artifact("nodes.csv").read_bytes(), standalone.stdout)
        with self.artifact("nodes.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([row["step"] for row in rows], ["1", "2"])
        self.assertEqual(rows[0]["worst_node"], "4")
        self.assertEqual(rows[0]["rms_difference"], "0.4472135954999579")

    def test_links_byte_for_byte_performance_summaries_under_each_solver(self):
        filename = "performance_summary_20261220T000000Z.txt"
        for role in ROLES:
            self.vtu(role, 2)
            summary = self.output(role) / filename
            summary.write_bytes(summary.read_bytes().replace(b"\n", b"\r\n"))

        report = self.run_report(0)
        solver_runs = report.split("### Solver runs", 1)[1].split("### History comparison", 1)[0]
        baseline, candidate = solver_runs.split("- **Candidate:", 1)
        for role, details in zip(ROLES, (baseline, candidate)):
            with self.subTest(role=role):
                relative = f"{role}/{filename}"
                self.assertIn(f"[Performance summary](report-artifacts/example/{relative})", details)
                self.assertEqual(self.artifact(relative).read_bytes(),
                                 (self.output(role) / filename).read_bytes())

    def test_full_history_reports_warnings_and_nonfinite_at_unsampled_steps(self):
        self.vtu("baseline", 2)
        self.vtu("candidate", 2)
        self.case["history"] = {"step_summary": True, "nonlinear_count_atol": 1}
        (self.output("candidate") / "histor.dat").write_text(
            self.history_row(1, "nan") + WARNING + "\n" + self.history_row(2)
        )
        report = self.run_report(1)
        self.assertIn("--expect-steps 2 --step-summary --nonlinear-count-atol 1", report)
        self.assertIn("Selected steps: 2", report)
        self.assertIn(r"Max\_iterations warnings: 1 (1 differ)", report)
        self.assertIn("Non-finite residuals: 1", report)
        self.assertIn("candidate only", self.artifact("history.txt").read_text())

    def test_history_shows_matching_unconverged_solve_counts_at_unsampled_steps(self):
        failed = self.history_row(1, equation="FS").replace("[ 2 0 42 ]", "! 2 0 42 !")
        for role in ROLES:
            self.vtu(role, 2)
            (self.output(role) / "histor.dat").write_text(
                failed + self.history_row(2, equation="FS") + self.history_row(2, equation="MS")
            )

        report = self.run_report(0)
        self.assertIn("Selected steps: 2", report)
        self.assertIn("History differences: 0", report)
        for role in ROLES:
            self.assertIn(f"- {role}: 2 logged steps (1-2)\n"
                          "- FS: 2 nonlinear rows, 4 linear iterations, unconverged linear solves: 1\n"
                          "- MS: 1 nonlinear rows, 2 linear iterations, unconverged linear solves: 0",
                          report)

    def test_discovery_uses_only_directories_prefix_and_shared_steps(self):
        self.case["prefix"] = "flow.+"
        self.case["nodes"] = {"field_atol": {"Pressure": 1}}
        self.vtu("baseline", 1, prefix="flow.+")
        self.vtu("candidate", 1, prefix="flow.+", pressure=1.0)
        self.vtu("baseline", 2, prefix="flow.+")
        self.vtu("candidate", 3, prefix="flow.+")
        self.vtu("candidate", 2)
        nested = self.output("candidate") / "reference"
        nested.mkdir()
        (nested / "flow.+_002.vtu").touch()
        report = self.run_report(0)
        self.assertIn("Case outcome: passed", report)
        self.assertIn("Saved only in baseline: 2", report)
        self.assertIn("Saved only in candidate: 3", report)
        self.assertIn("Selected steps: 1", report)
        self.assertIn("--prefix flow.+ --field-atol Pressure=1", report)

    def test_preserves_csv_on_later_file_error_and_shows_missing_field(self):
        self.vtu("baseline", 1, extra=True)
        self.vtu("candidate", 1)
        self.vtu("baseline", 2)
        (self.output("candidate") / "result_002.vtu").write_text("not a VTU")
        report = self.run_report(2)
        self.assertIn("Nodal: comparison error", report)
        self.assertIn("field 'Extra' missing from candidate", report)
        self.assertIn("could not read VTU snapshot", report)
        self.assertIn("| Pressure | 1 |", report)
        self.assertNotIn("|  | 2 |", report)

    def test_incompatible_mesh_diagnostic(self):
        self.vtu("baseline", 2)
        self.vtu("candidate", 2, shifted=True)
        report = self.run_report(2)
        self.assertIn("comparator exited with status 2", report)
        self.assertIn("point coordinates/order differ", report)

    def test_missing_nodal_dependencies_are_a_comparison_error(self):
        for role in ROLES:
            self.vtu(role, 2)
        (self.root / "runs.json").write_text(json.dumps({"cases": [self.case]}))
        real_run = subprocess.run

        def run(command, **kwargs):
            if Path(command[1]).name == "compare_nodes.py":
                command = [command[0], "-I", "-S", *command[1:]]
            return real_run(command, **kwargs)

        with patch.object(sys, "argv", [str(SCRIPT), str(self.root)]), \
                patch.object(subprocess, "run", side_effect=run):
            self.assertEqual(REPORT.main(), 2)
        report = (self.root / "report.md").read_text()
        self.assertIn("Case outcome: comparison incomplete", report)
        self.assertIn("History: passed", report)
        self.assertIn("Nodal: comparison error", report)
        self.assertNotIn("Nodal: differences", report)
        self.assertIn("No module named 'meshio'", report)
        diagnostics = self.artifact("nodes.stderr.txt").read_text()
        self.assertIn("Install dependencies", diagnostics)
        self.assertNotIn("Traceback", diagnostics)

    @unittest.skipUnless(hasattr(signal, "SIGKILL"), "requires POSIX SIGKILL")
    def test_killed_nodal_comparator_is_reported_by_signal_name(self):
        self.vtu("baseline", 2)
        self.vtu("candidate", 2)
        (self.root / "runs.json").write_text(json.dumps({"cases": [self.case]}))
        real_run = subprocess.run

        def run(command, **kwargs):
            if Path(command[1]).name == "compare_nodes.py":
                return subprocess.CompletedProcess(command, -signal.SIGKILL)
            return real_run(command, **kwargs)

        with patch.object(sys, "argv", [str(SCRIPT), str(self.root)]), \
                patch.object(subprocess, "run", side_effect=run):
            self.assertEqual(REPORT.main(), 2)
        report = (self.root / "report.md").read_text()
        self.assertIn("Case outcome: comparison incomplete", report)
        self.assertIn("Nodal: comparison error.** comparator was killed by SIGKILL.", report)
        self.assertNotIn("status -9", report)
        self.assertIn("[Raw nodal CSV]", report)

    def test_matching_output_does_not_mark_active_or_unverified_run_passed(self):
        self.case["baseline"]["scheduler_state"] = "RUNNING"
        (self.output("candidate") / "performance_summary_20261220T000000Z.txt").unlink()
        self.vtu("baseline", 2)
        self.vtu("candidate", 2)
        report = self.run_report(1)
        self.assertIn("Baseline: running", report)
        self.assertIn("Candidate: unknown", report)
        self.assertIn("Case outcome: run completion not confirmed", report)
        self.assertIn("History: passed", report)
        self.assertIn("Nodal: passed", report)

    def test_stopped_early_and_scheduler_failure(self):
        self.write_run("baseline", "10.000", final=1)
        self.case["candidate"]["scheduler_state"] = "TIMEOUT"
        self.case["candidate"]["scheduler_reason"] = "wall time limit"
        self.vtu("baseline", 1)
        self.vtu("candidate", 1)
        report = self.run_report(1)
        self.assertIn("Baseline: stopped early", report)
        self.assertIn("Candidate: killed", report)
        self.assertIn("wall time limit", report)

    def test_pending_and_solver_crash_without_histories(self):
        self.case["baseline"]["scheduler_state"] = "PENDING"
        self.case["baseline"]["scheduler_reason"] = "Resources"
        candidate_log = self.output("candidate").parent / "slurm-123.out"
        with candidate_log.open("a") as stream:
            stream.write("[svMultiPhysics] ERROR: unhandled exception\n")
        for role in ROLES:
            (self.output(role) / "histor.dat").unlink()
            (self.output(role) / "performance_summary_20261220T000000Z.txt").unlink()
        report = self.run_report(2)
        self.assertIn("Baseline: pending", report)
        self.assertIn("Candidate: crashed", report)
        self.assertIn("History: not compared", report)
        self.assertIn("histor.dat", report)
        self.assertIn("Nodal: not compared", report)
        self.assertIn("no saved step is common", report)
        self.assertNotIn("[Performance summary]", report)
        self.assertFalse(self.artifact("baseline").exists())
        self.assertFalse(self.artifact("candidate").exists())

    def test_ambiguous_wall_time_requires_explicit_summary(self):
        original = self.output("baseline") / "performance_summary_20261220T000000Z.txt"
        stale = original.with_name("performance_summary_20261221T000000Z.txt")
        stale.write_text("  Solver wall time: 999.999 s\n")
        self.vtu("baseline", 2)
        self.vtu("candidate", 2)
        report = self.run_report(1)
        self.assertIn("Solver wall time: not available (multiple performance", report)
        self.assertNotIn("999.999", report)
        self.assertNotIn("[Performance summary](report-artifacts/example/baseline/", report)
        self.assertFalse(self.artifact("baseline").exists())
        selected = original.with_name("selected summary.txt")
        selected.write_bytes(original.read_bytes())
        self.case["baseline"]["performance_summary"] = selected.name
        report = self.run_report(0)
        self.assertIn("Solver wall time: 100.001 s", report)
        self.assertIn("[Performance summary](report-artifacts/example/baseline/selected%20summary.txt)",
                      report)
        self.assertEqual(self.artifact(f"baseline/{selected.name}").read_bytes(), selected.read_bytes())
        self.assertEqual(list(self.artifact("baseline").iterdir()),
                         [self.artifact(f"baseline/{selected.name}")])

    def test_explicit_attempt_log_and_mismatched_wall_time(self):
        baseline = self.output("baseline")
        self.case["baseline"]["slurm_log"] = "slurm-456.out"
        (baseline.parent / "slurm-456.out").write_text(f"{VERSION}\n  Started at: second\n")
        summary = baseline / "performance_summary_20261220T000000Z.txt"
        summary.write_text(summary.read_text() + "  Started at: first\n")
        self.vtu("baseline", 2)
        self.vtu("candidate", 2)
        report = self.run_report(1)
        self.assertIn("performance summary does not match the Slurm log attempt", report)
        self.assertNotIn("100.001 s", report)
        self.assertNotIn("[Performance summary](report-artifacts/example/baseline/", report)
        self.assertFalse(self.artifact("baseline").exists())

    def test_reports_every_case_in_manifest_order_even_after_missing_input(self):
        next_case: CaseFixture = {**self.case, "id": "aaa-case"}
        self.vtu("baseline", 2)
        self.vtu("candidate", 2)
        self.case["baseline"] = {"run_dir": "absent", "output_dir": "96-procs"}
        report = self.run_report(2, [self.case, next_case])
        self.assertIn("**Contents**\n\n- [example](#example)\n- [aaa-case](#aaa-case)\n\n## example",
                      report)
        self.assertLess(report.index("## example"), report.index("## aaa-case"))
        self.assertIn("Case outcome: passed", report)

    def test_report_footer_records_elapsed_generation_time(self):
        self.vtu("baseline", 2)
        self.vtu("candidate", 2)
        (self.root / "runs.json").write_text(json.dumps({"cases": [self.case]}))
        with (
            patch.object(sys, "argv", [str(SCRIPT), str(self.root)]),
            patch.object(REPORT, "perf_counter", side_effect=(42.0, 49.25)),
        ):
            self.assertEqual(REPORT.main(), 0)
        report = (self.root / "report.md").read_text()
        self.assertTrue(report.endswith("\n\n**Report generation time:** 7.25 s\n"))

    def test_invalid_manifest_still_produces_report(self):
        self.case["history"] = {"step_summary": True, "atol": 1}
        report = self.run_report(2)
        self.assertIn("history options do not match", report)

    def test_unknown_manifest_keys_are_rejected(self):
        for key in ("$schema", "typo"):
            with self.subTest(key=key):
                report = self.run_report(2, **{key: "unexpected"})
                self.assertIn(f"runs.json: unknown keys: {key}", report)

    def test_duplicate_case_ids_are_rejected_before_comparison(self):
        report = self.run_report(2, [self.case, self.case])
        self.assertIn("duplicate case id: example", report)
        self.assertFalse((self.root / "report-artifacts").exists())


if __name__ == "__main__":
    unittest.main()
