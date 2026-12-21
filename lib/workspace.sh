# ==========================================================================
# workspace.sh -- the single source of truth for the research workspace.
#
# A research workspace is one directory in the host repository (for example
# research/<name>/) that holds ALL mutable research state of one study. The
# harness directory holds only reusable code, templates and documentation; no
# command ever writes research state there.
#
# Sourced by bin/ae, bin/ae-watch, bin/ae-capacity and bin/ae-topup, after they
# set AE_DIR. scripts/reset_project.py and scripts/migrate_workspace.py read the
# WS_* layout lines below, so keep each one on a single line: WS_NAME="path".
# Bash 3.2 compatible (macOS /bin/bash).
# ==========================================================================

# --- layout: paths relative to the workspace root -------------------------
WS_LAYOUT_VERSION="1"
WS_MARKER=".ae-workspace"            # present = an initialised workspace
WS_PROJECT="project"                 # PROJECT.md, config.sh, cluster facts, specifications
WS_CONFIG="project/config.sh"
WS_PROJECT_MD="project/PROJECT.md"
WS_CLUSTER="project/cluster"
WS_OWNER="project/owner"             # the owner's original specifications, verbatim (ae init --spec)
WS_LOGS="logs"                       # STATE, CHECKLIST, FINDINGS, DECISIONS, IMPLEMENTATION-LOG, ledger, YYYY-MM.md
WS_STATE_MD="logs/STATE.md"
WS_CHECKLIST="logs/CHECKLIST.md"
WS_FINDINGS="logs/FINDINGS.md"
WS_IMPL_LOG="logs/IMPLEMENTATION-LOG.md"
WS_LEDGER="logs/LEDGER.jsonl"
WS_WATERMARK="logs/.ae-watch-wm"
WS_ARTIFACTS="artifacts"
WS_EXP="artifacts/exp"               # experiment recipes
WS_INV="artifacts/inv"               # tinker briefs
WS_RESULTS="artifacts/results"       # harvested distillates
WS_HANDOVER="handover"
WS_REPORTS="reports"
WS_REPORT="reports/report.md"
WS_BACKUPS=".reset-backups"
WS_MIGRATED=".ae-migrated"             # written by migrate_workspace.py: from=<legacy dir>, date=
# config.sh values that must differ between workspaces (remote root, tinker prefix, standbys)
WS_UNIQUE_KEYS="AE_REMOTE_ROOT AE_INV_PREFIX AE_DBG_NAME AE_DBG_CPU_NAME AE_DBG_GEN_NAME"
# ... and the values they take when a config does not set them (legacy configs)
WS_UNIQUE_DEFAULTS="AE_REMOTE_ROOT=\$HOME/ae AE_INV_PREFIX=inv AE_DBG_NAME=ae-dbg AE_DBG_CPU_NAME=ae-dbg-cpu AE_DBG_GEN_NAME=ae-dbg-gen"

ws_die() { echo "${AE_PROG:-ae}: $*" >&2; exit "${WS_DIE_CODE:-1}"; }   # the helpers set WS_DIE_CODE=2

