#!/bin/bash
# Open from Finder or a terminal. All dependencies are installed per user.
set -u
umask 077
kit=$(cd "$(dirname "$0")" && pwd -P) || exit 1
settings="$HOME/Library/Application Support/Dashboard"
python_url='https://www.python.org/downloads/macos/'
adb_url='https://developer.android.com/tools/releases/platform-tools#downloads'

find_python() {
    local candidate
    for candidate in "${DASHBOARD_PYTHON:-}" "$(command -v python3)" \
        /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
        /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
        [ -x "$candidate" ] || continue
        # The system stub can trigger Xcode setup before Python is installed.
        if [ "$candidate" = /usr/bin/python3 ] && ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
            continue
        fi
        if "$candidate" -I -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
            printf '%s\n' "$candidate"
            return
        fi
    done
    return 1
}

find_adb() {
    local candidate saved=''
    if [ -f "$settings/adb-path" ]; then
        IFS= read -r saved < "$settings/adb-path"
    fi
    for candidate in "${DASHBOARD_ADB:-}" "$saved" "$kit/platform-tools/adb" \
        "$(command -v adb)" "${ANDROID_HOME:+$ANDROID_HOME/platform-tools/adb}" \
        "${ANDROID_SDK_ROOT:+$ANDROID_SDK_ROOT/platform-tools/adb}" \
        "$settings/vendor/platform-tools-37.0.3/adb" "$HOME/Library/Android/sdk/platform-tools/adb" \
        /opt/homebrew/bin/adb /usr/local/bin/adb; do
        if [ -f "$candidate" ] && [ -x "$candidate" ]; then
            printf '%s\n' "$candidate"
            return
        fi
    done
    return 1
}

if [ ! -f "$kit/bridge.py" ] || [ ! -f "$kit/web/index.html" ]; then
    echo 'Extract the entire Dashboard ZIP into a folder before opening this launcher.' >&2
    exit 1
fi
while ! python=$(find_python); do
    choice=$(/usr/bin/osascript <<'APPLESCRIPT'
button returned of (display dialog "Install Python 3.9 or later from python.org, then choose Check again. Dashboard uses the standard library included with Python." with title "Set up Dashboard" buttons {"Quit", "Get Python", "Check again"} default button "Get Python" cancel button "Quit")
APPLESCRIPT
) || exit 0
    if [ "$choice" = 'Get Python' ]; then
        /usr/bin/open "$python_url"
    fi
done

while ! adb=$(find_adb); do
    choice=$(/usr/bin/osascript <<'APPLESCRIPT'
button returned of (display dialog "Dashboard uses Google's Android SDK Platform-Tools to talk to your TV. Install them for your Mac account or locate your own adb." with title "Connect Dashboard to Android TV" buttons {"Quit", "Locate adb", "Install tools"} default button "Install tools" cancel button "Quit")
APPLESCRIPT
) || exit 0
    if [ "$choice" = 'Install tools' ]; then
        /usr/bin/open 'https://developer.android.com/studio/terms'
        /usr/bin/osascript <<'APPLESCRIPT' >/dev/null || continue
display dialog "Review the Android Software Development Kit License Agreement in your browser. If you agree, Dashboard will download Platform-Tools 37.0.3 directly from Google, verify its SHA-256 and install it for this Mac account." with title "Google Android SDK license" buttons {"Cancel", "Agree and install"} default button "Cancel" cancel button "Cancel"
APPLESCRIPT
        echo 'Downloading and verifying Android SDK Platform-Tools from Google…'
        if ! /bin/bash "$kit/scripts/install-platform-tools.sh" --accept-google-sdk-license "$python"; then
            /usr/bin/osascript <<'APPLESCRIPT'
display dialog "The automatic installation could not finish. Download SDK Platform-Tools for Mac from Google, unzip it, then choose Locate adb." buttons {"Open Google downloads"} default button "Open Google downloads"
APPLESCRIPT
            /usr/bin/open "$adb_url"
        fi
        continue
    fi
    chosen=$(/usr/bin/osascript <<'APPLESCRIPT'
POSIX path of (choose file with prompt "Select adb inside the extracted platform-tools folder")
APPLESCRIPT
) || continue
    if [ "$(basename "$chosen")" != 'adb' ] || [ ! -f "$chosen" ] || [ ! -x "$chosen" ]; then
        echo 'Select the executable named adb inside the extracted folder.' >&2
        continue
    fi
    mkdir -p "$settings" || exit 1
    printf '%s\n' "$chosen" > "$settings/adb-path" || exit 1
done

echo 'Opening Dashboard in your browser. Keep this window open while controlling the TV.'
echo 'Press Control-C here to stop the board.'
export DASHBOARD_ADB="$adb"
exec "$python" -E -s "$kit/bridge.py" "$@"
