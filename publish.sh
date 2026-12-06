#!/bin/bash
# Atajo: ./publish.sh = tools/publish.sh (ver tools/publish.sh --help y tools/README.md)
exec "$(cd "$(dirname "$0")" && pwd)/tools/publish.sh" "$@"
