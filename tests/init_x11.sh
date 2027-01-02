#!/usr/bin/env bash
# Ubuntu 22.04 amd64: unpack missing X11 tools without sudo or changing the boot target.
set -euo pipefail
umask 077
root=${MYAI_X11_ROOT:-$HOME/.local/share/myai-x11}
export PATH="$root/usr/bin:$PATH"
export LD_LIBRARY_PATH="$root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export XDG_DATA_DIRS="$root/usr/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export XDG_CONFIG_DIRS="$root/etc/xdg:${XDG_CONFIG_DIRS:-/etc/xdg}"
for cmd in xauth xkbcomp xdg-open xsetroot ffmpeg ffprobe google-chrome; do
  command -v "$cmd" >/dev/null || { echo "Missing prerequisite: $cmd" >&2; exit 1; }
done
python3 -c 'import playwright.sync_api'
if ! (command -v Xvfb && command -v openbox && command -v xdotool) >/dev/null; then
  mkdir -p "$root"
  (
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    cd "$tmp"
    packages=(xvfb openbox xdotool)
    LC_ALL=C apt-get -s --no-install-recommends install "${packages[@]}" >plan
    while read -r action name rest; do
      if [[ $action == Inst && $name != xserver-common ]]; then packages+=("$name"); fi
    done <plan
    apt-get download "${packages[@]}"
    for deb in *.deb; do dpkg-deb -x "$deb" "$root"; done
  )
fi
unset WAYLAND_DISPLAY
exec xvfb-run -a -s '-screen 0 1600x900x24 -nolisten tcp' bash --norc -eu -c '
  openbox --sm-disable &
  wm=$!
  trap "kill $wm 2>/dev/null || true" EXIT
  xsetroot -solid "#243449"
  xdotool getdisplaygeometry
  sleep 0.5
  kill -0 "$wm"
  if (( $# )); then "$@"; else echo "X11 ready: $DISPLAY"; fi
' myai-x11 "$@"