# ws_canon <existing absolute path>: the same path with each part in its on-disk letter case.
# On a case-insensitive filesystem (macOS) `pwd -P` keeps the case the user typed; git
# pathspecs and the workspace name must use the real one.
ws_canon() (
    set -f; IFS=/
    out=""
    for c in ${1#/}; do
        [ -n "$c" ] || continue
        if ! ls -1a "${out:-/}" 2>/dev/null | grep -qxF -- "$c"; then
            real=$(ls -1a "${out:-/}" 2>/dev/null | grep -ixF -- "$c" | head -1)
            [ -n "$real" ] && c="$real"
        fi
        out="$out/$c"
    done
    echo "${out:-/}"
)

# --- the two fixed locations ----------------------------------------------
#   AE_DIR  the harness (set by the caller, as a logical path, before sourcing this file)
#   REPO    the host repository: what is pinned and run on the cluster.
#           Default: the directory that contains the harness. Override: AE_REPO.
# REPO is taken from the LOGICAL parent of the harness, so a symlinked harness still serves the
# repository it sits in; both are then stored as physical paths in their on-disk case.
[ -n "${AE_DIR:-}" ] || ws_die "AE_DIR is not set (internal error)"
# The harness's own name in the host (maybe a symlink). Children (ae-topup runs bin/ae by its
# physical path) inherit it, so they leave the same entry out of the clean-tree check.
AE_DIR_NAME="${AE_HARNESS_NAME:-}"
[ -n "$AE_DIR_NAME" ] || { AE_DIR_NAME="${AE_DIR%/}"; AE_DIR_NAME="${AE_DIR_NAME##*/}"; }
export AE_HARNESS_NAME="$AE_DIR_NAME"
case "${AE_REPO:-/}" in /*) ;; *) ws_die "AE_REPO must be an absolute path (got '$AE_REPO')";; esac
REPO="$(cd "${AE_REPO:-$AE_DIR/..}" 2>/dev/null && pwd -P)" \
    || ws_die "host repository '${AE_REPO:-$AE_DIR/..}' is not a directory"
REPO="$(ws_canon "$REPO")"
AE_DIR="$(ws_canon "$(cd "$AE_DIR" && pwd -P)")"
# Children (ae-topup runs bin/ae) must serve the same repository, also through a symlinked harness.
export AE_REPO="$REPO"

# ws_abspath <path> <base>: the absolute physical path (symlinks resolved, on-disk case) of <path>.
# A relative <path> is taken relative to <base>. The path need not exist; a part that does not
# exist yet must be a plain name ('.' and '..' are refused there).
ws_abspath() {
    local p="$1" base="$2" head tail="" name
    case "$p" in /*) ;; *) p="$base/$p";; esac
    while [ "$p" != "/" ] && [ "${p%/}" != "$p" ]; do p="${p%/}"; done
    head="$p"
    while [ ! -d "$head" ]; do
        name="${head##*/}"
        case "$name" in ''|.|..) return 1;; esac
        tail="/$name$tail"; head="${head%/*}"; [ -n "$head" ] || head="/"
    done
    head="$(cd "$head" 2>/dev/null && pwd -P)" || return 1
    head="$(ws_canon "$head")"
    [ "$head" = "/" ] && head=""
    echo "$head$tail"
}

# ws_within <path> <dir>: true when <path>, or one of its existing ancestors, IS <dir>.
# Compares files (-ef), not strings, so a different letter case on a case-insensitive
# filesystem (macOS) or a second name for the same directory cannot get past it.
ws_within() {
    local p="$1" d="$2"
    [ -e "$d" ] || return 1
    while :; do
        if [ -e "$p" ] && [ "$p" -ef "$d" ]; then return 0; fi
        if [ -z "$p" ] || [ "$p" = "/" ]; then return 1; fi
        p="${p%/*}"
    done
}

