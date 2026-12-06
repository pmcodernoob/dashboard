#!/bin/bash
# Only run after the person installing accepts Google's Android SDK terms.
set -euo pipefail
umask 077
if [ "${1:-}" != '--accept-google-sdk-license' ]; then
    echo 'Review https://developer.android.com/studio/terms and use the setup dialog to accept.' >&2
    exit 2
fi
python="${2:-python3}"
version='37.0.3'
url="https://dl.google.com/android/repository/platform-tools_r${version}-darwin.zip"
# Independent checksum: https://formulae.brew.sh/api/cask/android-platform-tools.json
sha256='df21339b9371fef9b19264404338dc686f59a88a1dce634b963da344909001d6'
vendor="$HOME/Library/Application Support/Dashboard/vendor"
target="$vendor/platform-tools-$version"
mkdir -p "$vendor"
if [ -x "$target/adb" ]; then
    exit 0
fi
scratch=$(mktemp -d "$vendor/.sdk-download.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
/usr/bin/curl --fail --silent --show-error --proto '=https' --proto-redir '=https' \
    --location --connect-timeout 12 --max-time 180 --retry 1 "$url" -o "$scratch/sdk.zip"
actual=$(/usr/bin/shasum -a 256 "$scratch/sdk.zip")
if [ "${actual%% *}" != "$sha256" ]; then
    echo 'The downloaded file did not match the expected SHA-256. Installation stopped.' >&2
    exit 1
fi
/usr/bin/ditto -x -k "$scratch/sdk.zip" "$scratch/extracted"
[ -x "$scratch/extracted/platform-tools/adb" ] || exit 1
# Install the whole verified package, including its notices and libraries.
"$python" -I -c 'import os, sys
try:
    os.rename(sys.argv[1], sys.argv[2])
except OSError:
    if not os.access(os.path.join(sys.argv[2], "adb"), os.X_OK):
        raise' "$scratch/extracted/platform-tools" "$target"
