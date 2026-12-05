#!/bin/sh
# CleanYourTVBetter builder (admin menu) for macOS and Linux: ./build.sh
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then PY=python3
elif command -v python >/dev/null 2>&1; then PY=python
else
  echo "PYTHON 3 WAS NOT FOUND."
  if [ "$(uname)" = "Darwin" ]; then echo "INSTALL IT WITH: brew install python   (OR FROM PYTHON.ORG)"
  else echo "INSTALL IT WITH YOUR PACKAGE MANAGER, E.G.: sudo apt install python3 python3-pip"; fi
  exit 1
fi
exec "$PY" tools/builder.py "$@"