# ws_rel <abs path>: the path relative to the host repository when inside it, else unchanged.
ws_rel() { case "$1" in "$REPO"/*) echo "${1#"$REPO"/}";; *) echo "$1";; esac; }

# ws_is_legacy <dir>: true when <dir> holds the pre-workspace layout: an ae config.sh (it sets
# AE_REMOTE_REPO) or ae state (state/STATE.md, state/LEDGER.jsonl) at its top. A project's own
# config.sh or state/ does not count.
ws_is_legacy() {
    [ ! -f "$1/$WS_MARKER" ] || return 1
    grep -qs '^[[:space:]]*AE_REMOTE_REPO=' "$1/config.sh" || [ -f "$1/state/STATE.md" ] || [ -f "$1/state/LEDGER.jsonl" ]
}
# ws_migrated_into <legacy dir>: the workspace whose .ae-migrated names <legacy dir>, if any.
ws_migrated_into() {
    local r from
    while IFS= read -r r; do
        [ -n "$r" ] || continue
        from=$(sed -n 's/^from=//p' "$REPO/$r/$WS_MIGRATED" 2>/dev/null)
        case "$from" in "") continue;; /*) ;; *) from="$REPO/$from";; esac
        [ -d "$from" ] && [ "$from" -ef "$1" ] && { echo "$r"; return 0; }
    done < <(ws_roots)
    return 1
}

# ws_migrate_hint <legacy dir>: the command that migrates it.
ws_migrate_hint() {
    local h; h=$(ws_rel "$AE_DIR"); case "$h" in /*) ;; *) h="./$h";; esac
    echo "python3 $h/scripts/migrate_workspace.py --from $(ws_rel "$1") --to research/<name>
    (from the host repository root $REPO; dry run first; procedures/migration.md)"
}

# ws_refuse <message>: stop; when the selected directory holds a legacy workspace, say how to
# migrate it instead (old AE_HOME settings point at such directories).
ws_refuse() {
    if [ -n "${AE_HOME:-}" ] && [ -d "$AE_HOME" ] && ws_is_legacy "$AE_HOME"; then
        ws_die "$1
    $AE_HOME holds a legacy workspace; ae no longer uses it in place. Migrate it:
    $(ws_migrate_hint "$AE_HOME")"
    fi
    ws_die "$1"
}

# ws_select <value of -w, may be empty>: set and export AE_HOME, the selected workspace.
# Sources: the -w/--workspace flag and the AE_HOME environment variable. Both may be given only
# when they name the same directory. Neither: AE_HOME stays empty. There is no default and no
# fallback: an unselected workspace is an error for every command that needs one (ws_require).
# A workspace is a directory inside the host repository: not its root, not under .git/, and
# neither inside nor around the harness.
ws_select() {
    local flag="$1" env="${AE_HOME:-}" a="" b="" r
    if [ -n "$flag" ]; then a="$(ws_abspath "$flag" "$REPO")" || ws_die "invalid workspace path '$flag'"; fi
    if [ -n "$env" ]; then b="$(ws_abspath "$env" "$REPO")" || ws_die "invalid AE_HOME '$env'"; fi
    if [ -n "$a" ] && [ -n "$b" ] && [ "$a" != "$b" ] && ! { [ -e "$a" ] && [ "$a" -ef "$b" ]; }; then
        ws_die "two different workspaces were selected: -w $flag ($a) and AE_HOME=$env ($b).
    Unset AE_HOME, or pass the same workspace to both."
    fi
    AE_HOME="${a:-$b}"
    if [ -n "$AE_HOME" ]; then
        ws_within "$AE_HOME" "$AE_DIR" && ws_refuse "workspace $AE_HOME is inside the harness ($AE_DIR).
    Research state never goes there. Use a directory in the host repository, for example research/<name>/."
        ws_within "$AE_DIR" "$AE_HOME" && ws_refuse "workspace $AE_HOME contains the harness ($AE_DIR).
    Use a dedicated directory, for example research/<name>/."
        { [ "$AE_HOME" = "$REPO" ] || { [ -e "$AE_HOME" ] && [ "$AE_HOME" -ef "$REPO" ]; }; } \
            && ws_refuse "the workspace cannot be the host repository root ($REPO).
    Use a directory inside it, for example research/<name>/."
        ws_within "$AE_HOME" "$REPO" || ws_refuse "workspace $AE_HOME is outside the host repository ($REPO).
    A workspace is a directory inside it, for example research/<name>/ (set AE_REPO for another repository)."
        ws_within "$AE_HOME" "$REPO/.git" && ws_die "workspace $AE_HOME is inside $REPO/.git"
        [ -e "$AE_HOME" ] && [ ! -d "$AE_HOME" ] && ws_die "workspace $AE_HOME exists and is not a directory"
        # Prefer git's own spelling of a known workspace (letter case on macOS).
        if [ -d "$AE_HOME" ]; then
            while IFS= read -r r; do
                [ -n "$r" ] && [ "$REPO/$r" -ef "$AE_HOME" ] && { AE_HOME="$REPO/$r"; break; }
            done < <(ws_roots)
        fi
    fi
    export AE_HOME
    AE_CONFIG="$AE_HOME/$WS_CONFIG"; LEDGER="$AE_HOME/$WS_LEDGER"; FINDINGS="$AE_HOME/$WS_FINDINGS"
    LOGS_DIR="$AE_HOME/$WS_LOGS"; EXP_DIR="$AE_HOME/$WS_EXP"; INV_DIR="$AE_HOME/$WS_INV"
    RESULTS_DIR="$AE_HOME/$WS_RESULTS"; WATERMARK="$AE_HOME/$WS_WATERMARK"
}

# ws_roots: every initialised workspace in the host repository (tracked or untracked, not
# git-ignored), one REPO-relative root per line. NUL-delimited and unquoted, so non-ASCII
# names and spaces survive.
ws_roots() {
    local f
    git -C "$REPO" -c core.quotePath=false ls-files -z -co --exclude-standard -- ":(glob)**/$WS_MARKER" 2>/dev/null \
        | while IFS= read -r -d '' f; do
              case "$f" in */"$WS_MARKER") printf '%s\n' "${f%/"$WS_MARKER"}";; esac
          done | sort -u
}

