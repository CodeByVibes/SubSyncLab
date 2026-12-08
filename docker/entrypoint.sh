#!/bin/sh
# Run the app as PUID:PGID so files written next to your videos are owned by you.
set -eu

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
assets="${ASSY_ASSETS_DIR:-/opt/assy-assets}"
upstream_data="${XDG_DATA_HOME}/AutoSubSync"

mkdir -p "${SUBSYNCLAB_DATA_DIR}" "${HOME}" "${upstream_data}"

# Upstream finds its engines in the per-user data folder when the package
# directory is not writable (always true for a non-root PUID). Point that
# folder at the assets baked into the image so nothing is downloaded at runtime.
for engine in lapse whisper; do
    if [ -d "${assets}/${engine}" ]; then
        ln -sfn "${assets}/${engine}" "${upstream_data}/${engine}"
    fi
done

if [ "$(id -u)" != "0" ]; then
    exec "$@"
fi

chown "${PUID}:${PGID}" "${SUBSYNCLAB_DATA_DIR}"
chown -R "${PUID}:${PGID}" "${HOME}"
# setpriv takes numeric ids (no passwd entry needed) and leaves HOME and XDG_*
# alone, which upstream needs to find a writable config directory.
exec setpriv --reuid="${PUID}" --regid="${PGID}" --clear-groups "$@"
