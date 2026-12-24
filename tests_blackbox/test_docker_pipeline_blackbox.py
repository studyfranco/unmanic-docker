"""Exercise the Docker pipeline contracts without a Docker daemon."""

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = (ROOT / "Dockerfile").read_text()
WORKFLOW = (ROOT / ".github/workflows/docker-publish.yml").read_text()
HELPER = ROOT / "scripts/docker_build_tool.sh"
SOURCES = {
    "SVT_HDR_SRC": ("svt-hdr", "svt-hdr-dist"),
    "SVT_ESSENTIAL_SRC": ("svt-essential", "svt-essential-dist"),
    "SVT_5FISH_SRC": ("svt-5fish", "svt-5fish-dist"),
    "SVT_TRITIUM_SRC": ("svt-tritium", "svt-tritium-dist"),
    "METRICS_SRC": ("metrics-builder", "metrics-dist"),
}


def req(requirement):
    def decorate(test):
        test.requirement = requirement
        return test

    return decorate


def docker_stages():
    matches = list(re.finditer(r"^FROM (\S+) AS (\S+)\s*$", DOCKERFILE, re.M))
    ends = [stage.start() for stage in matches[1:]] + [len(DOCKERFILE)]
    return {
        stage[2]: (stage[1], DOCKERFILE[stage.end() : end])
        for stage, end in zip(matches, ends, strict=True)
    }


def workflow_jobs():
    jobs = {}
    name = None
    for line in WORKFLOW.split("jobs:\n", 1)[1].splitlines():
        match = re.fullmatch(r"  ([\w-]+):", line)
        if match:
            name = match[1]
            if name in jobs:
                raise ValueError(f"Duplicate workflow job {name}")
            jobs[name] = []
        elif name:
            jobs[name].append(line)
    return {name: "\n".join(lines) for name, lines in jobs.items()}


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.bin = self.directory / "bin"
        self.bin.mkdir()
        self.out = self.directory / "out"
        self.env = {
            **os.environ,
            "BUILD_OUTPUT_DIR": str(self.out),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
        }

    def mock(self, name, script):
        path = self.bin / name
        path.write_text("#!/usr/bin/env bash\nset -eu\n" + textwrap.dedent(script))
        path.chmod(0o755)

    def shell(self, args, **env):
        return subprocess.run(
            args, cwd=self.directory, env={**self.env, **env},
            capture_output=True, text=True, timeout=15, check=False,
        )

    def build(self, tool, *args, **env):
        result = self.shell([HELPER, tool, *args], **env)
        return result, json.loads((self.out / "build-status.json").read_text())


