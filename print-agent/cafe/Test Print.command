#!/bin/bash
# Cafe: one-shot USB test page (shows Terminal so you can read the result).
cd "$(dirname "$0")"
echo "MeelMate Print — Test Print"
echo "Plug USB printer, power ON, paper correct side."
echo ""
./meelmate-print --transport usb --test-page
echo ""
echo "Look at the paper for USB TEST OK / MEELMATE."
echo "If blank: flip the paper roll, then try again."
echo ""
read -r -p "Press Enter to close…"
