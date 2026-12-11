#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

DATA_DIR="${TT_DATA_DIR:?TT_DATA_DIR is required}"

if [ ! -d "$DATA_DIR" ] || [ ! -w "$DATA_DIR" ]; then
    echo "ERROR: Persistent storage is unavailable."
    exit 1
fi

export RESTAURANT_DB="${DATA_DIR}/restaurant.db"

mkdir -p "$DATA_DIR/uploads"
mkdir -p "$DATA_DIR/food3d_uploads"

link_storage() {
    local source="$1"
    local target="$2"

    if [ -L "$target" ]; then
        if [ "$(readlink "$target")" != "$source" ]; then
            echo "ERROR: Unexpected storage link: $target"
            exit 1
        fi
        return
    fi

    if [ -d "$target" ]; then
        rm -f "$target/.gitkeep"
        rmdir "$target" || {
            echo "ERROR: Existing media found in $target"
            exit 1
        }
    fi

    ln -s "$source" "$target"
}

link_storage "$DATA_DIR/uploads" "static/uploads"
link_storage "$DATA_DIR/food3d_uploads" "static/food3d/uploads"

echo "Persistent storage configured."

if [ "${1:-}" = "--prepare-only" ]; then
    exit 0
fi

exec python -m gunicorn \
    --bind "0.0.0.0:${PORT:-10000}" \
    --workers 1 \
    --threads 4 \
    --timeout 60 \
    --access-logfile - \
    --error-logfile - \
    app:app
