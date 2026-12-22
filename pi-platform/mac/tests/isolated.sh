#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
root=$(mktemp -d "${TMPDIR:-/tmp}/multica-qa.XXXXXXXX")
echo "隔离测试目录 $root"
bash tests/layout.sh "$root/build" --build-only
cat > "$root/run" <<'RUN'
#!/bin/bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd -P)
case ${1:-interactive} in
  interactive) dir="$root/profile" ;;
  --self-test) dir=$(mktemp -d "$root/check.XXXXXXXX") ;;
  *) exit 2 ;;
esac
mkdir -p "$dir/home" "$dir/tmp" "$dir/import-fixture"
echo "测试资料目录 $dir"
env -i HOME="$dir/home" CFFIXED_USER_HOME="$dir/home" TMPDIR="$dir/tmp/" PATH=/usr/bin:/bin LANG=en_US.UTF-8 PI_LAYOUT_OUTPUT="$dir" PI_LAYOUT_ASSERT=1 "$root/build/Layout.app/Contents/MacOS/MulticaPI" "$@"
if [[ ${1:-} == --self-test ]]; then
  if [[ -f "$dir/failure" ]]; then cat "$dir/failure" >&2; exit 1; fi
  test -s "$dir/layout-result.txt"
  cat "$dir/layout-result.txt"
fi
RUN
chmod 700 "$root/run"
echo "隔离启动入口 $root/run"
