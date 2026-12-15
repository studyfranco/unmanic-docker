# Unmanic Docker Container with Enhanced Capabilities

<div align="center">
  
![Github stars](https://badgen.net/github/stars/studyfranco/unmanic-docker?icon=github&label=stars)
![Github forks](https://badgen.net/github/forks/studyfranco/unmanic-docker?icon=github&label=forks)
![Github issues](https://img.shields.io/github/issues/studyfranco/unmanic-docker)
![Github last-commit](https://img.shields.io/github/last-commit/studyfranco/unmanic-docker)
  
</div>

## Overview

This repository provides a Docker container for [Unmanic - Library Optimiser](https://github.com/Unmanic/unmanic), built upon the [Debian Slim with Essential Tools](https://github.com/studyfranco/docker-baseimages-debian/tree/master) base image. This setup allows for the installation of additional Python modules and ensures an up-to-date version of FFmpeg, enhancing Unmanic's functionality.

## Features

- **Debian Slim Base**: Utilizes the lightweight Debian Slim variant from [studyfranco/docker-baseimages-debian](https://github.com/studyfranco/docker-baseimages-debian).
- **Pre-installed Editors**: Includes `nano` and `vi` by default, to facilitate in-container editing and debugging.
- **Enhanced Python Environment**: Designed to allow installing extra Python modules at runtime or via build steps.
- **Updated FFmpeg**: Includes a recent version of FFmpeg for improved codec support and performance.

## SVT-AV1 encoders

| Build | Encoder path |
| --- | --- |
| Debian mainline (`svt-av1` package) | `/usr/bin/SvtAv1EncApp` |
| [SVT-AV1-HDR](https://github.com/juliobbv-p/svt-av1-hdr) | `/opt/svt-av1/hdr/SvtAv1EncApp` |
| [SVT-AV1-Essential](https://github.com/nekotrix/SVT-AV1-Essential) | `/opt/svt-av1/essential/SvtAv1EncApp` |
| [SVT-AV1-5fish](https://github.com/5fish/SVT-AV1) | `/opt/svt-av1/5fish/SvtAv1EncApp` |
| [SVT-AV1-Tritium](https://github.com/Uranite/svt-av1-tritium) | `/opt/svt-av1/tritium/SvtAv1EncApp` |

The source builds enable Dolby Vision and HDR10+ and carry private HDR10+ libraries. The Essential directory also provides `SvtScdEssential` and `SvtFgEssential`.

## Perceptual metrics

- `/usr/local/bin/av1-bench-metrics` computes video SSIMULACRA2 scores and frame profiles using FFmpeg. See the [CLI guide](tools/av1-bench-metrics/README.md).
- `/usr/local/bin/ssimulacra2_rs` provides standalone image comparisons. The image build uses the CLI's image-only configuration. [Upstream CLI](https://github.com/rust-av/ssimulacra2_bin)

## Docker builds and last-known-good images

`docker build -t unmanic-docker .` builds locally with `ALLOW_FORK_FAILURE=1` by default. Each source fork builds in its own stage and the two metrics commands build independently. A failed component records its exit code and an error tail. Inspect `/opt/svt-av1/build-manifest.json` in the finished image for the installed tools' build results and any failures.

On GitHub Actions, the validation job checks formatting, runs locked Cargo tests and the Docker pipeline black-box suite, and verifies requirement traceability. After it passes, the five-entry matrix builds the tool images with `ALLOW_FORK_FAILURE=0`. Successful publish jobs update their own `ghcr.io/<owner>/<repo>:tool-<tool>` tags. A failing matrix entry leaves its previous tag in place while the other entries finish.

The runtime build runs after the matrix even if a tool build failed. It resolves available tool tags to immutable digests and injects them through `SVT_HDR_SRC`, `SVT_ESSENTIAL_SRC`, `SVT_5FISH_SRC`, `SVT_TRITIUM_SRC`, and `METRICS_SRC`. The corresponding local stage supplies each unresolved tool. On publish events, CI pushes the runtime image and signs its digest with Cosign.

See the [Track C specifications](docs/INDEX.md) for requirements and acceptance scenarios.

## Usage

To run this container using Docker Compose with VAAPI hardware acceleration, use the following example:

```yaml
services:
  unmanic:
    container_name: unmanic
    hostname: unmanic
    image: ghcr.io/studyfranco/unmanic-docker:master
    ports:
      - 8888:8888
    environment:
      - PUID=1000
      - PGID=1000
      - TZ=Europe/Berlin
    volumes:
      - /etc/localtime:/etc/localtime:ro
      - /path/to/config:/config
      - /path/to/library:/library
    tmpfs:
      - "/run:exec,mode=777"
      - "/tmp:exec,mode=777"
      - "/tmp/dumps:exec,mode=777"
      - "/var/tmp:exec,mode=777"
      - "/tmp/unmanic:exec,mode=777"
    restart: "unless-stopped"
    devices:
      - /dev/dri:/dev/dri # VAAPI hardware acceleration
    group_add:
      - video
      - '44'
      - '100' # Render group
    cpu_shares: 180
```

**Notes:**
- Replace `/path/to/...` with your actual paths.
- Make sure your system supports [VAAPI hardware acceleration](https://docs.unmanic.app/docs/advanced/hardware_accelerated_encoding_vaapi/).

## Acknowledgements

Big thanks to:

- [Unmanic](https://github.com/Unmanic/unmanic) and its contributors for the amazing media optimization platform.
- [LinuxServer.io](https://github.com/linuxserver/docker-baseimage-debian) for the inspiration behind the base image structure.
- The [Debian](https://www.debian.org/) project for providing the rock-solid base system.

## License

This project is licensed under the **GNU Affero General Public License v3.0**.  
See the [LICENSE](LICENSE) file for more details.

## Last Update
2026-12-15



