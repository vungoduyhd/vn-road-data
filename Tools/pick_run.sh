#!/bin/bash
# pick_run.sh <extract> <folder for the result>: cuts out of the map what the pack is made of, and what it could be made of beside that.
set -euo pipefail
extract=$1
out=$2
tools=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"
stamp=$(osmium fileinfo -g header.option.osmosis_replication_timestamp "$extract")
echo "$stamp" > "$out/stamp.txt"
{
  python3 -X utf8 -B "$tools/build_vn_pack.py" --print-osmium-filters
  cat <<'END'
r/type=restriction
n/crossing=traffic_signals
n/crossing:signals=yes
n/highway=*traffic_signals*
w/maxspeed:motorcar
w/maxspeed:motorcycle
END
} | grep -v '^#' | tee "$out/filters.txt"
osmium tags-filter --no-progress --expressions "$out/filters.txt" -f osm.gz,add_metadata=false -o "$out/pick.osm.gz" "$extract"
osmium tags-count --no-progress "$out/pick.osm.gz" type=restriction highway=traffic_signals crossing=traffic_signals maxspeed maxspeed:motorcar \
  maxspeed:motorcycle | tee "$out/counts.txt"
ls -l "$out"
