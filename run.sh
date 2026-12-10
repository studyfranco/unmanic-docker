#!/bin/bash

set -e

export HOME_DIR=/config
export HOME=/config

vapoursynth config
vapoursynth register-install

/usr/local/bin/unmanic