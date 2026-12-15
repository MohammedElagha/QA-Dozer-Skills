#!/usr/bin/env bash
# QADozer installer: copies self-contained skill directories into an Agent Skills location.
# Safe by default: never overwrites skills it did not install (unless --force, which backs them up),
# never touches unrelated skills, idempotent, supports --dry-run.
set -euo pipefail

VERSION="1.3.4"
MARKER=".qadozer-install"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ALL_SKILLS="qadozer-analyzer qadozer-architecture qadozer-functional qadozer-security qadozer-performance qadozer-e2e qadozer-reporter qadozer-responder qadozer-docs qadozer-risk-assessment"

usage() {
  cat <<EOF
QADozer installer v$VERSION

Usage: scripts/install.sh [--agent claude|codex|cursor] [target] [options]

Agent (default claude) selects the skills directory used by --project / --user:
  claude   DIR/.claude/skills   ~/.claude/skills
  codex    DIR/.agents/skills   ~/.agents/skills
  cursor   DIR/.cursor/skills   ~/.cursor/skills

Target (choose one; default --project .):
  --project [DIR]   install into the agent's project skills directory under DIR
  --user            install into the agent's personal skills directory under ~
  --dest PATH       install into any Agent Skills directory (overrides --agent)

Options:
  --skills LIST     comma-separated skills (full or short names, e.g. security,reporter).
                    Default: all nine skills + the 'qadozer' orchestrator.
  --no-orchestrator do not install the 'qadozer' workflow entry skill
  --update          refresh only QADozer-managed skills already at the target (installs nothing new)
  --uninstall       remove QADozer-installed skills from the target (only ones with the install marker)
  --force           replace same-named skills NOT installed by QADozer (old copy is backed up)
  --hook / --no-hook  register (or skip) the Claude Code Stop hook that enforces the risk gate. Default: registered for
                    --agent claude --project (writes DIR/.claude/settings.json), not registered for --user.
                    Other agents have no verified lifecycle hook: their gate is `qdz.py gate`, advisory unless you call it.
  --dry-run         print actions without changing anything
  --list            list installed QADozer skills at the target
  -h, --help        show this help

Updating = running the same install command again (QADozer-managed skills are replaced in place).
EOF
}

TARGET=""; SCOPE="project"; PROJ="."; AGENT="claude"; SKILLS=""; ORCH=1; UPDATE=0; UNINSTALL=0; FORCE=0; DRY=0; LIST=0; HOOK=auto
while [[ $# -gt 0 ]]; do
  case "$1" in
    --agent) [[ $# -gt 1 ]] || { echo "--agent needs claude|codex|cursor" >&2; exit 2; }; AGENT="$2"; shift ;;
    --project) SCOPE="project"; if [[ $# -gt 1 && "${2:0:2}" != "--" ]]; then PROJ="$2"; shift; fi ;;
    --user) SCOPE="user" ;;
    --dest) [[ $# -gt 1 ]] || { echo "--dest needs a path" >&2; exit 2; }; TARGET="$2"; shift ;;
    --update) UPDATE=1 ;;
    --skills) [[ $# -gt 1 ]] || { echo "--skills needs a list" >&2; exit 2; }; SKILLS="$2"; shift ;;
    --no-orchestrator) ORCH=0 ;;
    --uninstall) UNINSTALL=1 ;;
    --force) FORCE=1 ;;
    --hook) HOOK=yes ;;
    --no-hook) HOOK=no ;;
    --dry-run) DRY=1 ;;
    --list) LIST=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done
case "$AGENT" in
  claude) ADIR=".claude" ;;
  codex)  ADIR=".agents" ;;   # Codex: .agents/skills (repo) and ~/.agents/skills (user)
  cursor) ADIR=".cursor" ;;   # Cursor: .cursor/skills (project) and ~/.cursor/skills (user)
  *) echo "unknown agent: $AGENT (expected claude, codex or cursor)" >&2; exit 2 ;;
esac
if [[ -z "$TARGET" ]]; then
  if [[ "$SCOPE" == "user" ]]; then TARGET="$HOME/$ADIR/skills"; else TARGET="$PROJ/$ADIR/skills"; fi
fi

run() { if [[ $DRY -eq 1 ]]; then echo "[dry-run] $*"; else "$@"; fi; }
src_dir() { if [[ "$1" == "qadozer" ]]; then echo "$SRC/orchestrator/qadozer"; else echo "$SRC/skills/$1"; fi; }

# Resolve the skill list
selected=()
if [[ -z "$SKILLS" || "$SKILLS" == "all" ]]; then
  for s in $ALL_SKILLS; do selected+=("$s"); done
  [[ $ORCH -eq 1 ]] && selected+=("qadozer")
