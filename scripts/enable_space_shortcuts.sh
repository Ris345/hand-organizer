#!/usr/bin/env bash
# Enable the macOS "Move left/right a space" shortcuts so Ctrl+← / Ctrl+→
# actually switch Spaces.
#
# Sequoia hides those rows from System Settings in some configurations,
# but the binding still exists in com.apple.symbolichotkeys. We write
# directly to the plist and force cfprefsd + WindowServer to reload so
# the shortcut becomes active without a logout.
#
# Run once: ./scripts/enable_space_shortcuts.sh
# Verify   : `defaults read com.apple.symbolichotkeys AppleSymbolicHotKeys | grep -A4 "79 ="`
#
# Symbolic hotkey IDs (from WebKit's WKKeyboardShortcut headers):
#   79 → Move left a space    80 → Move left a space (alt binding)
#   81 → Move right a space   82 → Move right a space (alt binding)
#
# Parameters list is (ASCII, keycode, modifiers_bitmask):
#   ASCII     : 65535 = 0xFFFF, "no ASCII" for arrows
#   keycode   : 123 (left arrow), 124 (right arrow)
#   modifiers : 262144 = kCGEventFlagMaskControl
set -euo pipefail

CONTROL_MOD=262144
LEFT_KC=123
RIGHT_KC=124
NO_ASCII=65535

echo "→ writing symbolichotkeys plist…"

for id in 79 80; do
    /usr/bin/defaults write com.apple.symbolichotkeys AppleSymbolicHotKeys -dict-add "$id" "{
        enabled = 1;
        value = {
            parameters = ($NO_ASCII, $LEFT_KC, $CONTROL_MOD);
            type = standard;
        };
    }"
done
for id in 81 82; do
    /usr/bin/defaults write com.apple.symbolichotkeys AppleSymbolicHotKeys -dict-add "$id" "{
        enabled = 1;
        value = {
            parameters = ($NO_ASCII, $RIGHT_KC, $CONTROL_MOD);
            type = standard;
        };
    }"
done

echo "→ reloading preference cache + WindowServer bindings…"
if [[ -x /System/Library/PrivateFrameworks/SystemAdministration.framework/Resources/activateSettings ]]; then
    /System/Library/PrivateFrameworks/SystemAdministration.framework/Resources/activateSettings -u || true
fi
/usr/bin/killall cfprefsd || true

cat <<EOF

✓ Shortcuts written. Try Ctrl+← / Ctrl+→ in Terminal right now.
  If nothing happens, log out and back in once — macOS caches
  symbolichotkeys at login on some builds.

  To verify the plist took:
    defaults read com.apple.symbolichotkeys AppleSymbolicHotKeys | grep -A4 '79 ='

EOF
