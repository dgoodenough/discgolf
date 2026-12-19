#!/usr/bin/env bash
# Content fingerprint of data/cache (paths + bytes, not mtimes), so the
# workflows can skip re-saving a results cache that a run did not change.
# Prints "empty" when the directory is absent.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -d data/cache ]; then echo empty; exit 0; fi
find data/cache -type f -print0 | LC_ALL=C sort -z | xargs -0 -r md5sum | md5sum | cut -d' ' -f1
