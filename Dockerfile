# syntax=docker/dockerfile:1
ARG ALLOW_FORK_FAILURE=1
ARG SVT_HDR_SRC=svt-hdr
ARG SVT_ESSENTIAL_SRC=svt-essential
ARG SVT_5FISH_SRC=svt-5fish
ARG SVT_TRITIUM_SRC=svt-tritium
ARG METRICS_SRC=metrics-builder

FROM ghcr.io/studyfranco/docker-baseimages-debian:testing-video AS builder

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential clang cmake git libavcodec-dev libavdevice-dev libavfilter-dev libavformat-dev libavutil-dev \
    libclang-dev libssl-dev libffms2-dev libswresample-dev libswscale-dev llvm nasm pkg-config python3-pip cargo \
    && python3 -m pip install --no-cache-dir --break-system-packages --ignore-installed pymediainfo SQLAlchemy psycopg matplotlib onnxruntime resampy iso639-lang psutil scenedetect-headless vapoursynth \
    && vapoursynth config \
    && vapoursynth register-install \
    && rm -rf /var/cache/* /var/lib/apt/lists/* /var/log/* /var/tmp/* /tmp/*

WORKDIR /build
RUN git clone --depth 1 https://github.com/rust-av/Av1an.git . \
    && cargo_home=$(mktemp -d) \
    && CARGO_HOME="$cargo_home" cargo install --locked --path california-condor --bin av1an --root /usr/local \
    && cd / \
    && rm -rf /build "$cargo_home"

FROM ghcr.io/studyfranco/docker-baseimages-debian:testing-video AS svt-base

ENV DEBIAN_FRONTEND=noninteractive

RUN set -eux \
    && apt-get update \
    && apt-get dist-upgrade -y \
    && apt-get install -y --no-install-recommends \
        build-essential ca-certificates cargo cargo-c clang cmake git jq \
        libdovi-dev llvm nasm patchelf pkg-config yasm \
    && rm -rf /var/cache/* /var/lib/apt/lists/* /var/log/* /var/tmp/* /tmp/*

ARG ALLOW_FORK_FAILURE
ARG LIBHDR10PLUS_TAG=libhdr10plus-2.1.5
COPY --chmod=0755 scripts/docker_build_tool.sh /usr/local/bin/docker_build_tool.sh

FROM svt-base AS svt-hdr
RUN docker_build_tool.sh svt-hdr https://github.com/juliobbv-p/svt-av1-hdr.git

FROM svt-base AS svt-essential
RUN docker_build_tool.sh svt-essential https://github.com/nekotrix/SVT-AV1-Essential.git SvtScdEssential SvtFgEssential

FROM svt-base AS svt-5fish
RUN docker_build_tool.sh svt-5fish https://github.com/5fish/SVT-AV1.git

FROM svt-base AS svt-tritium
RUN docker_build_tool.sh svt-tritium https://github.com/Uranite/svt-av1-tritium.git

FROM rust:1-bookworm AS metrics-builder
ARG ALLOW_FORK_FAILURE
ARG SSIMULACRA2_VERSION=0.5.2
RUN apt-get update && apt-get install -y --no-install-recommends jq pkg-config libfontconfig1-dev \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/*
COPY --chmod=0755 scripts/docker_build_tool.sh /usr/local/bin/docker_build_tool.sh
WORKDIR /src/av1-bench-metrics
COPY tools/av1-bench-metrics/Cargo.toml tools/av1-bench-metrics/Cargo.lock ./
COPY tools/av1-bench-metrics/src/ ./src/
RUN docker_build_tool.sh metrics-builder /src/av1-bench-metrics/Cargo.toml "$SSIMULACRA2_VERSION"

FROM ${SVT_HDR_SRC} AS svt-hdr-dist
FROM ${SVT_ESSENTIAL_SRC} AS svt-essential-dist
FROM ${SVT_5FISH_SRC} AS svt-5fish-dist
FROM ${SVT_TRITIUM_SRC} AS svt-tritium-dist
FROM ${METRICS_SRC} AS metrics-dist

FROM ghcr.io/studyfranco/docker-baseimages-debian:testing-video AS runtime

LABEL maintainer="studyfranco@gmail.com"

ARG DEBIAN_FRONTEND=noninteractive

RUN set -eux \
    && apt-get update \
    && apt-get dist-upgrade -y \
    && apt-get install -y gosu mkvtoolnix ffmpeg mediainfo handbrake-cli rsync zip hwinfo openssl sqlite3 jq nodejs libimage-exiftool-perl adduser --no-install-recommends \
    && apt-get autoremove --purge -y \
    && apt-get clean \
    && rm -rf /var/cache/* /var/lib/apt/lists/* /var/log/* /var/tmp/* /tmp/*

RUN set -eux \
    && apt-get update \
    && apt-get install -y svt-av1 libffms2-5 libdovi3 libfontconfig1 --no-install-recommends \
    && test -x /usr/bin/SvtAv1EncApp \
    && apt-get autoremove --purge -y \
    && apt-get clean \
    && rm -rf /var/cache/* /var/lib/apt/lists/* /var/log/* /var/tmp/* /tmp/*

RUN set -x \
    && apt update \
    && DEBIAN_FRONTEND=noninteractive apt install -y grc gcc python3 python3-dev python3-pip python3-setuptools python3-full python3-pymediainfo python3-dotenv python3-psutil --no-install-recommends \
    && apt clean autoclean -y \
    && rm -rf /var/cache/* /var/lib/apt/lists/* /var/log/* /var/tmp/* /tmp/*

RUN set -eux \
    && apt-get update \
    && apt-get install -y python3-sqlalchemy python3-sqlalchemy-ext python3-psycopg python3-numpy python3-scipy python3-matplotlib python3-resampy libchromaprint-tools --no-install-recommends \
    && apt-get autoremove --purge -y \
    && apt-get clean \
    && rm -rf /var/cache/* /var/lib/apt/lists/* /var/log/* /var/tmp/* /tmp/*

RUN set -x \
    && apt update \
    && DEBIAN_FRONTEND=noninteractive apt install -y python3-onnxruntime python3-pysubs2 pytesseract python3-av python3-imagehash --no-install-recommends \
    && apt clean autoclean -y \
    && rm -rf /var/cache/* /var/lib/apt/lists/* /var/log/* /var/tmp/* /tmp/*

RUN python3 -m pip install --no-cache-dir --break-system-packages --ignore-installed unmanic pymediainfo SQLAlchemy psycopg matplotlib onnxruntime resampy iso639-lang psutil scenedetect-headless vapoursynth vapoursynth-bestsource \
    && rm -rf /var/cache/* /var/log/* /var/tmp/* /tmp/*

RUN mkdir -p /config \
    && mkdir -p /library \
    && addgroup --system unmanic \
    && adduser --system --no-create-home --gecos "" --home /config --ingroup unmanic unmanic \
    && touch /var/cache/a && touch /var/log/a && touch /var/tmp/a && touch /tmp/a \
    && rm -rf /var/cache/* /var/log/* /var/tmp/* /tmp/*

COPY --from=builder /usr/local/bin/av1an /usr/local/bin/av1an

ARG DOVI_VERSION=2.3.4
ARG DOVI_SHA256=1844258e13c26607b32224bf1fa82b595d3b35949f5467405fda560daad32b3f
RUN mkdir -p /tmp/dovi \
    && curl -fsSL "https://github.com/quietvoid/dovi_tool/releases/download/${DOVI_VERSION}/dovi_tool-${DOVI_VERSION}-x86_64-unknown-linux-musl.tar.gz" \
       -o /tmp/dovi/dovi_tool.tar.gz \
    && echo "${DOVI_SHA256}  /tmp/dovi/dovi_tool.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/dovi/dovi_tool.tar.gz -C /tmp/dovi \
    && install -m 755 /tmp/dovi/dovi_tool /usr/local/bin/dovi_tool \
    && rm -rf /tmp/dovi /var/lib/apt/lists/*

ARG HDR10PLUS_TOOL_VERSION=1.7.2
ARG HDR10PLUS_TOOL_SHA256=06385f37a639d61ba21d4be3150c863846933bc3b58110e094d8fc8f1c2249f2
RUN set -eux \
    && mkdir -p /tmp/hdr10plus_tool \
    && curl -fsSL "https://github.com/quietvoid/hdr10plus_tool/releases/download/${HDR10PLUS_TOOL_VERSION}/hdr10plus_tool-${HDR10PLUS_TOOL_VERSION}-x86_64-unknown-linux-musl.tar.gz" \
       -o /tmp/hdr10plus_tool/hdr10plus_tool.tar.gz \
    && echo "${HDR10PLUS_TOOL_SHA256}  /tmp/hdr10plus_tool/hdr10plus_tool.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/hdr10plus_tool/hdr10plus_tool.tar.gz -C /tmp/hdr10plus_tool \
    && install -m 755 /tmp/hdr10plus_tool/hdr10plus_tool /usr/local/bin/hdr10plus_tool \
    && rm -rf /tmp/hdr10plus_tool

RUN --mount=type=bind,from=svt-hdr-dist,source=/out,target=/tmp/tools/hdr \
    --mount=type=bind,from=svt-essential-dist,source=/out,target=/tmp/tools/essential \
    --mount=type=bind,from=svt-5fish-dist,source=/out,target=/tmp/tools/5fish \
    --mount=type=bind,from=svt-tritium-dist,source=/out,target=/tmp/tools/tritium \
    --mount=type=bind,from=metrics-dist,source=/out,target=/tmp/tools/metrics <<'SH'
set -eu
for fork in hdr essential 5fish tritium; do
    source="/tmp/tools/$fork"
    destination="/opt/svt-av1/$fork"
    install -d "$destination"
    for binary in SvtAv1EncApp SvtScdEssential SvtFgEssential; do
        if [ -f "$source/$binary" ]; then
            install -m 755 "$source/$binary" "$destination/$binary"
        fi
    done
    if [ -d "$source/lib" ]; then
        cp -a "$source/lib" "$destination/"
    fi
done
for binary in av1-bench-metrics ssimulacra2_rs; do
    source="/tmp/tools/metrics/$binary"
    destination="/usr/local/bin/$binary"
    if [ -f "$source" ]; then
        if [ -L "$source" ] || [ -e "$destination" ] || [ -L "$destination" ]; then
            echo "Unsafe metrics install: $source -> $destination" >&2
            exit 1
        fi
        install -m 755 "$source" "$destination"
    fi
done
jq -s '{tools: [.[] | if .tool == "metrics-builder" then .tools[] else . end]}' \
    /tmp/tools/hdr/build-status.json /tmp/tools/essential/build-status.json \
    /tmp/tools/5fish/build-status.json /tmp/tools/tritium/build-status.json \
    /tmp/tools/metrics/build-status.json > /opt/svt-av1/build-manifest.json
SH

# Unmanic runs on port 8888
EXPOSE 8888/tcp

COPY --chmod=0755 run.sh /run.sh
COPY --chmod=0755 entrypoint.sh /entrypoint.sh

CMD ["/entrypoint.sh"]