else
  IFS=',' read -r -a req <<< "$SKILLS"
  for s in "${req[@]}"; do
    s="$(echo "$s" | tr -d '[:space:]')"; [[ -z "$s" ]] && continue
    [[ "$s" == "qadozer" || "$s" == "orchestrator" ]] && { selected+=("qadozer"); continue; }
    [[ "$s" == qadozer-* ]] || s="qadozer-$s"
    if [[ " $ALL_SKILLS " != *" $s "* ]]; then echo "unknown skill: $s" >&2; exit 2; fi
    selected+=("$s")
  done
fi

if [[ $LIST -eq 1 ]]; then
  found=0
  for d in "$TARGET"/*/; do
    [[ -f "$d$MARKER" ]] || continue
    found=1; echo "$(basename "$d")  ($(grep -m1 '^version=' "$d$MARKER" | cut -d= -f2))"
  done
  [[ $found -eq 1 ]] || echo "no QADozer skills installed in $TARGET"
  exit 0
fi

if [[ $UNINSTALL -eq 1 ]]; then
  [[ -z "$SKILLS" ]] && selected=($ALL_SKILLS qadozer)
  removed=0
  for s in "${selected[@]}"; do
    d="$TARGET/$s"
    if [[ -d "$d" && -f "$d/$MARKER" ]]; then run rm -rf "$d"; echo "removed $d"; removed=$((removed+1))
    elif [[ -d "$d" ]]; then echo "skip $d (not installed by QADozer - left untouched)"; fi
  done
  echo "uninstalled $removed skill(s) from $TARGET"
  exit 0
fi

command -v python3 >/dev/null 2>&1 || echo "warning: python3 not found - skills work, but the qdz.py helper (registry, reports, validation) needs Python 3.8+" >&2

run mkdir -p "$TARGET"
installed=0; updated=0; skipped=0
stamp="$(date +%Y%m%d%H%M%S)"
for s in "${selected[@]}"; do
  src="$(src_dir "$s")"; dst="$TARGET/$s"
  [[ -f "$src/SKILL.md" ]] || { echo "missing source skill: $src" >&2; exit 1; }
  action="install"
  if [[ $UPDATE -eq 1 && ! -f "$dst/$MARKER" ]]; then continue; fi
  if [[ -e "$dst" ]]; then
    if [[ -f "$dst/$MARKER" ]]; then action="update"
    elif [[ $FORCE -eq 1 ]]; then
      run mv "$dst" "$dst.bak-$stamp"; echo "backed up existing $dst -> $dst.bak-$stamp"
    else
      echo "skip $dst: exists and was not installed by QADozer (use --force to replace it with a backup)" >&2
      skipped=$((skipped+1)); continue
    fi
  fi
  tmp="$TARGET/.$s.tmp-$$"
  run rm -rf "$tmp"
  run cp -R "$src" "$tmp"
  if [[ $DRY -eq 0 ]]; then
    printf 'version=%s\nsource=%s\ninstalled_at=%s\n' "$VERSION" "QA-Dozer-Skills" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$tmp/$MARKER"
    chmod +x "$tmp/scripts/qdz.py" 2>/dev/null || true
  fi
  if [[ "$action" == "update" ]]; then run rm -rf "$dst"; updated=$((updated+1)); else installed=$((installed+1)); fi
  run mv "$tmp" "$dst"
  echo "$action: $dst"
done

echo "done: $installed installed, $updated updated, $skipped skipped -> $TARGET"
if [[ $UPDATE -eq 0 && " ${selected[*]} " == *" qadozer "* ]]; then
  for s in $ALL_SKILLS; do
    [[ -d "$TARGET/$s" ]] || echo "note: orchestrator installed but $s is missing in $TARGET (install it or invoke skills individually)"
  done
fi
if [[ "$AGENT" == "claude" && "$HOOK" != "no" && " ${selected[*]} " == *" qadozer "* ]] && command -v python3 >/dev/null 2>&1; then
  if [[ "$HOOK" == "yes" || "$SCOPE" == "project" ]]; then
    if [[ -n "$PROJ" && "$SCOPE" == "project" ]]; then SETTINGS="$PROJ/.claude/settings.json"; else SETTINGS="$HOME/.claude/settings.json"; fi
    if [[ -f "$TARGET/qadozer/scripts/qdz.py" ]]; then
      QDZ="$(cd "$TARGET/qadozer/scripts" && pwd)/qdz.py"
      if [[ $DRY -eq 1 ]]; then echo "[dry-run] register Stop hook in $SETTINGS"; else python3 "$QDZ" hook install --settings "$SETTINGS" --qdz "$QDZ"; fi
    fi
  fi
fi
[[ $skipped -eq 0 ]] || exit 3
