#!/bin/sh
set -eu

usage() {
    printf '%s\n' 'Usage: demo/run_demo.sh [--backend fake|archil-exec|archil-sandbox]'
}

backend=fake
case "$#" in
    0) ;;
    1)
        if [ "$1" = "--help" ]; then
            usage
            exit 0
        fi
        usage >&2
        exit 2
        ;;
    2)
        if [ "$1" != "--backend" ]; then
            usage >&2
            exit 2
        fi
        backend=$2
        ;;
    *) usage >&2; exit 2 ;;
esac

case "$backend" in
    fake|archil-exec|archil-sandbox) ;;
    *) usage >&2; exit 2 ;;
esac

cd "$(dirname "$0")/.."

run_sample() {
    printf '\n=== %s ===\n' "$2"
    python3 -m pkg_detonate run "pkg_detonate/samples/$1" --backend "$backend" --color never
}

run_sample startup 'Startup file changes'
run_sample polite 'Polite install'
run_sample copy_canary 'Synthetic key copy'
