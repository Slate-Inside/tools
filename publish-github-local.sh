#!/bin/bash
# Copies the published apt tree (/srv/publish/apt) to the GitHub mirror
# (Slate-Inside/packages on GitHub Pages), from this laptop.
#
# Raye's iso/tools/publish-github runs the same job on a separate "GitHub
# machine"; we have none, so this renders that very job (same checks, same
# R2-only list for packages over GitHub's 100 MB limit) and runs it here as
# the normal user, with the gh login.
#
# Run as your normal user (not root). Usage: publish-github-local.sh [--dry-run]
set -euo pipefail
tools=$HOME/Desktop/SlateOS/iso/tools
gh=$(command -v gh || echo "$HOME/.local/bin/gh")
[ "$(id -u)" != 0 ] || { echo "run as your normal user, not root" >&2; exit 1; }
[ -x "$gh" ] || { echo "gh (GitHub CLI) not found" >&2; exit 1; }
"$gh" auth status >/dev/null 2>&1 || { echo "gh is not logged in: run  gh auth login" >&2; exit 1; }

job=$(mktemp "${TMPDIR:-/tmp}/slate-pages-job.XXXXXX.sh")
trap 'rm -f "$job"' EXIT
cd "$tools"
python3 - "$job" <<'EOF'
import sys, time, pathlib, importlib.machinery as m, importlib.util as u
sys.path.insert(0, ".")
import slate_publish as rp
loader = m.SourceFileLoader("pg", "publish-github")
spec = u.spec_from_loader("pg", loader); pg = u.module_from_spec(spec); loader.exec_module(pg)
tree = pathlib.Path("/srv/publish/apt"); conf = rp.settings()
pg.check_tree(tree, conf)      # the same last audit as publish-github: refuses ISOs, keys, unsigned trees
open(sys.argv[1], "w").write(pg.apt_job(conf, tree, time.strftime("%Y-%m-%d %H:%M"), rp.r2_only(tree)))
EOF
# the job was written for a machine with SSH keys: push over HTTPS with gh's
# login instead, with a buffer big enough for the whole tree in one request
sed -i -e 's#git@github.com:#https://github.com/#' \
       -e 's#^git push -q#git -c http.postBuffer=1048576000 push -q#' \
       -e "s#command -v gh#command -v $gh#" \
       -e "s#\\bgh api #$gh api #g" "$job"

if [ "${1:-}" = --dry-run ]; then
    echo "would run:"; cat "$job"; exit 0
fi
bash "$job" | grep -v '^left on R2 only' || exit 1
