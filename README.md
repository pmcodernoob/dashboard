# Dashboard

Edit your CleanYourTV Home screen from a laptop. Preview a layout, arrange the dock, adjust the clock, or pick a wallpaper. Make several Home changes together, then choose **Apply to TV** once.

**[Download Dashboard](https://github.com/pmcodernoob/dashboard/releases/latest/download/Dashboard.zip)** · [Release notes and checksums](https://github.com/pmcodernoob/dashboard/releases) · [Report an issue](https://github.com/pmcodernoob/dashboard/issues)

![Dashboard Home editor with a 16:9 layout preview and editable controls](docs/dashboard.png)

## Get started

1. Connect the laptop and TV to the same trusted network. On your TV, enable **Wireless debugging** or **Network debugging** in Developer options. Find its IP address in Network settings.
2. Download and extract the entire ZIP. Open the launcher for your computer.

   | Laptop | Start Dashboard |
   | --- | --- |
   | macOS | Double-click **Open Dashboard.command**. It detects Python and Android Platform-Tools and guides you through any missing setup. |
   | Windows | Install Python 3.9+ and Android Platform-Tools, then double-click **Open Dashboard.cmd**. |
   | Linux | Install Python 3.9+ and Android Platform-Tools, then run `sh "Open Dashboard.sh"` in the extracted folder. |

   On Windows or Linux, an easy way to make ADB available is to extract Google’s **platform-tools** folder alongside the Dashboard launcher. Dashboard also checks the system PATH and common Android SDK locations. [Android Platform-Tools](https://developer.android.com/tools/releases/platform-tools) · [Python](https://www.python.org/downloads/)
3. In the browser, select **Connect TV** and enter the TV’s address. If it shows a six-digit wireless debugging code, enter the **pairing port** and code first. Then connect using the separate **connection port** shown on the TV. On a fixed-port setup, use the network debugging port your TV exposes. Approve the prompt on the TV.
4. Open **Home layout**. Try a layout preset or change the tiles per row. The preview changes immediately. **Apply to TV** saves the draft and brings up Home. Keep the launcher window open while you use Dashboard. Installed Home and wallpaper settings persist after it closes.

## What you can change

| Area | Controls |
| --- | --- |
| **Home layout** | Tile columns, rows visible below the dock, background colour, cinematic layout, greeting, clock format, date placement and top menu. |
| **Dock** | Edit the ordered list of pinned app packages and custom app names. Choose a dock row, glass background, focus treatment and app labels. |
| **Wallpapers** | Import local images, browse thumbnails saved for the connected TV profile, and reuse a favourite. Adjust dimming, rotation interval, shuffle order and captions on the Wallpapers page. |
| **Screensaver** | View the current Android screensaver, choose an installed screensaver or return to the system default where the TV exposes those options. Toggle it or open the native picker. Configure the separate CleanYourTV Home idle clock, its background and its delay in minutes. |
| **Remote** | Use arrows, keyboard, swipe navigation, volume, playback and installed streaming app shortcuts. Supported hosts and TV firmware can also use a mouse pointer. Give a phone remote access with a short-lived pairing code. |

### Save, undo and wallpaper selection

Home edits stay in the browser until you apply them. Dashboard reads the current theme first, changes only the keys you edited, and checks the result on the TV. If another editor changed the theme, reload before applying. **Undo** restores the previous theme configuration from the last matching edit during the current Dashboard session. The preview is a schematic. Inherited values can differ on a customised build.

Applying a theme reopens the launcher and can interrupt whatever is on screen. CleanYourTV can reapply its own theme-controlled preferences when the configuration changes. Existing on-TV overrides, including manually arranged apps, can affect the final layout.

Imported images are added to the launcher’s wallpaper collection. The first time you use **Show on Home**, follow the on-TV prompt to select Dashboard’s named wallpaper. Subsequent choices reuse that slot. To return to a rotating theme, use the launcher’s wallpaper selection and the rotation controls on the Wallpapers page.

The **Home idle clock** starts only while CleanYourTV Home is visible. System screensavers follow Android and the active app’s idle policy. TV screen-off and sleep timers are separate.

## Compatibility and privacy

Dashboard is designed for Android TV installations running the [CleanYourTV launcher](https://github.com/Gathin23/cleanyourtv). It detects Home by component, including upstream builds with a custom application ID. Home editing needs a readable and writable theme configuration. Wallpaper uploads use the launcher’s theme provider on Android TV 10 or newer, with a shared-storage fallback on older installations that permit it. The editor targets the settings supported by upstream 3.6. Older versions, vendor builds and customised launchers may implement fewer settings. See the [compatibility checks for this release](https://github.com/pmcodernoob/dashboard/releases/latest).

The laptop serves the interface and holds the ADB connection. The board opens on loopback with a one-time owner link. Phone access is optional, uses local HTTP, and grants remote controls on the trusted network. Disable it to revoke phones paired to that launcher window. The host stores the paired TV address and its local wallpaper gallery. Android Platform-Tools manages normal ADB authorization. A small, buildable key helper can be copied to temporary storage on compatible TVs for faster input. Dashboard does not install a launcher on your TV.

No account, analytics, external fonts or cloud relay. Optional setup downloads the Android tools from Google or opens the Python installer site. The network activity of an app you launch belongs to that app.

## Troubleshooting

| If you see… | Try this |
| --- | --- |
| TV offline after pairing | Recheck the connection port in Wireless debugging, approve the laptop on the TV, and reconnect. Guest networks can isolate devices. |
| Remote works but Home editing is unavailable | Check that CleanYourTV Home is installed and has been opened at least once. Refresh the editor. It reports when the theme cannot be read safely. |
| Phone cannot connect | Enable **Phone access** on the laptop and open the displayed LAN address on the phone. Keep the laptop awake. |
| The Mac blocks the downloaded launcher | After reviewing the source or checksum, approve that individual launcher in System Settings → Privacy & Security. |
| A saved image is in the gallery but Home shows another | Open the TV wallpaper picker and select the named Dashboard image shown by the app. |

## Run from source

```sh
python3 bridge.py
python3 -m unittest discover -s tests -v
python3 scripts/package.py
```

No Python packages or JavaScript build step are required to run Dashboard. For browser tests, run `python3 tests/browser_smoke.py` with Chrome or Chromium installed. To rebuild the bundled Android key helper, use `sh fast_input/build.sh` with JDK 17, Android SDK 34 and Build Tools 34.0.0.

Dashboard is an independent community project by [pmcodernoob](https://github.com/pmcodernoob). MIT licensed.