# ws_ignored: the host repository's ignore rules that would keep files of the selected workspace
# out of git (one `git check-ignore -v` line each). Samples one path per layout entry; the
# watcher watermark is ignored on purpose (the workspace .gitignore) and is not sampled.
ws_ignored() {
    local r; r=$(ws_rel "$AE_HOME")
    printf '%s\n' "$r/$WS_MARKER" "$r/$WS_CONFIG" "$r/$WS_PROJECT_MD" "$r/$WS_CLUSTER/CARD.md" \
        "$r/$WS_STATE_MD" "$r/$WS_CHECKLIST" "$r/$WS_FINDINGS" "$r/$WS_IMPL_LOG" "$r/$WS_LEDGER" \
        "$r/$WS_LOGS/2026-01.md" "$r/$WS_EXP/e.sh" "$r/$WS_INV/i/brief.md" "$r/$WS_RESULTS/e/result.json" \
        "$r/$WS_RESULTS/e/tail.log" "$r/$WS_RESULTS/e/job.sh" "$r/$WS_RESULTS/e/.harvested" \
        "$r/$WS_RESULTS/e/.prev-1-20260101T000000Z/result.json" "$r/$WS_RESULTS/e/out.csv" \
        "$r/$WS_RESULTS/e/model.pt" "$r/$WS_RESULTS/e/data.npz" "$r/$WS_RESULTS/e/plot.png" \
        "$r/$WS_ARTIFACTS/figures/f.png" "$r/$WS_HANDOVER/h.md" "$r/$WS_REPORT" \
        | git -C "$REPO" check-ignore --stdin 2>/dev/null \
        | git -C "$REPO" check-ignore -v --stdin 2>/dev/null   # without -v: only ignored paths
    return 0     # (with -v, git also lists paths that a !negation rule re-includes)
}

# ws_nest_of <dir>: the workspace that <dir> (no marker of its own) would nest inside or around.
ws_nest_of() {
    local up="$1" m
    while up=$(dirname "$up"); [ "${#up}" -gt "${#REPO}" ]; do
        [ -f "$up/$WS_MARKER" ] && { ws_rel "$up"; return 0; }
    done
    if [ -d "$1" ]; then
        m=$(find "$1" -mindepth 2 -name "$WS_MARKER" 2>/dev/null | head -1)
        [ -n "$m" ] && { ws_rel "$(dirname "$m")"; return 0; }
    fi
    return 1
}

# ws_adopt_state <dir without a marker>: what `ae init` may adopt (the same rule as
# reset_project.py ADOPTABLE_FILES / SPEC_ADOPTABLE). Prints one word:
#   empty      only folders, .gitkeep and .DS_Store (as the owner may create them): init adopts it
#   spec       the same, plus the owner's own project/PROJECT.md (a regular file): init adopts it
#              only with --spec <workspace>/project/PROJECT.md
#   other:<p>  anything else (<p> is the first such path): init never adopts it
#   absent     the directory does not exist
ws_adopt_state() {
    [ -d "$1" ] || { echo absent; return 0; }
    local f spec=0
    while IFS= read -r f; do
        [ -n "$f" ] || continue
        if [ "$f" = "$1/$WS_PROJECT_MD" ] && [ -f "$f" ] && [ ! -L "$f" ]; then spec=1; continue; fi
        echo "other:${f#"$1"/}"; return 0
    done < <(find "$1" -mindepth 1 \( -type l -o \( -type f ! -name .gitkeep ! -name .DS_Store \) \) 2>/dev/null)
    if [ "$spec" = 1 ]; then echo spec; else echo empty; fi
}

