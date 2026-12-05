#!/bin/sh
# Double-click in Finder to open the CleanYourTVBetter builder in Terminal.
cd "$(dirname "$0")" || exit 1
exec ./build.sh "$@"
