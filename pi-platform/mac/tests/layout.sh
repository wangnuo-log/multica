#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
out=${1:?absolute output directory (must not exist)}
[[ "$out" == /* && ! -e "$out" ]]
mkdir -p "$out/Layout.app/Contents/MacOS" "$out/Layout.app/Contents/Resources"
cat > "$out/Layout.app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>org.multicapi.layout-test</string>
<key>CFBundleExecutable</key><string>MulticaPI</string>
<key>CFBundleShortVersionString</key><string>layout-test</string>
<key>CFBundlePackageType</key><string>APPL</string>
</dict></plist>
PLIST
swiftc -j 4 -D LAYOUT_TEST -target x86_64-apple-macos13 main.swift Library.swift Team.swift StudentTasks.swift Model.swift Personal.swift Workspace.swift PersonalView.swift Editor.swift Collaboration.swift StudentView.swift LocalChat.swift History.swift Schedule.swift ImportView.swift ChatView.swift Experience.swift Research.swift tests/LayoutChecks.swift -o "$out/Layout.app/Contents/MacOS/MulticaPI"
if [[ ${2:-} == --build-only ]]; then
  echo "$out/Layout.app/Contents/MacOS/MulticaPI"
  exit 0
fi
PI_LAYOUT_OUTPUT="$out/profile" PI_LAYOUT_ASSERT=1 "$out/Layout.app/Contents/MacOS/MulticaPI" --self-test
[[ ! -e "$out/profile/failure" ]] || { cat "$out/profile/failure"; exit 1; }
cat "$out/profile/layout-result.txt"
