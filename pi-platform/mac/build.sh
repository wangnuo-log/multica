#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=${1:?absolute build directory with images.tar.gz}
version=${2:-2.5.4}
work=$(mktemp -d "$out/build.XXXXXX")
echo "$work"
app="$work/disk/Multica PI.app"
res="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$res" "$work/App.iconset"
extras=(NativeChecks.swift)
bundle=org.multicapi.local.desktop
if [[ ${PI_PREVIEW:-0} == 1 ]]; then
  extras+=(-D PREVIEW)
  bundle=org.multicapi.local.preview254
fi
if [[ ${PI_CLIENT_TRIAL:-0} == 1 ]]; then
  [[ ${PI_PREVIEW:-0} != 1 ]]
  [[ ${PI_WEB_DESK:-0} != 1 ]]
  extras+=(-D CLIENT_TRIAL)
  bundle=org.multicapi.local.connectedtrial254
fi
if [[ ${PI_WEB_DESK:-0} == 1 ]]; then
  extras=(-D WEB_DESK Checks.swift Assets.swift WebDesk.swift)
  [[ ${PI_PREVIEW:-0} != 1 ]] || extras+=(-D PREVIEW)
  PI_UI_OUT="$res/ui" node ../../node_modules/vite/bin/vite.js build --config renderer/vite.config.mjs
fi
swiftc -target x86_64-apple-macos13 main.swift Library.swift Team.swift StudentTasks.swift Model.swift Personal.swift Workspace.swift PersonalView.swift Editor.swift Collaboration.swift StudentView.swift LocalChat.swift History.swift Schedule.swift ImportView.swift ChatView.swift Experience.swift Research.swift "${extras[@]}" -o "$app/Contents/MacOS/MulticaPI"
swift icon.swift "$work/App.iconset"
iconutil -c icns "$work/App.iconset" -o "$res/App.icns"
if [[ ${PI_PREVIEW:-0} != 1 && ${PI_CLIENT_TRIAL:-0} != 1 ]]; then
cp start.sh compose.json setup.py ../scripts/chat_archive.py "$out/images.txt" "$res/"
cp -c "$out/images.tar.gz" "$res/"
fi
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Multica PI</string>
<key>CFBundleIdentifier</key><string>$bundle</string>
<key>CFBundleExecutable</key><string>MulticaPI</string>
<key>CFBundleIconFile</key><string>App</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>$version</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>NSHighResolutionCapable</key><true/>
<key>LSMinimumSystemVersion</key><string>13.0</string>
</dict></plist>
PLIST
codesign --sign - "$app"
codesign --verify --strict "$app"
[[ ${PI_PREVIEW:-0} != 1 && ${PI_CLIENT_TRIAL:-0} != 1 ]] || exit 0
ln -s /Applications "$work/disk/Applications"
hdiutil create -volname "Multica PI" -srcfolder "$work/disk" -fs HFS+ -format UDRO "$work/Multica PI.dmg"
