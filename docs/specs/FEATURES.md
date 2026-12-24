# Track C feature specifications

## REQ-D01 — SVT-AV1 encoder availability

```gherkin
Feature: Select any of the five SVT-AV1 builds
  Scenario: All encoder builds succeed
    Given the Debian svt-av1 package and the four source builds are available
    When the runtime image is assembled
    Then the Debian mainline encoder is present at /usr/bin/SvtAv1EncApp
    And SvtAv1EncApp is present in /opt/svt-av1/hdr, /opt/svt-av1/essential, /opt/svt-av1/5fish, and /opt/svt-av1/tritium
    And SvtScdEssential and SvtFgEssential are present in /opt/svt-av1/essential

  Scenario: A fork changes its Dolby Vision build option
    Given the cloned source advertises enable-libdovi or enable-dovi and enable-hdr10plus
    When the fork build helper configures the encoder
    Then it selects the advertised Dolby Vision option and enables HDR10+ support
```

## REQ-D02 — Independent perceptual metrics builds

```gherkin
Feature: Build both metrics commands in metrics-builder
  Scenario: Both builds succeed
    Given a Rust toolchain supporting edition 2024 and the repository Cargo.lock
    When metrics-builder runs
    Then it builds tools/av1-bench-metrics with --locked --release and exports /out/av1-bench-metrics
    And it independently installs and exports /out/ssimulacra2_rs

  Scenario Outline: One metrics build fails in a resilient build
    Given ALLOW_FORK_FAILURE is 1 and <tool> fails to compile
    When metrics-builder runs
    Then <survivor> is still built and exported
    And build-status.json records each metrics command's result
    And the runtime image can still be assembled

    Examples:
      | tool              | survivor          |
      | av1-bench-metrics | ssimulacra2_rs      |
      | ssimulacra2_rs    | av1-bench-metrics  |
```

## REQ-D03 — Component failure policies

```gherkin
Feature: Isolate fork and metrics build failures
  Scenario: A tool fails with the default ALLOW_FORK_FAILURE=1
    Given an upstream clone or compile command returns a nonzero exit code
    When the tool build finishes
    Then the failure is logged and its /out/build-status.json reports status "failed" with an error tail
    And the tool build exits with code 0

  Scenario: A tool fails in a strict CI workflow
    Given ALLOW_FORK_FAILURE is 0
    When any command required to build the tool fails
    Then that tool workflow fails and its last-known-good GHCR tag is preserved
    And the other tool workflows can finish
    And both metrics builds are attempted when the failed workflow is metrics-builder
```

## REQ-D04 — Pluggable tool sources

```gherkin
Feature: Resolve artifact sources through alias stages
  Scenario: CI finds a last-known-good tool tag
    Given docker buildx imagetools inspect resolves a GHCR tool-<tool> tag
    When CI supplies the image reference through SVT_HDR_SRC, SVT_ESSENTIAL_SRC, SVT_5FISH_SRC, SVT_TRITIUM_SRC, or METRICS_SRC
    Then the matching -dist alias reads /out from the resolved image

  Scenario: A tool has no resolved image
    Given the tool source build argument is omitted
    When Docker resolves its -dist alias
    Then the matching local stage supplies /out
```

## REQ-D05 — Artifact installation and build manifest

```gherkin
Feature: Assemble runtime tools and record their status
  Scenario: Only some artifacts are available
    Given each source exports a status file and successful tools export binaries under /out
    When the runtime image is assembled
    Then fork artifacts go to their respective /opt/svt-av1 directories
    And only av1-bench-metrics and ssimulacra2_rs may be installed under /usr/local/bin from metrics-builder
    And an existing file at either metrics destination is protected
    And /opt/svt-av1/build-manifest.json includes the fork and metrics build statuses
```

## REQ-D06 — Strict validation and independent per-tool release workflows

```gherkin
Feature: Validate strictly, build each tool independently, and publish the runtime image
  Scenario: Validation fails
    Given the validation job checks formatting, runs locked Cargo tests and the black-box suite, and verifies requirement traceability
    When any validation check fails
    Then the strict validation job fails and the runtime build job does not run

  Scenario: Each tool builds in its own independent workflow
    Given five per-tool workflows call the reusable tool builder with ALLOW_FORK_FAILURE=0
    When any single tool workflow fails or is re-run via workflow_dispatch
    Then its last-known-good GHCR tag is preserved
    And the other four tool workflows and the runtime build continue independently
    And the runtime build checks all five GHCR tool tags with docker buildx imagetools inspect before building
    And on a publish event it pushes the runtime image and signs its digest with cosign
```

## REQ-D07 — Supply-chain and runtime hygiene

```gherkin
Feature: Retain locked dependencies and the Unmanic startup contract
  Scenario: Build and start the runtime image
    Given the metrics lockfile is retained and its target directory is ignored
    When the configured Docker build completes
    Then temporary build caches are kept out of the runtime image
    And the runtime creates the unmanic user and preserves entrypoint.sh and run.sh
    And startup launches Unmanic as that user and exposes port 8888/tcp
    And project paths do not depend on a developer's home directory

  Scenario: Inspect repository Markdown
    Given the Track C documentation is indexed under docs
    When the repository is checked for working Markdown and root Markdown
    Then no working Markdown files are present and README.md is the sole root Markdown file
```

## REQ-D08 — Automatic Forgejo feedback for mirrored GitHub Actions CI

```gherkin
Feature: Report GitHub Actions results, skips, and failure logs in Forgejo CI
  Scenario: A mirrored run finishes with a partial matrix failure and skipped items
    Given a GitHub repository mirror runs a workflow for the pushed commit SHA
    When the Forgejo feedback script polls the GitHub Actions API to completion
    Then skipped jobs and steps are explicitly reported in stdout and the JSON report
    And every failed, timed_out, or cancelled job includes its annotations and log tail
    And the script exits nonzero even if a downstream final build job succeeded

  Scenario: Job logs redirect across origins
    Given the GitHub job logs endpoint returns a 302 redirect to a signed storage host
    When the script downloads the job logs
    Then the Authorization header is stripped on the cross-origin redirect
    And the GitHub token is redacted from stdout, the JSON report, and saved log files

  Scenario: All runs succeed with skips or mirror polling fails
    Given a commit triggers GitHub Actions runs that finish successfully with skipped steps
    When the Forgejo feedback script completes
    Then it prints the full summary including skipped items and exits 0
    And if the token is missing, no run appears before timeout, or polling times out, it exits nonzero with a clear diagnostic
```
