#!/usr/bin/env bash
# Create (or switch to) your task branch from the latest dev and print the instruction for your agent.
#
#   ./scripts/reading/start_task.sh R-12
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

id="${1:-}"
[[ "$id" =~ ^R-[0-9]{2}$ ]] || die "usage: $0 R-xx   (for example R-12)"
[ -f "$TSV" ] || die "WBS file not found: $TSV (pull the latest dev first)"
[ -f "$ROOT/prompts/$id.md" ] || die "no prompt file prompts/$id.md (pull the latest dev first)"

title="$(awk -F'\t' -v id="$id" '$1 == id { print $4; exit }' "$TSV")"
[ -n "$title" ] || die "$id is not in $TSV"
slug="$(printf '%s' "$title" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9]+/-/g; s/^-+|-+$//g' | cut -d- -f1-5)"
branch="feat/$id-$slug"

cd "$ROOT"
git diff --quiet && git diff --cached --quiet || die "you have uncommitted changes. Commit or stash them first."
git fetch origin "$BASE_BRANCH" --quiet
if git show-ref --verify --quiet "refs/heads/$branch"; then
  git checkout "$branch"
  echo "Switched to existing branch $branch (rebase it on origin/$BASE_BRANCH when you are ready)."
else
  git checkout -b "$branch" "origin/$BASE_BRANCH"
  echo "Created $branch from origin/$BASE_BRANCH."
fi

cat <<MSG

Task $id: $title
Prompt: prompts/$id.md

Give your coding agent this instruction:

  Read AGENTS.md, docs/MASTER_CONTEXT.md and docs/MASTER_CONTEXT_READING.md, then execute prompts/$id.md.

When it is done: review the diff, run 'make lint test', push the branch and open a PR to $BASE_BRANCH titled
"[$id] $title" with 'Refs #<issue number>'.
MSG
