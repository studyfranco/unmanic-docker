#!/bin/bash

set -e

export HOME_DIR=/config
export HOME=/config

vapoursynth config
export VSSCRIPT_PATH="$(vapoursynth get-vsscript)"

/usr/local/bin/unmanic