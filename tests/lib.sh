# Shared helpers for the bash test suites (sourced; not a test itself).
# A test sets H (the harness under test) and T (a physical temp dir) before sourcing this.
fail=0
ok()     { echo "  ok    $*"; }
bad()    { echo "  FAIL  $*"; fail=1; }
expect() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
finish() { [ $fail -eq 0 ] && echo "PASS" || { echo "FAIL"; exit 1; }; }
G="git -c user.email=t@t -c user.name=t"
export AE_DEFAULTS_FILE=""   # never read the personal defaults of the person who runs the tests

# mk_project <dir>: a host repository on branch `work` with a bare origin ($T/origin.git), its
# cluster-side clone ($MOCK_REMOTE_HOME/projrepo), and a copy of the harness's own files in
# <dir>/slurm-agentic-engineering (kept out of the host's history, as the first run does).
# The copy holds no legacy workspace: git-ignored workspace paths are not copied.
mk_project() {
    local p="$1"
    git init -q --bare "$T/origin.git"
    mkdir -p "$p"; git -C "$p" init -q -b work
    echo "print('hello')" > "$p/main.py"; git -C "$p" add -A; $G -C "$p" commit -q -m init
    git -C "$p" remote add origin "$T/origin.git"; git -C "$p" push -q origin work
    git clone -q -b work "$T/origin.git" "$MOCK_REMOTE_HOME/projrepo"
    mkdir -p "$p/slurm-agentic-engineering"
    (cd "$H" && git ls-files -co --exclude-standard -z | xargs -0 tar cf -) | tar xf - -C "$p/slurm-agentic-engineering"
    echo "slurm-agentic-engineering/" >> "$p/.git/info/exclude"
}

# set_config <workspace dir>: the per-project values and the mock host.
set_config() {
    cat >> "$1/project/config.sh" <<'EOF'
AE_HOST="mockcluster"; AE_REMOTE_REPO='$HOME/projrepo'; AE_BRANCH="work"
AE_AGENT_CMD="claude --permission-mode acceptEdits"
EOF
}

# tree_sum <dir>: every directory, and every file with its content hash, to prove a tree did not
# change (an empty directory created in it counts too).
tree_sum() { (cd "$1" && find . -type d ! -path './.git' ! -path './.git/*' | sort \
              && find . -type f ! -path './.git/*' -print0 | sort -z | xargs -0 shasum -a 256); }

ledger_jobid() {   # ledger_jobid <ledger> <expid>: the latest job id of <expid>
    grep "\"expid\":\"$2\"" "$1" | tail -1 | sed 's/.*"jobid":"\([^"]*\)".*/\1/'
}

# cfg <workspace dir> <KEY>: the value a workspace config assigns to KEY (last one, quotes stripped).
cfg() { sed -n "s/^$2=[\"']\{0,1\}\([^\"' ]*\)[\"']\{0,1\}.*/\1/p" "$1/project/config.sh" | tail -1; }
# mock_rroot <workspace dir>: that workspace's AE_REMOTE_ROOT inside the mock cluster home.
mock_rroot() { local r; r=$(cfg "$1" AE_REMOTE_ROOT); echo "$MOCK_REMOTE_HOME/${r#\$HOME/}"; }
