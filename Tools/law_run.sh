#!/bin/bash
# What GitHub runs for the branch "law": law_run.sh <extract> <folder for the result>
set -euo pipefail
extract=$1
out=$2
tools=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$out"
stamp=$(osmium fileinfo -g header.option.osmosis_replication_timestamp "$extract")
echo "map of $stamp"

# With the place of every node written into the ways nobody has to look 47 million nodes up.
osmium add-locations-to-ways --no-progress --ignore-missing-nodes -o "$work/map.osm.pbf" "$extract"
opl=opl,locations_on_ways=true,add_metadata=false
osmium tags-filter --no-progress -R -f "$opl" -o "$work/roads.opl" "$work/map.osm.pbf" \
  w/highway=motorway,trunk,primary,secondary,tertiary,motorway_link,trunk_link,primary_link,secondary_link,tertiary_link,unclassified,residential,living_street,service,pedestrian
osmium tags-filter --no-progress -R -f "$opl" -o "$work/houses.opl" "$work/map.osm.pbf" w/building
osmium tags-filter --no-progress -R -f opl,add_metadata=false -o "$work/nodes.opl" "$work/map.osm.pbf" \
  n/place n/traffic_sign n/traffic_sign:forward n/traffic_sign:backward n/shop n/amenity n/office n/craft n/tourism n/healthcare n/leisure
osmium tags-filter --no-progress -o "$work/land.osm.pbf" "$extract" \
  wr/landuse=residential,commercial,retail,industrial,farmland,forest,orchard,meadow,farmyard,aquaculture,salt_pond,plant_nursery,vineyard \
  wr/natural=wood,scrub,wetland,water,grassland,heath
osmium export --no-progress --geometry-types=polygon -f geojsonseq -o "$work/land.geojsonseq" "$work/land.osm.pbf"
osmium tags-filter --no-progress -o "$work/communes.osm.pbf" "$extract" r/boundary=administrative
osmium export --no-progress --geometry-types=polygon -f geojsonseq -o "$work/communes.geojsonseq" "$work/communes.osm.pbf"
ls -l "$work"

# The roofs are the same for all maps of a month: roofs.py has read them before, or this run does without.
roofs=${ROOFS:-}
[ -n "$roofs" ] && [ -s "$roofs/roofs.npy" ] || roofs=
python=${PYTHON:-python3}
"$python" -X utf8 -B "$tools/road_base.py" "$work" "$stamp" "$work/road_base.txt" ${roofs:+"$roofs/roofs.npy"}
[ -n "$roofs" ] && cp "$roofs/roofs.txt" "$out/"
cp "$work/road_base.txt.counts.txt" "$out/counts.txt"
xz -T0 -6 -k -c "$work/road_base.txt" > "$out/road_base.txt.xz"
if [ -f "$tools/road_kinds.py" ]; then
  python3 -X utf8 -B "$tools/road_kinds.py" "$work/road_base.txt" "$out"
fi
if [ -f "$tools/road_forks.py" ]; then
  python3 -X utf8 -B "$tools/road_forks.py" "$work/road_base.txt" "$out/vn.wnforks"
fi
ls -l "$out"