# ws_require_git: stop unless the host repository is a git work tree.
ws_require_git() {
    git -C "$REPO" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
        || ws_die "the host repository $REPO is not a git work tree (set AE_REPO, or check where the harness is)"
}

# ws_require: stop unless a workspace is selected and initialised.
ws_require() {
    if [ -z "$AE_HOME" ]; then
        local found legacy=""; found="$(ws_roots | sed 's/^/      /')"
        ws_is_legacy "$AE_DIR" && legacy="
    The harness directory holds a legacy workspace. Migrate it: $(ws_migrate_hint "$AE_DIR")"
        ws_die "no research workspace selected. Name it on every call:
    ${AE_PROG:-ae} -w <workspace> ...   (relative to the host repository $REPO, e.g. -w research/<name>/)
    or set AE_HOME. Workspaces in this repository:
${found:-      (none)}$legacy"
    fi
    [ -f "$AE_HOME/$WS_MARKER" ] && return 0
    ws_is_legacy "$AE_HOME" && ws_die "$AE_HOME uses the legacy layout (config.sh, state/ at its top). Migrate it:
    $(ws_migrate_hint "$AE_HOME")"
    local nest; nest=$(ws_nest_of "$AE_HOME") && ws_die "$AE_HOME is not a workspace: it would nest inside or around the workspace $nest.
    Check the path (ae paths lists the workspaces in this repository)."
    case "$(ws_adopt_state "$AE_HOME")" in
        other:*) ws_die "$AE_HOME is not a workspace: it holds other files, and init never adopts such a directory.
    Check the path (ae paths lists the workspaces in this repository).";;
        spec) ws_die "$AE_HOME is not an initialised workspace: it holds only the owner's $WS_PROJECT_MD.
    To create it around that file: ${AE_PROG:-ae} -w $(ws_rel "$AE_HOME") init --no-claude-md --spec $(ws_rel "$AE_HOME")/$WS_PROJECT_MD";;
    esac
    ws_die "$AE_HOME is not an initialised workspace (no $WS_MARKER).
    To create it: ${AE_PROG:-ae} -w $(ws_rel "$AE_HOME") init --no-claude-md"
}

# ws_unique_defaults: fill each unset WS_UNIQUE_KEYS value from WS_UNIQUE_DEFAULTS (the one
# place these defaults are defined; load_config, ws_check_unique and the Python scripts use it).
ws_unique_defaults() {
    local kv k
    for kv in $WS_UNIQUE_DEFAULTS; do
        k="${kv%%=*}"; [ -n "${!k:-}" ] || printf -v "$k" '%s' "${kv#*=}"
    done
}

