#!/usr/bin/env bash
# Shared helpers for the Reading sprint scripts. Source this file, do not run it.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
# shellcheck source=team.env
source "$SCRIPT_DIR/team.env"

REPO="${REPO:-$DEFAULT_REPO}"
TSV="${TSV:-$ROOT/docs/wbs/reading_wbs_tasks.tsv}"
DRY_RUN="${DRY_RUN:-1}"

die() { echo "error: $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "'$1' is not installed or not on PATH"; }

# Print a command in dry-run mode, run it otherwise.
act() {
  if [ "$DRY_RUN" = "1" ]; then
    printf '[dry-run]'; printf ' %q' "$@"; printf '\n'
  else
    "$@"
  fi
}

user_for() {
  case "$1" in
    A) echo "${GH_USER_A:-}" ;;
    B) echo "${GH_USER_B:-}" ;;
    C) echo "${GH_USER_C:-}" ;;
    D) echo "${GH_USER_D:-}" ;;
    E) echo "${GH_USER_E:-}" ;;
    *) echo "" ;;
  esac
}

# 0 when the user can be assigned (a collaborator with access), non-zero otherwise.
is_collaborator() {
  [ -n "$1" ] && gh api "repos/$REPO/collaborators/$1" --silent >/dev/null 2>&1
}

# Tab-separated rows of the WBS without the header line.
wbs_rows() { tail -n +2 "$TSV"; }

# Existing issues as "number<TAB>title<TAB>assignee count".
existing_issues() {
  gh issue list --repo "$REPO" --state all --limit 1000 \
    --json number,title,assignees \
    --jq '.[] | "\(.number)\t\(.title)\t\(.assignees | length)"'
}

# Look up the issue number of a task id in the output of existing_issues (stdin).
issue_number_of() {
  awk -F'\t' -v id="[$1]" 'index($2, id) == 1 { print $1; exit }'
}
