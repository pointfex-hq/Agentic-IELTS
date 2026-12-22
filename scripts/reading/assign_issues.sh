#!/usr/bin/env bash
# Assign existing, unassigned Reading issues to their owners without creating anything new.
#
#   ./scripts/reading/assign_issues.sh            # dry run for all roles
#   DRY_RUN=0 ./scripts/reading/assign_issues.sh  # apply
#   DRY_RUN=0 ./scripts/reading/assign_issues.sh E   # only role E
#
# A user that is not a collaborator yet (invitation not accepted) is skipped with a message.
set -euo pipefail
# shellcheck source=lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

need gh
[ -f "$TSV" ] || die "WBS file not found: $TSV"
gh auth status >/dev/null 2>&1 || die "gh is not logged in. Run: gh auth login"
ONLY="${1:-}"

EXISTING="$(existing_issues)"
declare -A COLLAB=()
assigned=0; skipped=0; missing=0

while IFS=$'\t' read -r id day wp title owner role deps hours done_when; do
  [ -n "$id" ] || continue
  [ -z "$ONLY" ] || [ "$ONLY" = "$owner" ] || continue
  line="$(printf '%s\n' "$EXISTING" | awk -F'\t' -v id="[$id]" 'index($2, id) == 1 { print; exit }')"
  if [ -z "$line" ]; then echo "no issue for $id (run kickoff.sh first)"; missing=$((missing+1)); continue; fi
  num="${line%%$'\t'*}"; count="${line##*$'\t'}"
  [ "$count" = "0" ] || continue
  user="$(user_for "$owner")"
  if [ -z "$user" ]; then echo "skip   $id: no username for role $owner in team.env"; skipped=$((skipped+1)); continue; fi
  if [ -z "${COLLAB[$owner]:-}" ]; then
    if is_collaborator "$user"; then COLLAB[$owner]=yes; else COLLAB[$owner]=no; fi
  fi
  if [ "${COLLAB[$owner]}" != yes ]; then
    echo "skip   $id: $user has not accepted the repository invitation yet"; skipped=$((skipped+1)); continue
  fi
  act gh issue edit "$num" --repo "$REPO" --add-assignee "$user"
  echo "assign #$num [$id] -> $user"; assigned=$((assigned+1))
done < <(wbs_rows)

echo "Assigned: $assigned, skipped: $skipped, without issue: $missing"
[ "$DRY_RUN" = "1" ] && echo "This was a dry run. Run it again with DRY_RUN=0 to apply."
exit 0
