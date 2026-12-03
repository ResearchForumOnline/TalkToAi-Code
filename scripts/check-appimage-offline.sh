#!/usr/bin/env bash
# Launch the release as a regular desktop user, offline and without the development machine's Qt libraries.
set -euo pipefail
image=$(realpath "$1")
docker build -t talktoai-offline - <<'DOCKER'
FROM ubuntu:22.04
RUN apt-get update -qq && apt-get install -y --no-install-recommends xvfb xauth xdotool fonts-dejavu-core libgl1 libegl1 libglib2.0-0 libfontconfig1 libdbus-1-3 && useradd -m tester
USER tester
DOCKER
docker run --rm --network none -v "$image:/release.AppImage:ro" talktoai-offline xvfb-run -a sh -eu -c '
    test ! -e /usr/lib/x86_64-linux-gnu/libxcb-icccm.so.4
    export QT_QPA_PLATFORM=xcb APPIMAGE_EXTRACT_AND_RUN=1
    /release.AppImage >"$HOME/start.log" 2>&1 &
    pid=$!
    trap "kill $pid 2>/dev/null || true" EXIT
    for i in $(seq 1 45); do
        if ! kill -0 "$pid" 2>/dev/null; then cat "$HOME/start.log"; exit 1; fi
        if xdotool search --onlyvisible --name "TalkToAi Code" >/dev/null; then
            sleep 3
            xdotool search --onlyvisible --name "TalkToAi Code" && kill -0 "$pid" && exit 0
        fi
        sleep 1
    done
    cat "$HOME/start.log"
    exit 1
'
