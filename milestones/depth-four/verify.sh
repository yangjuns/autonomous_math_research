#!/bin/sh
# Build in isolation. No precompiled project objects or network access needed.
set -eu
cd "$(dirname "$0")"
case "$(lean --version)" in
    "Lean (version 4.19.0,"*) ;;
    *) echo "Expected Lean 4.19.0" >&2; exit 1 ;;
esac
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
modules='Reduction Model Semantics Trees Upper Lower Sets Main Audit'
for module in $modules; do
    cp "$module.lean" "$work/"
done
cp lean-toolchain "$work/"
cd "$work"
export LEAN_PATH=.
for module in $modules; do
    echo "Checking $module.lean"
    lean -DwarningAsError=true -o "$module.olean" "$module.lean" > "$module.log" || {
        cat "$module.log" >&2
        exit 1
    }
    cat "$module.log"
done
printf '%s\n' "'WidthFive.sharp' depends on axioms: [propext, Classical.choice, Quot.sound]" > allowed.log
cmp allowed.log Audit.log
echo 'PASS: WidthFive.sharp and its expanded specification'
