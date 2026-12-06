#!/usr/bin/env bash
# macOS / Linux counterpart of run-hinge.ps1: boot the emulator, install Hinge, or start the capture hotkey.
#   ./run-hinge.sh               boot the emulator (or reuse a running one)
#   ./run-hinge.sh --install     open the Play Store page for Hinge
#   ./run-hinge.sh --capture     listen for the hotkey and capture the emulator screen through adb
#   ./run-hinge.sh --once        one capture, then exit
# Options: --avd NAME, --hotkey KEYS, --sdk PATH (default: $ANDROID_HOME, else the Android Studio default)
set -euo pipefail

mode=boot
avd="${HINGE_AVD:-Medium_Phone_API_35}"
hotkey="<ctrl>+<alt>+h"
if [[ "$(uname)" == "Darwin" ]]; then default_sdk="$HOME/Library/Android/sdk"; else default_sdk="$HOME/Android/Sdk"; fi
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$default_sdk}}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install) mode=install ;;
    --capture) mode=capture ;;
    --once) mode=once ;;
    --avd) avd="$2"; shift ;;
    --hotkey) hotkey="$2"; shift ;;
    --sdk) sdk="$2"; shift ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
  shift
done

fail() { echo "ERROR: $*" >&2; exit 1; }
adb="$sdk/platform-tools/adb"
emulator="$sdk/emulator/emulator"
root="$(cd "$(dirname "$0")" && pwd)"
[[ -x "$adb" ]] || fail "not found: $adb (pass --sdk or set ANDROID_HOME)"
[[ -x "$emulator" ]] || fail "not found: $emulator (pass --sdk or set ANDROID_HOME)"
export ANDROID_HOME="$sdk"

"$adb" start-server >/dev/null 2>&1

if ! "$adb" devices | grep -qE '^emulator-[0-9]+\s+device'; then
  if ! "$emulator" -list-avds | grep -qx "$avd"; then
    echo "AVD '$avd' not found. Available:"; "$emulator" -list-avds | sed 's/^/  /'; exit 1
  fi
  echo "starting emulator '$avd'..."
  nohup "$emulator" -avd "$avd" -no-snapshot-save -no-boot-anim >/dev/null 2>&1 &
  echo "waiting for the emulator to boot (first boot can take a few minutes)..."
  "$adb" wait-for-device
  for _ in $(seq 180); do
    [[ "$("$adb" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == "1" ]] && { echo "booted."; break; }
    sleep 5
  done
  [[ "$("$adb" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == "1" ]] || fail "emulator did not finish booting"
else
  echo "emulator already running."
fi

case "$mode" in
  install)
    if "$adb" shell pm list packages | grep -q co.hinge.app; then
      echo "Hinge is already installed."
    else
      echo "opening the Play Store page for Hinge. Sign in once if asked, then tap Install."
      "$adb" shell am start -a android.intent.action.VIEW -d "market://details?id=co.hinge.app" >/dev/null
    fi
    ;;
  capture|once)
    command -v uv >/dev/null || fail "uv not found. Install it: https://docs.astral.sh/uv/"
    uv sync --quiet --project "$root"
    if [[ "$mode" == once ]]; then
      exec uv run --project "$root" python "$root/capture/hinge_capture.py" --once --adb
    fi
    echo "listening for $hotkey - capturing the emulator screen through adb. Ctrl+C to stop."
    [[ "$(uname)" == "Darwin" ]] && echo "macOS: allow your terminal under System Settings > Privacy & Security > Accessibility for the hotkey."
    exec uv run --project "$root" python "$root/capture/hinge_capture.py" --adb --hotkey "$hotkey"
    ;;
  boot)
    cat <<EOF

Hinge runs inside the emulator - no phone, no USB debugging.

Next steps:
  - first time:  ./run-hinge.sh --install   (sign in once, tap Install)
  - helper:      uv run python tools/hinge.py run      (or tools/ui.py for the web page)
  - capture:     ./run-hinge.sh --capture   (hotkey $hotkey -> comment on clipboard)
EOF
    ;;
esac
