#!/usr/bin/env bash
# Check the release's own X11 libraries, then open its desktop window with no external network.
set -euo pipefail
image=$(realpath "$1")
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

for program in Xvfb xauth xdotool; do
    if ! command -v "$program" >/dev/null; then
        sudo timeout 120s apt-get -o Acquire::Retries=1 -o Acquire::http::Timeout=12 install -y --no-install-recommends xvfb xauth xdotool
        break
    fi
done

echo "Checking the AppImage's packaged Qt X11 libraries"
(cd "$scratch" && timeout 90s "$image" --appimage-extract >/dev/null)
internal="$scratch/squashfs-root/usr/bin/_internal"
qt="$internal/PySide6/Qt"
LD_LIBRARY_PATH="$internal:$qt/lib" ldd "$qt/plugins/platforms/libqxcb.so" >"$scratch/x11-libraries"
if grep -F 'not found' "$scratch/x11-libraries"; then exit 1; fi
icccm=$(awk '$1=="libxcb-icccm.so.4" {print $3; exit}' "$scratch/x11-libraries")
case "$(realpath -e "$icccm")" in
    "$internal"/*) ;;
    *) echo "Qt did not resolve libxcb-icccm from the AppImage" >&2; exit 1 ;;
esac

echo "Starting the AppImage as a desktop user in an offline network namespace"
sudo timeout --kill-after=5s 100s unshare --net --fork --kill-child runuser -u "$(id -un)" -- \
    env HOME="$scratch" QT_QPA_PLATFORM=xcb APPIMAGE_EXTRACT_AND_RUN=1 \
    xvfb-run -a bash -eu -c '
        test "$(id -u)" -ne 0
        test "$(tail -n +3 /proc/net/dev | cut -d: -f1 | tr -d "[:space:]")" = lo
        "$1" >"$HOME/start.log" 2>&1 &
        pid=$!
        trap "kill $pid 2>/dev/null || true" EXIT
        for i in $(seq 1 60); do
            if ! kill -0 "$pid" 2>/dev/null; then cat "$HOME/start.log"; exit 1; fi
            if xdotool search --onlyvisible --name "TalkToAi Code" >/dev/null; then
                sleep 3
                xdotool search --onlyvisible --name "TalkToAi Code"
                kill -0 "$pid"
                exit 0
            fi
            sleep 1
        done
        cat "$HOME/start.log"
        exit 1
    ' bash "$image"
