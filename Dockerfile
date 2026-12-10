FROM ghcr.io/studyfranco/docker-baseimages-debian:testing-video AS builder

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential clang cmake git libavcodec-dev libavdevice-dev libavfilter-dev libavformat-dev libavutil-dev \
    libclang-dev libssl-dev libffms2-dev libswresample-dev libswscale-dev llvm nasm pkg-config python3-pip cargo \
    && python3 -m pip install --break-system-packages --ignore-installed pymediainfo SQLAlchemy psycopg matplotlib onnxruntime resampy iso639-lang psutil scenedetect-headless vapoursynth \
    && vapoursynth config \
    && vapoursynth register-install \
    && rm -rf /var/cache/* /var/lib/apt/lists/* /var/log/* /var/tmp/* /tmp/* /root/.cache

WORKDIR /build
RUN git clone --depth 1 https://github.com/rust-av/Av1an.git . \
    && cargo install --locked --path california-condor --bin av1an --root /usr/local

FROM ghcr.io/studyfranco/docker-baseimages-debian:testing-video AS svt-base

ENV DEBIAN_FRONTEND=noninteractive

RUN set -eux \
    && apt-get update \
    && apt-get dist-upgrade -y \
    && apt-get install -y --no-install-recommends \
        build-essential ca-certificates cargo cargo-c clang cmake git \
        libdovi-dev nasm pkg-config yasm \
    && rm -rf /var/cache/* /var/lib/apt/lists/* /var/log/* /var/tmp/* /tmp/*

# Compilation de libhdr10plus-rs (C-API + .pc) dans /usr/local
ARG LIBHDR10PLUS_TAG=libhdr10plus-2.1.5
RUN set -eux \
    && git clone --depth 1 --branch "${LIBHDR10PLUS_TAG}" https://github.com/quietvoid/hdr10plus_tool.git /tmp/hdr10plus \
    && cd /tmp/hdr10plus/hdr10plus \
    && cargo cinstall --release --prefix=/usr/local --libdir=/usr/local/lib \
    && ldconfig \
    && rm -rf /tmp/hdr10plus /root/.cargo/registry /root/.cargo/git

# ==========================================
# FORK 1 : SVT-AV1-HDR (SDR/HDR live-action, DoVi, HDR10+)
# ==========================================
FROM svt-base AS svt-hdr

WORKDIR /src
RUN set -eux \
    && git clone --depth 1 https://github.com/juliobbv-p/svt-av1-hdr.git . \
    && cd Build/linux \
    && ./build.sh --static --release --enable-lto cc=clang cxx=clang++ enable-libdovi enable-hdr10plus

# ==========================================
# FORK 2 : SVT-AV1-Essential (valeurs par défaut, 2D/clean, auto-FGS, DoVi, HDR10+)
# ==========================================
FROM svt-base AS svt-essential

WORKDIR /src
RUN set -eux \
    && git clone --depth 1 https://github.com/nekotrix/SVT-AV1-Essential.git . \
    && cd Build/linux \
    && ./build.sh --static --release --enable-lto cc=clang cxx=clang++ enable-dovi enable-hdr10plus

FROM ghcr.io/studyfranco/docker-baseimages-debian:testing-video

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
    && apt-get install -y svt-av1 libffms2-5 libdovi3 --no-install-recommends \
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

RUN python3 -m pip install --break-system-packages --ignore-installed unmanic pymediainfo SQLAlchemy psycopg matplotlib onnxruntime resampy iso639-lang psutil scenedetect-headless vapoursynth vapoursynth-bestsource \
    && rm -rf /var/cache/* /var/log/* /var/tmp/* /tmp/* /root/.cache

RUN mkdir -p /config \
    && mkdir -p /library \
    && addgroup --system unmanic \
    && adduser --system --no-create-home --gecos "" --home /config --ingroup unmanic unmanic \
    && touch /var/cache/a && touch /var/log/a && touch /var/tmp/a && touch /tmp/a \
    && rm -rf /var/cache/* /var/log/* /var/tmp/* /tmp/*

COPY --from=builder /usr/local/bin/av1an /usr/local/bin/av1an

ARG DOVI_VERSION=2.3.4
RUN mkdir -p /tmp/dovi \
    && curl -fsSL "https://github.com/quietvoid/dovi_tool/releases/download/${DOVI_VERSION}/dovi_tool-${DOVI_VERSION}-x86_64-unknown-linux-musl.tar.gz" \
       | tar -xz -C /tmp/dovi \
    && find /tmp/dovi -name "dovi_tool" -type f -exec install -m 755 {} /usr/local/bin/dovi_tool \; \
    && rm -rf /tmp/dovi /var/lib/apt/lists/*

ARG HDR10PLUS_TOOL_VERSION=1.7.2
RUN set -eux \
    && mkdir -p /tmp/hdr10plus_tool \
    && curl -fsSL "https://github.com/quietvoid/hdr10plus_tool/releases/download/${HDR10PLUS_TOOL_VERSION}/hdr10plus_tool-${HDR10PLUS_TOOL_VERSION}-x86_64-unknown-linux-musl.tar.gz" \
       | tar -xz -C /tmp/hdr10plus_tool \
    && find /tmp/hdr10plus_tool -name "hdr10plus_tool" -type f -exec install -m 755 {} /usr/local/bin/hdr10plus_tool \; \
    && rm -rf /tmp/hdr10plus_tool

COPY --from=svt-base /usr/local/lib/libhdr10plus-rs.so* /usr/local/lib/
RUN ldconfig

COPY --from=svt-hdr /src/Bin/Release/SvtAv1EncApp /opt/svt-av1/hdr/SvtAv1EncApp
COPY --from=svt-essential /src/Bin/Release/SvtAv1EncApp /opt/svt-av1/essential/SvtAv1EncApp
COPY --from=svt-essential /src/Bin/Release/SvtScdEssential /opt/svt-av1/essential/SvtScdEssential
COPY --from=svt-essential /src/Bin/Release/SvtFgEssential /opt/svt-av1/essential/SvtFgEssential

# Unmanic runs on port 8888
EXPOSE 8888/tcp

COPY --chmod=0755 run.sh /run.sh
COPY --chmod=0755 entrypoint.sh /entrypoint.sh

CMD ["/entrypoint.sh"]
