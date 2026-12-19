#!/bin/bash
# Points every SlateOS repository at your real domain, once you own one.
#
#   slate-tools/set-domain.sh example.org
#
# Until then the code uses slateos.invalid, a name that can never resolve, so
# no SlateOS install can reach (or download updates from) a server that is not
# yours. Run this from anywhere; it rewrites the repositories next to it and
# shows what changed. Set up the servers first: dl.<domain> (the apt archive),
# account.<domain>, community.<domain>, www.<domain> and mail for bonjour@<domain>.
set -euo pipefail
new=${1:?usage: set-domain.sh your-domain.tld}
[[ $new =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] || { echo "not a domain: $new" >&2; exit 1; }
root=$(cd "$(dirname "$0")/.." && pwd)
old=slateos.invalid
esc_new=${new//./\\\\.}          # the domain inside a regular expression
n=0
while IFS= read -r -d '' f; do
    sed -i -e "s/slateos\\\\\\\\\\.invalid/${new//./\\\\\\\\\\.}/g" \
           -e "s/slateos\\\\\\.invalid/${esc_new}/g" \
           -e "s/slateos\\.invalid/$new/g" "$f"
    n=$((n + 1))
done < <(grep -rlIZ --exclude-dir=.git --exclude-dir=slate-tools --exclude-dir=private-keys \
             -e 'slateos\.invalid' -e 'slateos\\\.invalid' "$root")
echo "rewrote $n files: $old -> $new"
echo "Also change DOMAIN in slate-tools/rebrand.py, then review with: git -C <repo> diff"
