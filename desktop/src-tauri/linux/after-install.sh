#!/bin/sh
# GaryCAD was called FORMA. Agent apps and shortcuts that still point there find it for one more version.
set -e
[ -e /usr/lib/FORMA ] || ln -s garycad /usr/lib/FORMA
[ -e /usr/bin/forma-desktop ] || ln -s garycad-desktop /usr/bin/forma-desktop
