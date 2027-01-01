#!/bin/sh
set -e
for link in /usr/lib/FORMA /usr/bin/forma-desktop; do
  if [ -L "$link" ]; then rm "$link"; fi
done
