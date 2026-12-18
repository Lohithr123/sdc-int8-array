#!/bin/sh
# Wrapper scripts so that SymbiYosys-style tool names resolve to the pip-installed YoWASP builds.
# usage: tools/make_shims.sh /some/dir ; export SDC_TOOLS=/some/dir
set -e
d="${1:?target dir}"
mkdir -p "$d"
for pair in yosys:yowasp-yosys yosys-smtbmc:yowasp-yosys-smtbmc yosys-witness:yowasp-yosys-witness; do
  n="${pair%%:*}"; r="${pair##*:}"
  printf '#!/bin/sh\nexec %s "$@"\n' "$r" > "$d/$n"; chmod +x "$d/$n"
done
echo "shims in $d  (export SDC_TOOLS=$d)"