class DockerPipelineTests(Sandbox):
    @req("REQ-D01")
    def test_all_encoders_have_distinct_sources_and_destinations(self):
        stages = docker_stages()
        self.assertRegex(stages["runtime"][1], r"apt-get install -y svt-av1\b")
        self.assertIn("SvtAv1EncApp", stages["runtime"][1])
        for stage, repo in {
            "svt-hdr": "juliobbv-p/svt-av1-hdr",
            "svt-essential": "nekotrix/SVT-AV1-Essential",
            "svt-5fish": "5fish/SVT-AV1",
            "svt-tritium": "Uranite/svt-av1-tritium",
        }.items():
            with self.subTest(stage=stage):
                self.assertEqual(stages[stage][0], "svt-base")
                self.assertIn(f"https://github.com/{repo}.git", stages[stage][1])
                fork = stage.removeprefix("svt-")
                self.assertIn(
                    f"from={stage}-dist,source=/out,target=/tmp/tools/{fork}", stages["runtime"][1]
                )
        self.assertIn("SvtScdEssential SvtFgEssential", stages["svt-essential"][1])

    @req("REQ-D01")
    def test_fork_helper_detects_both_dovi_flags_and_cmake_fallback(self):
        self.mock("git", r"""
            repo=$(( $# - 1 ))
            dest=${!#}
            if [[ ${!repo} == *hdr10plus_tool.git ]]; then
                mkdir -p "$dest/hdr10plus"
                exit 0
            fi
            mkdir -p "$dest/Build/linux" "$dest/Source/App"
            printf 'option(LIBDOVI_FOUND "dovi" OFF)\noption(LIBHDR10PLUS_RS_FOUND "hdr" OFF)\n' \
                > "$dest/Source/App/CMakeLists.txt"
            printf '%s\n' 'list(APPEND LIBDOVI_LIBRARY "-l${BASE}${SUFFIX}")' \
                >> "$dest/Source/App/CMakeLists.txt"
            touch "$dest/CMakeLists.txt"
            cat > "$dest/Build/linux/build.sh" <<'SH'
            #!/usr/bin/env bash
            set -eu
            if [[ $1 == --help ]]; then
                printf '%s\n' "$FORK_HELP"
                exit 0
            fi
            printf '%s\n' "$@" > "$FLAG_LOG"
            cd ../..
            grep -Fq -- '-l:lib${BASE}${SUFFIX}' Source/App/CMakeLists.txt
            mkdir -p Bin/Release
            printf '#!/bin/sh\nexit 0\n' > Bin/Release/SvtAv1EncApp
            SH
            chmod +x "$dest/Build/linux/build.sh"
        """)
        self.mock("cargo", r"""
            for arg; do
                if [[ $arg == --libdir=* ]]; then
                    lib=${arg#--libdir=}
                    mkdir -p "$lib"
                    touch "$lib/libhdr10plus-rs.so.2"
                    exit 0
                fi
            done
            exit 8
        """)
        self.mock("pkg-config", "exit 0\n")
        self.mock("patchelf", "exit 0\n")
        flag_log = self.directory / "flags"
        for help_text, flags in (
            ("   --enable-dovi, Dolby Vision\n  --enable-hdr10plus, HDR10+", ["--enable-dovi", "--enable-hdr10plus"]),
            ("   --enable-libdovi, Dolby Vision\n  enable-hdr10plus", ["--enable-libdovi", "--enable-hdr10plus"]),
            ("Usage: build.sh", ["--", "-DLIBDOVI_FOUND=ON", "-DLIBHDR10PLUS_RS_FOUND=ON"]),
        ):
            with self.subTest(help_text=help_text):
                result, status = self.build(
                    "svt-5fish", "mock-svt", FORK_HELP=help_text, FLAG_LOG=str(flag_log), ALLOW_FORK_FAILURE="0",
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(status["status"], "success")
                self.assertEqual(flag_log.read_text().splitlines()[-len(flags):], flags)
                self.assertTrue(os.access(self.out / "SvtAv1EncApp", os.X_OK))

    @req("REQ-D02")
    def test_metrics_stage_exports_two_independent_commands(self):
        base, stage = docker_stages()["metrics-builder"]
        self.assertRegex(base, r"^rust:1(?:[.-]|$)")
        self.assertIn("libfontconfig1-dev", stage)
        self.assertIn("libfontconfig1", docker_stages()["runtime"][1])
        self.assertIn("--no-default-features", HELPER.read_text())
        self.assertIn("ARG ALLOW_FORK_FAILURE", stage)
        self.assertIn("tools/av1-bench-metrics/Cargo.toml tools/av1-bench-metrics/Cargo.lock", stage)
        self.assertIn("docker_build_tool.sh metrics-builder", stage)
        self.mock("cargo", r"""
            printf '%s\n' "$*" >> "$CARGO_CALLS"
            case "$1" in
                build)
                    test "$2 $3" = '--locked --release'
                    if [[ $FAIL_TOOL == av1-bench-metrics ]]; then
                        echo 'mock av1-bench-metrics compilation failed' >&2
                        exit 23
                    fi
                    mkdir -p "$CARGO_TARGET_DIR/release"
                    touch "$CARGO_TARGET_DIR/release/av1-bench-metrics"
                    ;;
                install)
                    test "$2" = '--locked'
                    if [[ $FAIL_TOOL == ssimulacra2_rs ]]; then
                        echo 'mock ssimulacra2_rs installation failed' >&2
                        exit 24
                    fi
                    while [[ $1 != --root ]]; do shift; done
                    mkdir -p "$2/bin"
                    touch "$2/bin/ssimulacra2_rs"
                    ;;
                *) exit 99 ;;
            esac
        """)
        calls = self.directory / "calls"
        tools = ("av1-bench-metrics", "ssimulacra2_rs")
        cases = [
            ("", "0", 0), (tools[0], "1", 0), (tools[1], "1", 0),
            (tools[0], "0", 23), (tools[1], "0", 24),
        ]
        for index, (failed, allow, code) in enumerate(cases):
            with self.subTest(failed=failed, allow=allow):
                self.out = self.directory / f"out-{index}"
                self.env["BUILD_OUTPUT_DIR"] = str(self.out)
                calls.write_text("")
                result, status = self.build(
                    "metrics-builder", "/src/Cargo.toml", "0.5.2",
                    FAIL_TOOL=failed, CARGO_CALLS=str(calls), ALLOW_FORK_FAILURE=allow,
                )
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(len(calls.read_text().splitlines()), 2)
                self.assertEqual(status["status"], "failed" if failed else "success")
                self.assertEqual([entry["tool"] for entry in status["tools"]], list(tools))
                for entry in status["tools"]:
                    name = entry["tool"]
                    self.assertEqual(entry["status"], "failed" if name == failed else "success")
                    self.assertEqual(os.access(self.out / name, os.X_OK), name != failed)
                    if name == failed:
                        self.assertIn(f"mock {name}", entry["error_tail"])

    @req("REQ-D03")
    def test_failing_fork_records_error_and_respects_failure_policy(self):
        self.assertRegex(DOCKERFILE, r"(?m)^ARG ALLOW_FORK_FAILURE=1$")
        self.assertRegex(docker_stages()["svt-base"][1], r"(?m)^ARG ALLOW_FORK_FAILURE$")
        self.mock("git", r"""
            for i in {1..50}; do echo "earlier diagnostic $i"; done
            printf 'fatal: "upstream unavailable"\\n\n' >&2
            exit 37
        """)
        for allow, code in (("1", 0), ("0", 37)):
            with self.subTest(allow=allow):
                result, report = self.build("svt-tritium", "mock-upstream", ALLOW_FORK_FAILURE=allow)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["tool"], "svt-tritium")
                self.assertEqual(report["exit_code"], 37)
                self.assertIn('fatal: "upstream unavailable"', report["error_tail"])
                self.assertNotIn("earlier diagnostic 1\n", report["error_tail"])
                self.assertIn("svt-tritium build failed", result.stderr)
                self.assertEqual(list(self.out.iterdir()), [self.out / "build-status.json"])

    @req("REQ-D04")
    def test_each_local_source_has_an_override_and_thin_alias(self):
        stages = docker_stages()
        global_args = DOCKERFILE.split("\nFROM ", 1)[0]
        for arg, (local, alias) in SOURCES.items():
            with self.subTest(arg=arg):
                self.assertIn(f"ARG {arg}={local}\n", global_args)
                self.assertEqual(stages[alias][0], "${" + arg + "}")
                self.assertEqual(stages[alias][1].strip(), "")

    @req("REQ-D05")
    def test_runtime_installs_available_tools_and_merges_statuses(self):
        staging = self.directory / "stage"
        prefix = self.directory / "opt/svt-av1"
        binaries = self.directory / "usr/local/bin"
        binaries.mkdir(parents=True)
        for fork in ("hdr", "essential", "5fish", "tritium", "metrics"):
            source = staging / fork
            source.mkdir(parents=True)
            report = {"tool": f"svt-{fork}", "status": "success"}
            if fork == "hdr":
                report["status"] = "failed"
            elif fork == "metrics":
                report = {"tool": "metrics-builder", "status": "failed", "tools": [
                    {"tool": "av1-bench-metrics", "status": "success"},
                    {"tool": "ssimulacra2_rs", "status": "failed", "error_tail": "mock failure"},
                ]}
                (source / "av1-bench-metrics").write_text("metric binary")
                (source / "av1an").write_text("unexpected artifact")
            else:
                (source / "SvtAv1EncApp").write_text(fork)
                if fork == "essential":
                    (source / "SvtScdEssential").touch()
                    (source / "SvtFgEssential").touch()
                    (source / "lib").mkdir()
                    (source / "lib/libhdr10plus-rs.so.2").touch()
            (source / "build-status.json").write_text(json.dumps(report))
        (binaries / "av1an").write_text("existing av1an")

        runtime = docker_stages()["runtime"][1]
        shell_body = re.search(r"<<'SH'\n(.*?)\nSH\n", runtime, re.S)[1]
        shell_body = shell_body.replace("/tmp/tools", str(staging)).replace("/opt/svt-av1", str(prefix))
        shell_body = shell_body.replace("/usr/local/bin", str(binaries))
        result = self.shell(["sh", "-c", shell_body])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((binaries / "av1an").read_text(), "existing av1an")
        self.assertEqual((binaries / "av1-bench-metrics").read_text(), "metric binary")
        self.assertFalse((binaries / "ssimulacra2_rs").exists())
        self.assertFalse((prefix / "hdr/SvtAv1EncApp").exists())
        for fork in ("essential", "5fish", "tritium"):
            self.assertEqual((prefix / fork / "SvtAv1EncApp").read_text(), fork)
        self.assertTrue((prefix / "essential/SvtScdEssential").is_file())
        self.assertTrue((prefix / "essential/SvtFgEssential").is_file())
        self.assertTrue((prefix / "essential/lib/libhdr10plus-rs.so.2").is_file())
        report = json.loads((prefix / "build-manifest.json").read_text())
        self.assertEqual(
            {tool["tool"]: tool["status"] for tool in report["tools"]},
            {"svt-hdr": "failed", "svt-essential": "success", "svt-5fish": "success",
             "svt-tritium": "success", "av1-bench-metrics": "success", "ssimulacra2_rs": "failed"},
        )
        (binaries / "av1-bench-metrics").write_text("existing file")
        result = self.shell(["sh", "-c", shell_body])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((binaries / "av1-bench-metrics").read_text(), "existing file")

    @req("REQ-D06")
    def test_workflow_orders_strict_validation_isolated_matrix_and_publish(self):
        jobs = workflow_jobs()
        self.assertEqual(list(jobs), ["validate", "build"])
        self.assertNotRegex(WORKFLOW, r"continue-on-error:\s*true|\|\|\s*true")
        self.assertRegex(WORKFLOW, r"(?m)^concurrency:$")
        self.assertRegex(WORKFLOW, r"(?m)^  cancel-in-progress: true$")
        self.assertRegex(WORKFLOW, r"(?m)^  workflow_dispatch:$")
        validate = jobs["validate"]
        self.assertNotRegex(validate, r"(?m)^\s+(?:if|continue-on-error):|set\s+\+e|\|\|\s*:")
        for command in (
            "cargo fmt --manifest-path tools/av1-bench-metrics/Cargo.toml -- --check",
            "cargo test --locked --manifest-path tools/av1-bench-metrics/Cargo.toml",
            "python3 -B tests_blackbox/test_docker_pipeline_blackbox.py -v",
            "bash scripts/verify_req_traceability.sh",
        ):
            self.assertIn(f"run: {command}", validate)
        final = jobs["build"]
        self.assertRegex(final, r"(?m)^    needs: \[validate\]$")
        self.assertIn("ignore-error=true", final)
        self.assertLess(final.index("imagetools inspect"), final.index("push: ${{"))
        self.assertLess(final.index("push: ${{"), final.index("cosign sign --yes"))
        self.assertIn("build-args: ${{ steps.tool-sources.outputs.args }}", final)

        reusable = (ROOT / ".github/workflows/reusable-build-tool.yml").read_text()
        self.assertIn("workflow_call:", reusable)
        self.assertIn("target: ${{ inputs.tool }}", reusable)
        self.assertIn("build-args: ALLOW_FORK_FAILURE=0", reusable)
        self.assertIn(":tool-${TOOL}", reusable)
        self.assertIn("ignore-error=true", reusable)
        self.assertNotRegex(reusable, r"continue-on-error:\s*true|\|\|\s*true")

        tool_workflows = {
            "svt-hdr": "build-svt-hdr.yml",
            "svt-essential": "build-svt-essential.yml",
            "svt-5fish": "build-svt-5fish.yml",
            "svt-tritium": "build-svt-tritium.yml",
            "metrics-builder": "build-metrics.yml",
        }
        self.assertCountEqual(tool_workflows.keys(), [source[0] for source in SOURCES.values()])
        for tool, filename in tool_workflows.items():
            text = (ROOT / ".github/workflows" / filename).read_text()
            self.assertRegex(text, r"(?m)^  workflow_dispatch:$")
            self.assertRegex(text, r"(?m)^concurrency:$")
            self.assertRegex(text, r"(?m)^  cancel-in-progress: true$")
            self.assertIn("uses: ./.github/workflows/reusable-build-tool.yml", text)
            self.assertIn(f"tool: {tool}", text)
            self.assertNotRegex(text, r"continue-on-error:\s*true|\|\|\s*true")

    @req("REQ-D06")
    def test_lkg_lookup_pins_existing_images_and_leaves_local_defaults_for_missing_tags(self):
        self.mock("docker", r"""
            printf '%s\n' "$*" >> "$DOCKER_CALLS"
            case "$4" in
                *:tool-svt-hdr|*:tool-metrics-builder) printf 'sha256:%064d\n' 0 ;;
                *) echo 'manifest unknown' >&2; exit 1 ;;
            esac
        """)
        script = re.search(
            r"(?m)^        id: tool-sources\n        shell: bash\n        run: \|\n((?:^ {10}.*\n)+)",
            workflow_jobs()["build"],
        )[1]
        output = self.directory / "github-output"
        calls = self.directory / "docker-calls"
        result = self.shell(
            ["bash", "-eo", "pipefail", "-c", textwrap.dedent(script)],
            REGISTRY="ghcr.io", IMAGE_NAME="Owner/Repo", GITHUB_OUTPUT=str(output), DOCKER_CALLS=str(calls),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls.read_text().splitlines()), 5)
        digest = "sha256:" + "0" * 64
        self.assertEqual(output.read_text().splitlines(), [
            "args<<EOF", f"SVT_HDR_SRC=ghcr.io/owner/repo@{digest}",
            f"METRICS_SRC=ghcr.io/owner/repo@{digest}", "EOF",
        ])
        self.assertIn("Using the local svt-5fish stage", result.stderr)

    @req("REQ-D07")
    def test_hygiene_and_existing_startup_contract(self):
        self.assertEqual(sorted(path.name for path in ROOT.glob("*.md")), ["README.md"])
        working_markdown = re.compile(
            r"(?:RESEARCH_BRIEF|AGENT_NOTES|BENCHMARK_.*|.*_REPORT|.*_COMPARISON.*|"
            r".*_CONVERGENCE.*|PLAN|TODO)\.md$", re.I,
        )
        self.assertEqual([
            path.relative_to(ROOT) for path in ROOT.rglob("*.md")
            if not {".git", "target", "vendor", "node_modules"}.intersection(path.parts)
            and working_markdown.fullmatch(path.name)
        ], [])
        self.assertIn(
            "/tools/av1-bench-metrics/target/", (ROOT / ".gitignore").read_text().splitlines()
        )
        self.assertTrue((ROOT / "tools/av1-bench-metrics/Cargo.lock").is_file())
        runtime = docker_stages()["runtime"][1]
        self.assertIn("adduser --system --no-create-home", runtime)
        self.assertIn("--ingroup unmanic unmanic", runtime)
        self.assertIn("EXPOSE 8888/tcp", runtime)
        self.assertIn('CMD ["/entrypoint.sh"]', runtime)
        self.assertIn('exec gosu "unmanic" "/run.sh"', (ROOT / "entrypoint.sh").read_text())
        self.assertIn("/usr/local/bin/unmanic", (ROOT / "run.sh").read_text())
        self.assertNotRegex(DOCKERFILE + WORKFLOW + HELPER.read_text(), r"/home/[^/\s]+|/root/")


if __name__ == "__main__":
    unittest.main()
