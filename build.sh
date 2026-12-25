#!/bin/sh
# Check, test and build ./vein. Needs the Blood 0.0.22 compiler on PATH (or unpacked in ../blood-dist).
set -e
cd "$(dirname "$0")"
PATH="$PATH:$(cd .. && pwd)/blood-dist"; export PATH
command -v blood >/dev/null || { echo "blood not found: get v0.0.22 from https://github.com/anomalyco/blood/releases" >&2; exit 1; }
blood check
blood test
blood build vein.main -o vein
