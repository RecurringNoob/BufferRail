#!/usr/bin/env bash
# NumPy for Lambda (Linux x86_64, Python 3.12) without Docker. Re-run after changing numpy.
set -euo pipefail
rm -rf build/layer && mkdir -p build/layer/python
pip install numpy --platform manylinux2014_x86_64 --only-binary=:all: --python-version 3.12 --target build/layer/python -q
du -sh build/layer
