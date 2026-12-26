#!/bin/bash
# What GitHub runs for the branch "law": law_run.sh <extract> <folder for the result>
set -euo pipefail
extract=$1
out=$2
osmium fileinfo -e "$extract" > "$out/fileinfo.txt"
