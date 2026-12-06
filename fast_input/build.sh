#!/bin/sh
# Rebuild the optional, single-class Android key worker shipped with this release.
set -eu
cd "$(dirname "$0")"
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
tools_ver="${BUILD_TOOLS_VERSION:-34.0.0}"
platform="${ANDROID_PLATFORM:-android-34}"
work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT
javac=javac
if [ -n "${JAVA_HOME:-}" ]; then javac="$JAVA_HOME/bin/javac"; fi
"$javac" --release 8 -g:none -d "$work_dir" RemoteInput.java
"$sdk/build-tools/$tools_ver/d8" --release --min-api 26 \
    --lib "$sdk/platforms/$platform/android.jar" --output "$work_dir" \
    "$work_dir/io/github/pmcodernoob/dashboard/RemoteInput.class"
python3 - "$work_dir/classes.dex" <<'PY'
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo

# Avoid build host timestamps, compression library versions and extra metadata.
with ZipFile("remote-input.jar", "w") as archive:
    archive.writestr(ZipInfo("classes.dex", (1980, 1, 1, 0, 0, 0)), Path(sys.argv[1]).read_bytes())
PY
