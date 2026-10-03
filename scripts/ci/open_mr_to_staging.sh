#!/usr/bin/env sh
# Create (or reuse) a Merge Request: v2/foundation → staging.
# Requires: GITLAB_TOKEN (Project Access Token with api scope)
# Optional: CI_API_V4_URL, CI_PROJECT_ID (set automatically in GitLab CI)
set -eu

API="${CI_API_V4_URL:-https://gitlab.com/api/v4}"
PROJECT_ID="${CI_PROJECT_ID:?CI_PROJECT_ID required}"
SOURCE="${CI_COMMIT_BRANCH:-v2/foundation}"
TARGET="staging"
TOKEN="${GITLAB_TOKEN:-}"
ASSIGNEE="${GITLAB_MR_ASSIGNEE:-minhajsinanvp}"

if [ -z "$TOKEN" ]; then
  echo "ERROR: set CI/CD variable GITLAB_TOKEN (Project Access Token, api scope)."
  echo "Until then, open an MR manually:"
  echo "  git push -o merge_request.create -o merge_request.target=staging \\"
  echo "    -o merge_request.assign=${ASSIGNEE}"
  exit 1
fi

echo "==> Looking for open MR ${SOURCE} → ${TARGET}"
EXISTING="$(
  curl -sS --header "PRIVATE-TOKEN: ${TOKEN}" \
    --get "${API}/projects/${PROJECT_ID}/merge_requests" \
    --data-urlencode "state=opened" \
    --data-urlencode "source_branch=${SOURCE}" \
    --data-urlencode "target_branch=${TARGET}"
)"

IID="$(printf '%s' "$EXISTING" | sed -n 's/.*"iid":\([0-9]*\).*/\1/p' | head -n1)"
WEB="$(printf '%s' "$EXISTING" | sed -n 's/.*"web_url":"\([^"]*\)".*/\1/p' | head -n1 | sed 's/\\u0026/\&/g')"

if [ -n "$IID" ]; then
  echo "MR !${IID} already open${WEB:+ — $WEB}"
  echo "Push already updated the source branch; merge manually when ready."
  exit 0
fi

ASSIGNEE_ID="$(
  curl -sS --header "PRIVATE-TOKEN: ${TOKEN}" \
    --get "${API}/users" \
    --data-urlencode "username=${ASSIGNEE}" \
    | sed -n 's/.*"id":\([0-9]*\).*/\1/p' | head -n1
)"

TITLE="Release: ${SOURCE} → ${TARGET}"
DESC="Auto-opened by CI after push to \\\`${SOURCE}\\\`.\\n\\nMerge **manually** when ready — that triggers the staging deploy pipeline.\\n\\nAssignee: \\\`${ASSIGNEE}\\\`."

ASSIGNEE_JSON=""
if [ -n "$ASSIGNEE_ID" ]; then
  ASSIGNEE_JSON=", \"assignee_ids\": [${ASSIGNEE_ID}]"
  echo "==> Will assign MR to ${ASSIGNEE} (id ${ASSIGNEE_ID})"
else
  echo "WARN: could not resolve assignee ${ASSIGNEE}; MR will be unassigned"
fi

echo "==> Creating MR ${SOURCE} → ${TARGET}"
RESP="$(
  curl -sS --request POST \
    --header "PRIVATE-TOKEN: ${TOKEN}" \
    --header "Content-Type: application/json" \
    --data "{
      \"source_branch\": \"${SOURCE}\",
      \"target_branch\": \"${TARGET}\",
      \"title\": \"${TITLE}\",
      \"description\": \"${DESC}\",
      \"remove_source_branch\": false
      ${ASSIGNEE_JSON}
    }" \
    "${API}/projects/${PROJECT_ID}/merge_requests"
)"

NEW_IID="$(printf '%s' "$RESP" | sed -n 's/.*"iid":\([0-9]*\).*/\1/p' | head -n1)"
NEW_WEB="$(printf '%s' "$RESP" | sed -n 's/.*"web_url":"\([^"]*\)".*/\1/p' | head -n1 | sed 's/\\u0026/\&/g')"

if [ -z "$NEW_IID" ]; then
  echo "Failed to create MR. Response:"
  echo "$RESP"
  exit 1
fi

echo "Opened MR !${NEW_IID}${NEW_WEB:+ — $NEW_WEB}"
echo "Merge it manually in GitLab to deploy staging."
