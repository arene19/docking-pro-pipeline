#!/usr/bin/env bash
# jobs_pro.sh <colour> <base-url>: two vina runs in one station (registry), then a covalent run in its own station
SP=/c/Users/Admin/AppData/Local/Temp/claude/s/576883435400/scratchpad; cd $SP/tools
c=$1; B=$2
python run_job.py $B rev-pro-$c A_$c --max-ligands 2 --timeout 900
python run_job.py $B rev-pro-$c B_$c --reuse-station --max-ligands 2 --timeout 900
python run_job.py $B rev-cov-$c COV_$c --covalent --max-ligands 1 --timeout 900
