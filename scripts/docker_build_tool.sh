#!/usr/bin/env bash
set -euo pipefail

has_option() {
    grep -Eq "^[[:space:]]*(--)?$1([[:space:],=]|$)" <<< "$help"
}

has_cmake_option() {
    grep -Eiq "^[[:space:]]*option[[:space:]]*\([[:space:]]*$1[[:space:]]" \
        CMakeLists.txt Source/App/CMakeLists.txt
}

build_fork() {
    local repo=$1
    shift
    local help binary
    local -a options=(--static --release --enable-lto cc=clang cxx=clang++)
    local -a cmake_options=()

    git clone --depth 1 "$repo" "$work/svt"
    cd "$work/svt"
    help=$(cd Build/linux && ./build.sh --help)
    if has_option enable-dovi; then
        options+=(--enable-dovi)
    elif has_option enable-libdovi; then
        options+=(--enable-libdovi)
    elif has_cmake_option LIBDOVI_FOUND; then
        cmake_options+=(-DLIBDOVI_FOUND=ON)
    else
        echo 'Upstream exposes no supported Dolby Vision option' >&2
        return 1
    fi
    if has_option enable-hdr10plus; then
        options+=(--enable-hdr10plus)
    elif has_cmake_option LIBHDR10PLUS_RS_FOUND; then
        cmake_options+=(-DLIBHDR10PLUS_RS_FOUND=ON)
    else
        echo 'Upstream exposes no supported HDR10+ option' >&2
        return 1
    fi

    git clone --depth 1 --branch "${LIBHDR10PLUS_TAG:-libhdr10plus-2.1.5}" \
        https://github.com/quietvoid/hdr10plus_tool.git "$work/hdr10plus"
    cargo cinstall --locked --release --manifest-path "$work/hdr10plus/hdr10plus/Cargo.toml" \
        --prefix="$work/hdr10plus-install" --libdir="$work/hdr10plus-install/lib"
    export PKG_CONFIG_PATH="$work/hdr10plus-install/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
    pkg-config --exists --print-errors dovi hdr10plus-rs

    # Upstream app CMake appends a suffix to -l names. GNU linkers need -l:libname.so.
    # shellcheck disable=SC2016
    sed -i 's/"-l${BASE}${SUFFIX}"/"-l:lib${BASE}${SUFFIX}"/g' Source/App/CMakeLists.txt
    if (( ${#cmake_options[@]} )); then
        options+=(-- "${cmake_options[@]}")
    fi
    (cd Build/linux && ./build.sh "${options[@]}")

    install -d "$artifacts/lib"
    cp -a "$work"/hdr10plus-install/lib/libhdr10plus-rs.so.* "$artifacts/lib/"
    for binary in SvtAv1EncApp "$@"; do
        install -m 755 "Bin/Release/$binary" "$artifacts/$binary"
        patchelf --set-rpath "\$ORIGIN/lib" "$artifacts/$binary"
    done
    "$artifacts/SvtAv1EncApp" --version
}

build_tool() {
    local tool=$1
    shift
    export CARGO_HOME="$work/cargo" CARGO_TARGET_DIR="$work/target"
    case "$tool" in
        svt-hdr|svt-essential|svt-5fish|svt-tritium)
            build_fork "$@"
            ;;
        av1-bench-metrics)
            cargo build --locked --release --manifest-path "$1"
            install -m 755 "$CARGO_TARGET_DIR/release/$tool" "$artifacts/$tool"
            ;;
        ssimulacra2_rs)
            cargo install --locked --no-default-features --version "$1" --root "$work/install" "$tool"
            install -m 755 "$work/install/bin/$tool" "$artifacts/$tool"
            ;;
        *)
            echo "Unknown tool: $tool" >&2
            exit 2
            ;;
    esac
}

# Run the worker in its own shell so its errexit behavior survives the parent's status check.
if [[ $1 == --build ]]; then
    work=$2
    artifacts="$work/artifacts"
    shift 2
    build_tool "$@"
    exit
fi

tool=$1
shift
allow_failure=${ALLOW_FORK_FAILURE:-1}
case "$allow_failure" in
    0|1) ;;
    *) echo 'ALLOW_FORK_FAILURE must be 0 or 1' >&2; exit 2 ;;
esac
out=${BUILD_OUTPUT_DIR:-/out}
mkdir -p "$out"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

if [[ $tool == metrics-builder ]]; then
    result=0
    BUILD_STATUS_FILE="$work/av1.json" "$0" av1-bench-metrics "$1" || result=$?
    BUILD_STATUS_FILE="$work/ssimulacra2.json" "$0" ssimulacra2_rs "$2" || result=$?
    jq -s '{
        tool: "metrics-builder",
        status: (if all(.[]; .status == "success") then "success" else "failed" end),
        tools: .
    }' "$work/av1.json" "$work/ssimulacra2.json" > "$out/build-status.json"
    exit "$result"
fi

status_file=${BUILD_STATUS_FILE:-"$out/build-status.json"}
mkdir "$work/artifacts"
log="$work/build.log"
if "$0" --build "$work" "$tool" "$@" > "$log" 2>&1; then
    cat "$log"
    cp -a "$work/artifacts/." "$out/"
    jq -n --arg tool "$tool" '{tool: $tool, status: "success"}' > "$status_file"
else
    result=$?
    echo "$tool build failed (exit $result)" >&2
    tail -n 40 "$log" >&2
    jq -n --arg tool "$tool" --argjson exit_code "$result" \
        --arg error_tail "$(tail -n 40 "$log" | tail -c 8192)" \
        '{tool: $tool, status: "failed", exit_code: $exit_code, error_tail: $error_tail}' > "$status_file"
    if [[ $allow_failure == 0 ]]; then
        exit "$result"
    fi
fi
