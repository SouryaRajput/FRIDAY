#!/usr/bin/env bash
set -euo pipefail

assets="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:-${XDG_DATA_HOME:-$HOME/.local/share}/friday/opendive}"
pin=f902472130edf2be271bdb94e4d5bdbda96ddf56

if [[ ! -e "$checkout" ]]; then
    mkdir -p "$checkout"
    git -C "$checkout" init -q
    git -C "$checkout" remote add origin https://github.com/elreco/opendive.git
    git -C "$checkout" fetch --depth=1 origin "$pin"
    git -C "$checkout" checkout --detach "$pin"
fi

if [[ "$(git -C "$checkout" rev-parse HEAD)" != "$pin" ]]; then
    echo "Use a separate OpenDive checkout at $pin: $checkout" >&2
    exit 1
fi
if git -C "$checkout" apply --check "$assets/task-entry.patch"; then
    git -C "$checkout" apply "$assets/task-entry.patch"
elif ! git -C "$checkout" apply --reverse --check "$assets/task-entry.patch"; then
    echo "OpenDive task adapter does not match the pinned source." >&2
    exit 1
fi
if [[ -e "$checkout/app/friday-bridge.cjs" ]] && ! cmp -s "$assets/bridge.cjs" "$checkout/app/friday-bridge.cjs"; then
    echo "Existing OpenDive bridge differs. Review it before replacing it." >&2
    exit 1
fi
install -m 644 "$assets/bridge.cjs" "$checkout/app/friday-bridge.cjs"
npm --prefix "$checkout" ci
(cd "$checkout" && node node_modules/electron/install.js)
npm --prefix "$checkout" run driver
