#!/usr/bin/env bash
# Persist the agent's memory (data/: database, channel profile, analysis) between
# GitHub Actions runs on an orphan branch called "state".
#   ci_state.sh restore   -> copy the state branch's data/ into the workspace
#   ci_state.sh save      -> commit the workspace's data/ to the state branch
set -euo pipefail
cmd="${1:?restore|save}"
repo_url="${STATE_REMOTE:-https://x-access-token:${GITHUB_TOKEN:-}@github.com/${GITHUB_REPOSITORY:-}.git}"
work="$(mktemp -d)"

case "$cmd" in
  restore)
    if git ls-remote --exit-code --heads "$repo_url" state >/dev/null 2>&1; then
      git clone --quiet --depth 1 --branch state "$repo_url" "$work/state"
      mkdir -p data
      cp -a "$work/state/data/." data/
      echo "restored state: $(ls data | tr '\n' ' ')"
    else
      echo "no state branch yet; starting fresh"
    fi
    ;;
  save)
    if git ls-remote --exit-code --heads "$repo_url" state >/dev/null 2>&1; then
      git clone --quiet --depth 1 --branch state "$repo_url" "$work/state"
    else
      git init --quiet "$work/state"
      git -C "$work/state" checkout --quiet --orphan state
      git -C "$work/state" remote add origin "$repo_url"
    fi
    rm -rf "$work/state/data"
    mkdir -p "$work/state/data"
    cp -a data/. "$work/state/data/"
    cd "$work/state"
    git config user.name "ariyamo-agent"
    git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
    git add -A -f data
    if git diff --cached --quiet; then
      echo "state unchanged"
    else
      git commit --quiet -m "agent state $(date -u +%Y-%m-%dT%H:%MZ) run ${GITHUB_RUN_ID:-local}"
      for i in 1 2 3 4; do git push --quiet origin HEAD:state && break || sleep $((i * 5)); done
      echo "state saved"
    fi
    ;;
  *) echo "usage: $0 restore|save" >&2; exit 2 ;;
esac
