#!/usr/bin/env bash
#  Uploads the built rooms to a draft release for <tag>, which pushing the tag then publishes
#  (.github/workflows/xr-rooms.yml adds cinema-rooms.json first). A draft makes no tag.
#
#    environments/android-xr/stage.sh xr-rooms-v1
#
#  Needs gh, signed in with write access to the repo (REPO, meshtastic/3d-assets by default).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TAG="${1:?usage: stage.sh <tag>, like xr-rooms-v1}"
REPO="${REPO:-meshtastic/3d-assets}"
ROOMS="${XR_OUT:-$HERE/../out/android-xr}/rooms"
case "$TAG" in xr-rooms-v*) ;; *) echo "error: the tag must match xr-rooms-v*" >&2; exit 1 ;; esac

files=()
while IFS= read -r f; do files+=("$f"); done < <(
	find "$ROOMS" -maxdepth 1 -type f \( -name '*.glb' -o -name '*_ibl.zip' -o -name '*_anchors.json' -o -name '*_earth_*.png' \) | sort
)
[ ${#files[@]} -gt 0 ] || { echo "error: no rooms in $ROOMS; run build.sh" >&2; exit 1; }
# Fails here, before any upload, if a room is incomplete.
python3 -I "$HERE/manifest.py" "$ROOMS" "https://github.com/$REPO/releases/download/$TAG" "$(mktemp)"

gh release create "$TAG" --repo "$REPO" --draft --title "Android XR rooms $TAG" \
	--notes "The cinema rooms for Android XR, built by environments/android-xr/build.sh. The app reads cinema-rooms.json." \
	"${files[@]}"
echo "Staged ${#files[@]} files. Push $TAG to publish it."