# ws_check_unique: stop when another workspace of the repository uses one of this workspace's
# WS_UNIQUE_KEYS values, defaults included (a copied workspace, two migrated legacy workspaces,
# a hand edit): they would share remote results, worktrees, tinker branches or standbys. Call
# after the config is sourced and its defaults are filled.
ws_check_unique() {
    local c; c=$(ws_unique_conflicts | head -1)
    [ -z "$c" ] || ws_die "${c%%	*} is also used by the workspace ${c#*	}. Each workspace needs its own value
    (was it copied?). Give one of them a new value before its first submission."
    return 0
}
# ws_unique_conflicts: one "KEY=value<TAB><other workspace>" line for each WS_UNIQUE_KEYS value of the
# selected workspace (its config sourced, defaults filled) that another workspace also uses. Under
# WS_READONLY=1, a workspace whose config cannot be read without running it gives the line
# "?<TAB><other workspace><TAB><reason>": its values could not be compared.
ws_unique_conflicts() {
    local r k v line
    while IFS= read -r r; do
        [ -n "$r" ] && ! [ "$REPO/$r" -ef "$AE_HOME" ] || continue
        [ -f "$REPO/$r/$WS_CONFIG" ] || continue
        while IFS= read -r line; do
            case "$line" in "?	"*) printf '?\t%s\t%s\n' "$r" "${line#?	}"; continue;; esac
            k="${line%%=*}"; v="${line#*=}"
            if [ -n "$v" ] && [ "${!k:-}" = "$v" ]; then printf '%s=%s\t%s\n' "$k" "$v" "$r"; fi
        done < <(ws_effective_unique "$REPO/$r/$WS_CONFIG")
    done < <(ws_roots)
    return 0
}
# ws_effective_unique <config.sh>: KEY=value lines of WS_UNIQUE_KEYS for that config, defaults
# included. Runs in a subshell, so the caller's own values stay untouched. It reads the config
# without running it (ws_config_set). When the config cannot be read that way, it runs it, except
# under WS_READONLY=1 (ae bootstrap, ae paths): then it prints "?<TAB><reason>" and fails.
ws_effective_unique() (
    for k in $WS_UNIQUE_KEYS; do unset "$k"; done
    if ! r=$(ws_config_set "$1"); then
        [ "${WS_READONLY:-0}" != 1 ] || { printf '?\t%s\n' "$r"; exit 1; }
        . "$1" >/dev/null 2>&1
    else ws_config_set "$1" >/dev/null; fi
    ws_unique_defaults
    for k in $WS_UNIQUE_KEYS; do printf '%s=%s\n' "$k" "${!k:-}"; done
)
# ws_config_parse <config.sh>: read a config WITHOUT running it. It accepts the syntax the harness
# writes and documents: comments, and lines of KEY=value assignments ("export" allowed, several
# per line with ";", a trailing # comment), where a value is a bare word, '...' or "..." without
# $, ` or \ (those need the shell to evaluate). Prints "V<TAB>KEY<TAB>value" per assignment, in
# order (the last one wins). On anything else it prints "E<TAB><line><TAB><reason>" and fails:
# the file then cannot be checked without running it.
ws_config_parse() {
    LC_ALL=C awk '
    function fail(why) { printf "E\t%d\t%s\n", NR, why; exit 1 }
    {
        s = $0
        if (index(s, "\r")) fail("a carriage return (Windows line ending): bash would keep it in the value")
        while (1) {
            sub(/^[ \t]+/, "", s)
            if (s == "" || substr(s, 1, 1) == "#") break
            sub(/^export[ \t]+/, "", s)
            if (!match(s, /^[A-Za-z_][A-Za-z0-9_]*=/)) fail("not a plain KEY=value assignment")
            k = substr(s, 1, RLENGTH - 1); s = substr(s, RLENGTH + 1); v = ""
            while (s != "" && substr(s, 1, 1) !~ /[ \t;]/) {
                c = substr(s, 1, 1)
                if (c == "\047" || c == "\"") {
                    i = index(substr(s, 2), c); if (!i) fail("a quote that does not close on its line")
                    w = substr(s, 2, i - 1)
                    if (c == "\"" && w ~ /[$`\\]/) fail("$, ` or \\ inside double quotes (only the shell can evaluate it)")
                    v = v w; s = substr(s, i + 2)
                } else if (match(s, /^[A-Za-z0-9_.\/:@%+,=#-]+/)) { v = v substr(s, 1, RLENGTH); s = substr(s, RLENGTH + 1) }
                else fail("the shell character " c " outside quotes")
            }
            printf "V\t%s\t%s\n", k, v
            sub(/^[ \t]+/, "", s)
            if (s == "" || substr(s, 1, 1) == "#") break
            if (substr(s, 1, 1) != ";") fail("text after the value (a command?)")
            s = substr(s, 2)
        }
    }' "$1" 2>/dev/null
}
# ws_config_set <config.sh>: set the WS_UNIQUE_KEYS values that the config assigns, read by
# ws_config_parse (never run). On a config it cannot read, prints "line N: reason" and fails.
ws_config_set() {
    local out t k v; out=$(ws_config_parse "$1") || { out=$(sed -n 's/^E	//p' < <(printf '%s\n' "$out")); printf 'line %s: %s\n' "${out%%	*}" "${out#*	}"; return 1; }
    while IFS=$'\t' read -r t k v; do
        case " $WS_UNIQUE_KEYS " in *" $k "*) printf -v "$k" '%s' "$v";; esac
    done < <(printf '%s\n' "$out")
    return 0
}
# ws_config_syntax <config.sh>: fail with bash's message when the file does not parse as bash
# (bash -n parses without running anything). Every command that sources a config checks this
# first, so a truncated or malformed file is refused instead of half-loaded.
ws_config_syntax() { local e; e=$(bash -n "$1" 2>&1) || { printf '%s\n' "${e:-syntax error}" | head -1; return 1; }; }

# Experimental local state is keyed by the actual host worktree. An inherited Git directory
# or object-store override could otherwise give the same workspace a second lease and journal.
ws_clear_git_overrides() {
    unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_IMPLICIT_WORK_TREE GIT_INDEX_FILE
    unset GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_QUARANTINE_PATH
    unset GIT_NAMESPACE GIT_PREFIX GIT_SUPER_PREFIX GIT_INTERNAL_SUPER_PREFIX
    unset GIT_CONFIG GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS GIT_SHALLOW_FILE
    unset GIT_GRAFT_FILE GIT_REPLACE_REF_BASE GIT_NO_REPLACE_OBJECTS
}

# ws_top_roots: every workspace root of the git work tree, relative to its TOP level (git's
# own paths, as `git diff --name-only` prints them), one per line.
ws_top_roots() {
    local f
    git -C "$REPO" -c core.quotePath=false ls-files -z --full-name -co --exclude-standard \
        -- ":(top,glob)**/$WS_MARKER" 2>/dev/null \
        | while IFS= read -r -d '' f; do
              case "$f" in */"$WS_MARKER") printf '%s\n' "${f%/"$WS_MARKER"}";; esac
          done | sort -u
}

# ws_excludes: fill WS_EXCL with git pathspecs that exclude every workspace of the git work tree
# (also those outside REPO when REPO is a subdirectory), and the selected one.
ws_excludes() {
    WS_EXCL=()
    local r
    while IFS= read -r r; do [ -n "$r" ] && WS_EXCL+=(":(top,exclude,literal)$r"); done < <(ws_top_roots)
    # The harness is its own repository. If the host's .git/info/exclude misses it, it must still
    # never count as dirty code or be committed into the host (as a gitlink, or a symlink to a
    # harness elsewhere). git add fails on an exclude pathspec that names an ignored path, so a
    # path is added only when git does not ignore it already.
    local p
    for p in "$AE_HOME" "$AE_DIR" "$REPO/$AE_DIR_NAME"; do
        case "$p" in "$REPO"/?*) ;; *) continue;; esac
        [ -e "$p" ] || [ -L "$p" ] || continue
        [ "$p" = "$REPO/$AE_DIR_NAME" ] && ! [ "$p" -ef "$AE_DIR" ] && continue
        local q="${p#"$REPO"/}"; [ -d "$p" ] && [ ! -L "$p" ] && q="$q/"   # a directory pattern needs the slash
        git -C "$REPO" check-ignore -q "$q" 2>/dev/null || WS_EXCL+=(":(exclude,literal)${p#"$REPO"/}")
    done
}

# ws_repo_status [git status flags]: porcelain status of the host repository, with every research
# workspace left out. Research state is tracked, but it changes all the time and is pinned
# separately (the recipe hash, the code id), so it must never make the code tree look dirty.
ws_repo_status() {
    ws_excludes
    git -C "$REPO" status --porcelain "$@" -- ':/' ${WS_EXCL[@]+"${WS_EXCL[@]}"}
}
