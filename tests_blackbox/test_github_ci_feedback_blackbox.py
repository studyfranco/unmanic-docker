"""Black-box tests for the Forgejo -> GitHub Actions CI feedback script and workflow."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".forgejo/scripts/fetch_github_ci.py"
WORKFLOW = ROOT / ".forgejo/workflows/github-ci-feedback.yml"
FAKE_TOKEN = "ghp_TEST_SECRET_TOKEN_9876543210"
COMMIT_SHA = "0123456789abcdef0123456789abcdef01234567"


def req(requirement):
    def decorate(test):
        test.requirement = requirement
        return test

    return decorate


def start_server(handler_cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


class GithubCiFeedbackBlackboxTests(unittest.TestCase):
    def run_script(self, args, env_overrides=None):
        env = os.environ.copy()
        env.pop("GITHUB_CI_TOKEN", None)
        env.pop("GITHUB_REPO", None)
        env.pop("GITHUB_SHA", None)
        if env_overrides:
            env.update(env_overrides)
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=20,
        )

    @req("REQ-D08")
    def test_partial_matrix_failure_and_skips_fail_with_full_diagnostics(self):
        runs_calls = {"count": 0}
        redirect_headers = {}

        class LogHostHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                redirect_headers["authorization"] = self.headers.get("Authorization")
                body = (
                    "2026-12-24T17:00:01Z Building svt-5fish\n"
                    f"2026-12-24T17:00:02Z leaked-value={FAKE_TOKEN}\n"
                    "2026-12-24T17:00:03Z ##[error]cmake exited with code 2\n"
                    "2026-12-24T17:00:04Z Build failed\n"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):  # noqa: A002
                return

        log_server, log_base = start_server(LogHostHandler)
        self.addCleanup(log_server.shutdown)
        self.addCleanup(log_server.server_close)

        class ApiHandler(BaseHTTPRequestHandler):
            def send_json(self, status, payload):
                data = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.headers.get("Authorization") != f"Bearer {FAKE_TOKEN}":
                    self.send_json(401, {"message": "bad credentials"})
                    return
                if self.path.startswith("/repos/studyfranco/unmanic-docker/actions/runs?"):
                    runs_calls["count"] += 1
                    if runs_calls["count"] == 1:
                        # Simulate push-mirror delay before the run appears.
                        self.send_json(200, {"total_count": 0, "workflow_runs": []})
                        return
                    status = "in_progress" if runs_calls["count"] == 2 else "completed"
                    conclusion = None if status == "in_progress" else "success"
                    self.send_json(
                        200,
                        {
                            "total_count": 1,
                            "workflow_runs": [
                                {
                                    "id": 1001,
                                    "name": "Docker",
                                    "workflow_id": 42,
                                    "event": "push",
                                    "head_branch": "master",
                                    "run_attempt": 1,
                                    "status": status,
                                    "conclusion": conclusion,
                                    "html_url": "https://github.com/studyfranco/unmanic-docker/actions/runs/1001",
                                }
                            ],
                        },
                    )
                    return
                if self.path == "/repos/studyfranco/unmanic-docker/actions/runs/1001/jobs?per_page=100":
                    self.send_json(
                        200,
                        {
                            "total_count": 3,
                            "jobs": [
                                {
                                    "id": 201,
                                    "name": "build-tools (svt-5fish)",
                                    "status": "completed",
                                    "conclusion": "failure",
                                    "html_url": "https://github.com/studyfranco/unmanic-docker/actions/runs/1001/job/201",
                                    "steps": [
                                        {"name": "Checkout repository", "status": "completed", "conclusion": "success"},
                                        {"name": "Build and publish successful tool", "status": "completed", "conclusion": "failure"},
                                        {"name": "Post summary", "status": "completed", "conclusion": "skipped"},
                                    ],
                                },
                                {
                                    "id": 202,
                                    "name": "build",
                                    "status": "completed",
                                    "conclusion": "success",
                                    "html_url": "https://github.com/studyfranco/unmanic-docker/actions/runs/1001/job/202",
                                    "steps": [
                                        {"name": "Resolve last-known-good tool images", "status": "completed", "conclusion": "success"},
                                        {"name": "Sign the published runtime digest", "status": "completed", "conclusion": "skipped"},
                                    ],
                                },
                                {
                                    "id": 203,
                                    "name": "optional-audit",
                                    "status": "completed",
                                    "conclusion": "skipped",
                                    "html_url": "https://github.com/studyfranco/unmanic-docker/actions/runs/1001/job/203",
                                    "steps": [],
                                },
                            ],
                        },
                    )
                    return
                if self.path == "/repos/studyfranco/unmanic-docker/check-runs/201/annotations?per_page=100":
                    self.send_json(
                        200,
                        [
                            {
                                "path": "Dockerfile",
                                "start_line": 120,
                                "annotation_level": "failure",
                                "message": f"Process completed with exit code 2 (token={FAKE_TOKEN})",
                            }
                        ],
                    )
                    return
                if self.path == "/repos/studyfranco/unmanic-docker/actions/jobs/201/logs":
                    self.send_response(302)
                    self.send_header("Location", f"{log_base}/signed-log/201.txt")
                    self.end_headers()
                    return
                self.send_json(404, {"message": f"unexpected path {self.path}"})

            def log_message(self, format, *args):  # noqa: A002
                return

        api_server, api_base = start_server(ApiHandler)
        self.addCleanup(api_server.shutdown)
        self.addCleanup(api_server.server_close)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "report"
            result = self.run_script(
                [
                    "--repo",
                    "studyfranco/unmanic-docker",
                    "--sha",
                    COMMIT_SHA,
                    "--api-base",
                    api_base,
                    "--output-dir",
                    str(out_dir),
                    "--mirror-timeout",
                    "5",
                    "--run-timeout",
                    "5",
                    "--poll-interval",
                    "0.05",
                ],
                {"GITHUB_CI_TOKEN": FAKE_TOKEN},
            )

            self.assertEqual(result.returncode, 1, msg=result.stdout + "\n" + result.stderr)
            self.assertGreaterEqual(runs_calls["count"], 3)
            # Cross-origin 302 MUST NOT forward Authorization header.
            self.assertIsNone(redirect_headers.get("authorization"))

            # Token MUST be redacted everywhere.
            combined_output = result.stdout + "\n" + result.stderr
            self.assertNotIn(FAKE_TOKEN, combined_output)
            self.assertIn("***REDACTED***", combined_output)

            # Stdout must clearly expose failure, partial matrix job, annotation, log line, and skips.
            self.assertIn("build-tools (svt-5fish)", result.stdout)
            self.assertIn("cmake exited with code 2", result.stdout)
            self.assertIn("Process completed with exit code 2", result.stdout)
            self.assertIn("optional-audit", result.stdout)
            self.assertIn("skipped", result.stdout.lower())
            self.assertIn("Sign the published runtime digest", result.stdout)

            # Structured JSON report and saved failure log file.
            report_path = out_dir / "github-ci-report.json"
            self.assertTrue(report_path.is_file())
            report_text = report_path.read_text(encoding="utf-8")
            self.assertNotIn(FAKE_TOKEN, report_text)
            report = json.loads(report_text)
            self.assertEqual(report["status"], "failure")
            self.assertEqual(report["summary"]["failed_jobs"], 1)
            self.assertEqual(report["summary"]["skipped_jobs"], 1)
            self.assertEqual(report["summary"]["skipped_steps"], 2)

            log_files = list((out_dir / "logs").glob("*.log"))
            self.assertEqual(len(log_files), 1)
            log_text = log_files[0].read_text(encoding="utf-8")
            self.assertNotIn(FAKE_TOKEN, log_text)
            self.assertIn("cmake exited with code 2", log_text)

    @req("REQ-D08")
    def test_success_with_skips_exits_zero_and_reports_skips(self):
        class ApiHandler(BaseHTTPRequestHandler):
            def send_json(self, status, payload):
                data = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path.startswith("/repos/studyfranco/unmanic-docker/actions/runs?"):
                    self.send_json(
                        200,
                        {
                            "total_count": 1,
                            "workflow_runs": [
                                {
                                    "id": 2001,
                                    "name": "Docker",
                                    "workflow_id": 42,
                                    "event": "pull_request",
                                    "head_branch": "master",
                                    "run_attempt": 1,
                                    "status": "completed",
                                    "conclusion": "success",
                                    "html_url": "https://github.com/studyfranco/unmanic-docker/actions/runs/2001",
                                }
                            ],
                        },
                    )
                    return
                if self.path == "/repos/studyfranco/unmanic-docker/actions/runs/2001/jobs?per_page=100":
                    self.send_json(
                        200,
                        {
                            "total_count": 1,
                            "jobs": [
                                {
                                    "id": 301,
                                    "name": "build",
                                    "status": "completed",
                                    "conclusion": "success",
                                    "html_url": "https://github.com/studyfranco/unmanic-docker/actions/runs/2001/job/301",
                                    "steps": [
                                        {"name": "Log in to GHCR", "status": "completed", "conclusion": "skipped"},
                                        {"name": "Build image", "status": "completed", "conclusion": "success"},
                                    ],
                                }
                            ],
                        },
                    )
                    return
                self.send_json(404, {"message": f"unexpected path {self.path}"})

            def log_message(self, format, *args):  # noqa: A002
                return

        api_server, api_base = start_server(ApiHandler)
        self.addCleanup(api_server.shutdown)
        self.addCleanup(api_server.server_close)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "report"
            result = self.run_script(
                [
                    "--repo",
                    "studyfranco/unmanic-docker",
                    "--sha",
                    COMMIT_SHA,
                    "--api-base",
                    api_base,
                    "--output-dir",
                    str(out_dir),
                    "--poll-interval",
                    "0.05",
                ],
                {"GITHUB_CI_TOKEN": FAKE_TOKEN},
            )
            self.assertEqual(result.returncode, 0, msg=result.stdout + "\n" + result.stderr)
            self.assertIn("Log in to GHCR", result.stdout)
            self.assertIn("skipped", result.stdout.lower())
            report = json.loads((out_dir / "github-ci-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "success")
            self.assertEqual(report["summary"]["skipped_steps"], 1)

    @req("REQ-D08")
    def test_missing_token_and_no_runs_timeout_fail_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = self.run_script(
                [
                    "--repo",
                    "studyfranco/unmanic-docker",
                    "--sha",
                    COMMIT_SHA,
                    "--output-dir",
                    tmp,
                ]
            )
            self.assertEqual(missing.returncode, 2)
            self.assertIn("GITHUB_CI_TOKEN", missing.stderr + missing.stdout)

        class EmptyApiHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                data = json.dumps({"total_count": 0, "workflow_runs": []}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format, *args):  # noqa: A002
                return

        api_server, api_base = start_server(EmptyApiHandler)
        self.addCleanup(api_server.shutdown)
        self.addCleanup(api_server.server_close)

        with tempfile.TemporaryDirectory() as tmp:
            timeout_res = self.run_script(
                [
                    "--repo",
                    "studyfranco/unmanic-docker",
                    "--sha",
                    COMMIT_SHA,
                    "--api-base",
                    api_base,
                    "--output-dir",
                    tmp,
                    "--mirror-timeout",
                    "0.2",
                    "--poll-interval",
                    "0.05",
                ],
                {"GITHUB_CI_TOKEN": FAKE_TOKEN},
            )
            self.assertEqual(timeout_res.returncode, 2)
            self.assertIn("No GitHub Actions workflow runs", timeout_res.stderr + timeout_res.stdout)

    @req("REQ-D08")
    def test_forgejo_workflow_uses_secret_script_and_always_uploads_artifact(self):
        self.assertTrue(WORKFLOW.is_file(), "Missing .forgejo/workflows/github-ci-feedback.yml")
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^  push:$")
        self.assertRegex(text, r"(?m)^  workflow_dispatch:$")
        self.assertIn("runs-on: python", text)
        self.assertIn("secrets.TOKEN_CI_GITHUB", text)
        self.assertIn("--api-base https://api.github.com", text)
        self.assertIn("permissions:", text)
        self.assertIn(".forgejo/scripts/fetch_github_ci.py", text)
        self.assertIn("python3 -uB", text)
        self.assertIn("--min-runs 6", text)
        self.assertIn("if: always()", text)
        self.assertIn("path: forgejo-ci-report", text)
        self.assertNotIn(".forgejo-ci-report", text)
        self.assertIn("github-ci-report", text)
        # Never disable strict TLS or leak the token via echo.
        self.assertNotIn("echo \"$GITHUB_CI_TOKEN\"", text)
        self.assertNotIn("echo $GITHUB_CI_TOKEN", text)
        self.assertIsNone(re.search(r"curl\s+[^|\n]*-k\b", text))

    @req("REQ-D08")
    def test_ignores_forgejo_github_api_url_and_rejects_unsafe_inputs(self):
        forgejo_hits = {"count": 0}

        class DecoyForgejoHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                forgejo_hits["count"] += 1
                self.send_response(200)
                self.end_headers()

            def log_message(self, format, *args):  # noqa: A002
                return

        class RealApiHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                data = json.dumps(
                    {
                        "total_count": 1,
                        "workflow_runs": [
                            {
                                "id": 3001,
                                "name": "Docker",
                                "workflow_id": 42,
                                "event": "push",
                                "head_branch": "master",
                                "run_attempt": 1,
                                "status": "completed",
                                "conclusion": "success",
                                "html_url": "https://github.com/studyfranco/unmanic-docker/actions/runs/3001",
                            }
                        ],
                    }
                ).encode("utf-8")
                if "/jobs" in self.path:
                    data = json.dumps({"total_count": 0, "jobs": []}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format, *args):  # noqa: A002
                return

        decoy_server, decoy_base = start_server(DecoyForgejoHandler)
        self.addCleanup(decoy_server.shutdown)
        self.addCleanup(decoy_server.server_close)
        real_server, real_base = start_server(RealApiHandler)
        self.addCleanup(real_server.shutdown)
        self.addCleanup(real_server.server_close)

        with tempfile.TemporaryDirectory() as tmp:
            # Pre-existing GITHUB_API_URL (injected by Forgejo runner) MUST NOT be used.
            ok_res = self.run_script(
                [
                    "--repo",
                    "studyfranco/unmanic-docker",
                    "--sha",
                    COMMIT_SHA,
                    "--output-dir",
                    tmp,
                    "--poll-interval",
                    "0.05",
                ],
                {
                    "GITHUB_CI_TOKEN": FAKE_TOKEN,
                    "GITHUB_API_URL": decoy_base,
                    "GITHUB_CI_API_URL": real_base,
                },
            )
            self.assertEqual(ok_res.returncode, 0, msg=ok_res.stdout + "\n" + ok_res.stderr)
            self.assertEqual(forgejo_hits["count"], 0)

            # Plain HTTP to non-loopback host must be rejected.
            http_res = self.run_script(
                [
                    "--repo",
                    "studyfranco/unmanic-docker",
                    "--sha",
                    COMMIT_SHA,
                    "--api-base",
                    "http://example.com",
                    "--output-dir",
                    tmp,
                ],
                {"GITHUB_CI_TOKEN": FAKE_TOKEN},
            )
            self.assertEqual(http_res.returncode, 2)
            self.assertIn("https required", http_res.stderr)

            # Dot segments in repo name must be rejected.
            for bad_repo in ("../user", "owner/..", "./repo", "owner/."):
                bad_res = self.run_script(
                    [
                        "--repo",
                        bad_repo,
                        "--sha",
                        COMMIT_SHA,
                        "--api-base",
                        real_base,
                        "--output-dir",
                        tmp,
                    ],
                    {"GITHUB_CI_TOKEN": FAKE_TOKEN},
                )
                self.assertEqual(bad_res.returncode, 2, msg=f"repo={bad_repo} should fail")

    @req("REQ-D08")
    def test_min_runs_waits_for_multiple_workflows_and_falls_back_on_timeout(self):
        calls = {"count": 0}

        class MultiRunHandler(BaseHTTPRequestHandler):
            def send_json(self, status, payload):
                data = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path.startswith("/repos/studyfranco/unmanic-docker/actions/runs?"):
                    calls["count"] += 1
                    runs = [
                        {
                            "id": 4001,
                            "name": "Docker",
                            "workflow_id": 1,
                            "event": "push",
                            "head_branch": "master",
                            "run_attempt": 1,
                            "status": "completed",
                            "conclusion": "success",
                            "html_url": "https://github.com/studyfranco/unmanic-docker/actions/runs/4001",
                        }
                    ]
                    if calls["count"] >= 2:
                        runs.append(
                            {
                                "id": 4002,
                                "name": "Tool SVT-AV1 HDR",
                                "workflow_id": 2,
                                "event": "push",
                                "head_branch": "master",
                                "run_attempt": 1,
                                "status": "completed",
                                "conclusion": "success",
                                "html_url": "https://github.com/studyfranco/unmanic-docker/actions/runs/4002",
                            }
                        )
                    self.send_json(200, {"total_count": len(runs), "workflow_runs": runs})
                    return
                if "/jobs" in self.path:
                    self.send_json(200, {"total_count": 0, "jobs": []})
                    return
                self.send_json(404, {"message": f"unexpected path {self.path}"})

            def log_message(self, format, *args):  # noqa: A002
                return

        server, api_base = start_server(MultiRunHandler)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        with tempfile.TemporaryDirectory() as tmp:
            # Progressive discovery: 1 run then 2 runs with --min-runs 2.
            res = self.run_script(
                [
                    "--repo", "studyfranco/unmanic-docker",
                    "--sha", COMMIT_SHA,
                    "--api-base", api_base,
                    "--output-dir", tmp,
                    "--mirror-timeout", "5",
                    "--run-timeout", "5",
                    "--poll-interval", "0.05",
                    "--min-runs", "2",
                ],
                {"GITHUB_CI_TOKEN": FAKE_TOKEN},
            )
            self.assertEqual(res.returncode, 0, msg=res.stdout + "\n" + res.stderr)
            self.assertGreaterEqual(calls["count"], 2)
            report = json.loads((Path(tmp) / "github-ci-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["total_runs"], 2)

            # Fallback gracefully after mirror timeout when fewer than --min-runs appear.
            partial = self.run_script(
                [
                    "--repo", "studyfranco/unmanic-docker",
                    "--sha", COMMIT_SHA,
                    "--api-base", api_base,
                    "--output-dir", tmp,
                    "--mirror-timeout", "0.15",
                    "--run-timeout", "2",
                    "--poll-interval", "0.05",
                    "--min-runs", "5",
                ],
                {"GITHUB_CI_TOKEN": FAKE_TOKEN},
            )
            self.assertEqual(partial.returncode, 0, msg=partial.stdout + "\n" + partial.stderr)
            self.assertIn("Proceeding with 2/5", partial.stdout)

            # Invalid --min-runs fails loudly with exit code 2.
            invalid = self.run_script(
                [
                    "--repo", "studyfranco/unmanic-docker",
                    "--sha", COMMIT_SHA,
                    "--api-base", api_base,
                    "--output-dir", tmp,
                    "--min-runs", "0",
                ],
                {"GITHUB_CI_TOKEN": FAKE_TOKEN},
            )
            self.assertEqual(invalid.returncode, 2)
            self.assertIn("--min-runs", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
