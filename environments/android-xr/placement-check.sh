#!/usr/bin/env bash
#  Renders every cinema room's main-panel placement (placement_check.py) in apple and app modes,
#  then one contact sheet per mode and camera. A check by eye, not a build step.
#
#    environments/android-xr/placement-check.sh <rooms dir> <anchors dir> <out dir> [room ...]
#
#  <rooms dir> holds <room>.glb (packed KTX2 rooms are decoded to PNG first, into <out>/decoded),
#  <anchors dir> <room>_anchors.json; a <room>_props.glb in <rooms dir> loads with it. Each render
#  marks Chirpy's perch too. Needs BLENDER (or blender on PATH), ktx and magick, as build.sh does.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOMS="${1:?rooms dir}" ANCHORS="${2:?anchors dir}" OUT="${3:?out dir}"
shift 3
BLENDER="${BLENDER:-$(command -v blender || echo /Applications/Blender.app/Contents/MacOS/Blender)}"
mkdir -p "$OUT/decoded" "$OUT/logs"
if [ $# -eq 0 ]; then
	# shellcheck disable=SC2046 # one room per word
	set -- $(find "$ROOMS" -maxdepth 1 -name '*.glb' ! -name '*_props.glb' -exec basename {} .glb \; | sort)
fi

for room in "$@"; do
	glb="$ROOMS/$room.glb" dec="$OUT/decoded/$room.glb"
	[ -s "$dec" ] && [ "$dec" -nt "$glb" ] ||
		python3 -I "$HERE/glb_png.py" "$glb" "$dec" >"$OUT/logs/$room-decode.log" 2>&1
	props=()
	[ -s "$ROOMS/${room}_props.glb" ] && props=(--props "$ROOMS/${room}_props.glb")
	for mode in apple app; do
		# Gone before the render, so a failed one can't leave an old picture in the contact sheet.
		rm -f "$OUT/$mode/$room-seat.png" "$OUT/$mode/$room-overview.png"
		"$BLENDER" -b --factory-startup --python-exit-code 1 -P "$HERE/placement_check.py" -- \
			--room "$dec" --anchors "$ANCHORS/${room}_anchors.json" --out "$OUT/$mode/$room" --mode "$mode" --chirpy "${props[@]}" \
			>"$OUT/logs/$room-$mode.log" 2>&1 || { echo "FAILED $room $mode (see $OUT/logs/$room-$mode.log)"; continue; }
		grep -E "^PLACEMENT [a-z]+ (center|hidden)|^PROPS" "$OUT/logs/$room-$mode.log" | sed "s/^/$room /"
	done
done

for mode in apple app; do
	for cam in seat overview; do
		shots=()
		for room in "$@"; do
			[ -s "$OUT/$mode/$room-$cam.png" ] && shots+=("$OUT/$mode/$room-$cam.png")
		done
		[ ${#shots[@]} -gt 0 ] || { echo "no $mode $cam renders"; continue; }
		magick montage "${shots[@]}" \
			-tile 3x -geometry 640x360+4+4 -background '#222' "$OUT/contact-$mode-$cam.png"
		echo "contact sheet $OUT/contact-$mode-$cam.png"
	done
done
