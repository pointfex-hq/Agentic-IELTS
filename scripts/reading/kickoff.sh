#!/usr/bin/env bash
# Create the labels, the milestone and one GitHub issue per Reading task, assign them, and post
# the "Depends on" comments. Safe to run again: tasks that already have an issue are skipped.
#
#   ./scripts/reading/kickoff.sh                 # dry run, prints what it would do
#   DRY_RUN=0 ./scripts/reading/kickoff.sh       # do it
#
# Run it from a checkout of `dev` after the Reading kit PR has been merged.
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

need gh
[ -f "$TSV" ] || die "WBS file not found: $TSV (is the kit merged into this checkout?)"
gh auth status >/dev/null 2>&1 || die "gh is not logged in. Run: gh auth login"

echo "Repository: $REPO   Dry run: $DRY_RUN   Milestone: $MILESTONE_TITLE"

# ---- labels (idempotent) -------------------------------------------------------------------
label() { act gh label create "$1" --repo "$REPO" --color "$2" --description "$3" --force; }
label "task"          "1d76db" "One WBS task = one issue = one PR"
label "reading"       "5319e7" "Reading module"
label "day: D1"       "0e8a16" "Sprint day 1"
label "day: D2"       "fbca04" "Sprint day 2"
label "day: D3"       "f9d0c4" "Sprint day 3"
label "day: stretch"  "c5def5" "Stretch task, only if the team is ahead"
for r in "Backend lead" "AI/LLM" "Content pipeline" "Frontend" "Full-stack and QA"; do
  label "role: $r" "bfd4f2" "Owner role"
done
wbs_rows | cut -f3 | sort -u | while IFS= read -r wp; do
  label "wp: ${wp#WP? }" "ededed" "$wp" >/dev/null 2>&1 || true
done

# ---- milestone -----------------------------------------------------------------------------
if gh api "repos/$REPO/milestones?state=all&per_page=100" --jq '.[].title' | grep -Fxq "$MILESTONE_TITLE"; then
  echo "Milestone exists."
else
  act gh api "repos/$REPO/milestones" -f title="$MILESTONE_TITLE" -f description="Reading module, one 3-day sprint" >/dev/null
fi

# ---- issues --------------------------------------------------------------------------------
EXISTING="$(existing_issues || true)"
declare -A NUMBER=()        # task id -> issue number
declare -A CREATED=()       # task id -> 1 when created in this run
declare -A COLLAB=()        # role letter -> yes/no
pending_assign=""

collab_ok() {
  local letter="$1" user
  user="$(user_for "$letter")"
  if [ -z "${COLLAB[$letter]:-}" ]; then
    if is_collaborator "$user"; then COLLAB[$letter]=yes; else COLLAB[$letter]=no; fi
  fi
  [ "${COLLAB[$letter]}" = yes ]
}

while IFS=$'\t' read -r id day wp title owner role deps hours done_when; do
  [ -n "$id" ] || continue
  num="$(printf '%s\n' "$EXISTING" | issue_number_of "$id" || true)"
  if [ -n "$num" ]; then
    NUMBER[$id]="$num"
    echo "skip   [$id] exists as #$num"
    continue
  fi
  prompt_file="$ROOT/prompts/$id.md"
  [ -f "$prompt_file" ] || die "missing prompt file $prompt_file"

  body="$(mktemp)"
  {
    echo "**Task $id** · $wp · Owner role $owner ($role) · Plan day $day · $hours h with an agent"
    echo
    echo "**Depends on:** ${deps//,/, }"
    echo
    echo "**Done when:** $done_when"
    echo
    echo "## How to start"
    echo '1. `git checkout dev && git pull`'
    echo "2. \`./scripts/reading/start_task.sh $id\`"
    echo "3. Tell your coding agent: *Read AGENTS.md, docs/MASTER_CONTEXT.md and docs/MASTER_CONTEXT_READING.md, then execute prompts/$id.md.*"
    echo "4. Review the diff, run \`make lint test\`, open a PR to \`dev\` titled \`[$id] $title\` with \`Refs #<this issue>\` (use \`Closes\` only when every criterion is met)."
    echo
    echo "<details><summary>Full task prompt (same text as prompts/$id.md)</summary>"
    echo
    cat "$prompt_file"
    echo
    echo "</details>"
  } > "$body"

  case "$day" in D1|D2|D3) day_label="day: $day" ;; *) day_label="day: stretch" ;; esac
  args=(--repo "$REPO" --title "[$id] $title" --body-file "$body"
        --label task --label reading --label "$day_label" --label "role: $role" --label "wp: ${wp#WP? }"
        --milestone "$MILESTONE_TITLE")
  user="$(user_for "$owner")"
  assign_name=""
  if [ -n "$user" ] && collab_ok "$owner"; then
    args+=(--assignee "$user")
    assign_name="$user"
  else
    pending_assign+="$id "
  fi

  if [ "$DRY_RUN" = "1" ]; then
    echo "create [$id] $title  (assignee: ${assign_name:-none}, labels: $day_label, role: $role)"
    NUMBER[$id]="<$id>"
  else
    url="$(gh issue create "${args[@]}")"
    NUMBER[$id]="${url##*/}"
    echo "create [$id] -> #${NUMBER[$id]}"
  fi
  CREATED[$id]=1
  rm -f "$body"
done < <(wbs_rows)

# ---- dependency comments (only on issues created now) --------------------------------------
while IFS=$'\t' read -r id day wp title owner role deps hours done_when; do
  [ -n "${CREATED[$id]:-}" ] || continue
  [ "$deps" != "-" ] || continue
  text="Depends on:"
  for d in ${deps//,/ }; do
    text+=" #${NUMBER[$d]:-?} ($d)"
  done
  if [ "$DRY_RUN" = "1" ]; then
    echo "comment [$id] $text"
  else
    gh issue comment "${NUMBER[$id]}" --repo "$REPO" --body "$text" >/dev/null
  fi
done < <(wbs_rows)

echo
echo "Done. Created: ${#CREATED[@]}, already existed: $(( ${#NUMBER[@]} - ${#CREATED[@]} ))."
if [ -n "$pending_assign" ]; then
  echo "Unassigned (owner is not a collaborator yet or has no username in team.env): $pending_assign"
  echo "When they have accepted the invitation run: DRY_RUN=0 ./scripts/reading/assign_issues.sh"
fi
[ "$DRY_RUN" = "1" ] && echo "This was a dry run. Run it again with DRY_RUN=0 to apply."
exit 0
