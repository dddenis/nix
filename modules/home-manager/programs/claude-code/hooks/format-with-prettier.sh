#!/usr/bin/env bash

file=$(jq -r '.tool_input.file_path // empty' 2>/dev/null)
[ -f "$file" ] || exit 0

project=$(cd "$(dirname "$file")" && pwd) || exit 0
file=$project/$(basename "$file")

until jq -e '.devDependencies.prettier // .dependencies.prettier' "$project/package.json" >/dev/null 2>&1; do
  if [ -e "$project/.git" ] || [ "$project" = / ]; then exit 0; fi
  project=$(dirname "$project")
done

modules=$project
until [ -x "$modules/node_modules/.bin/prettier" ]; do
  if [ -e "$modules/.git" ] || [ "$modules" = / ]; then exit 0; fi
  modules=$(dirname "$modules")
done

cd "$project" || exit 0
"$modules/node_modules/.bin/prettier" --write --ignore-unknown "$file" >/dev/null 2>&1
exit 0
