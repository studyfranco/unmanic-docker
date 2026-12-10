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
    && apt-get install -y svt-av1 libffms2-5 --no-install-recommends \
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

RUN python3 -m pip install --break-system-packages --ignore-installed unmanic pymediainfo SQLAlchemy psycopg matplotlib onnxruntime resampy iso639-lang psutil scenedetect-headless vapoursynth \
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
    && rm -rf /tmp/dovi \
    && rm -rf /var/lib/apt/lists/*

# Unmanic runs on port 8888
EXPOSE 8888/tcp

COPY --chmod=0755 run.sh /run.sh
COPY --chmod=0755 entrypoint.sh /entrypoint.sh

CMD ["/entrypoint.sh"]
