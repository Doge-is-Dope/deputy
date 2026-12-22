#!/usr/bin/env bash
# Display :0, then the desktop's own programs, all as the user "desktop". The display takes connections only through its
# socket folder, /tmp/.X11-unix: this desktop's own folder in the desktops volume, which only the runtime also mounts.
# When any of them ends, so does the desktop: the launcher starts it afresh.
set -euo pipefail

# The browser's lock from the last run names that container's host, so the browser would take it for another's.
rm -f ~/.config/chromium/SingletonLock ~/.config/chromium/SingletonCookie ~/.config/chromium/SingletonSocket
Xvfb :0 -screen 0 1280x800x24 -nolisten tcp &
xvfb=$!
for _ in $(seq 300); do  # 30 s, as long as the launcher waits
    [ -S /tmp/.X11-unix/X0 ] && break
    kill -0 $xvfb 2>/dev/null || exit 1
    sleep 0.1
done
[ -S /tmp/.X11-unix/X0 ] || exit 1

# The window manager, then a plain backdrop (once the window manager has painted its own), the compositor and, drawn
# through it, the dock; the apps open from the dock.
cd ~
openbox &
openbox=$!
until xprop -root _NET_SUPPORTING_WM_CHECK 2>/dev/null | grep -q "window id"; do
    kill -0 $openbox 2>/dev/null || exit 1
    sleep 0.1
done
hsetroot -solid "#d9dee5" && picom --config /etc/xdg/picom.conf --daemon && tint2 &
wait -n
