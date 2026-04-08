#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="Codex Obsidian Exporter.app"
BUILD_DIR="$SCRIPT_DIR/build"
APP_DIR="$BUILD_DIR/$APP_NAME"
RESOURCES_DIR="$APP_DIR/Contents/Resources"

rm -rf "$APP_DIR"
mkdir -p "$BUILD_DIR"

/usr/bin/osacompile \
  -o "$APP_DIR" \
  "$SCRIPT_DIR/launcher/Launcher.applescript"

mkdir -p "$RESOURCES_DIR"
cp "$SCRIPT_DIR/exporter.py" "$RESOURCES_DIR/exporter.py"
cp "$SCRIPT_DIR/launcher/RunnerLoop.sh" "$RESOURCES_DIR/runner_loop.sh"
chmod +x "$RESOURCES_DIR/runner_loop.sh"

/usr/libexec/PlistBuddy -c "Set :LSUIElement true" "$APP_DIR/Contents/Info.plist" 2>/dev/null || \
  /usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$APP_DIR/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.seokihyeon.codex-obsidian-exporter" "$APP_DIR/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleName Codex Obsidian Exporter" "$APP_DIR/Contents/Info.plist" 2>/dev/null || true

echo "Built: $APP_DIR"
