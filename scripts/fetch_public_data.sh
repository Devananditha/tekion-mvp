#!/usr/bin/env bash
# Fetch the public datasets used by benchmarks/public_benchmarks.py into data/external (never committed).
#   JSPLIB: standard job-shop benchmark instances with proven optima (github.com/tamy0612/JSPLIB)
#   SampleCarServiceData: a Volkswagen dealer's service history, 2005-2013 (github.com/selmandikici/SampleCarServiceData).
#     It has no licence file: PRAVEX reads only date, model and invoice amount for local evaluation and does not
#     redistribute it. Personal columns are never read.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/external
[[ -d data/external/jsplib ]] || git clone --depth 1 https://github.com/tamy0612/JSPLIB data/external/jsplib
[[ -d data/external/SampleCarServiceData ]] || git clone --depth 1 https://github.com/selmandikici/SampleCarServiceData data/external/SampleCarServiceData
echo "public data ready in data/external"
