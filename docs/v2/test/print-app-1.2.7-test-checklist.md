# MeelMate Print 1.2.7 — night test checklist (2026-11-10)

Setup: Windows PC + USB receipt printer (POSiFLOW KP307 if possible, also on WiFi), staging shop,
Superadmin open on another screen. Write the time next to each step: the log upload should show it.
Mark each line: ✅ pass · ❌ fail (write what you saw) · ➖ not on this printer.

## A. Install
1. [ ] Restart the PC, then run `MeelMate-Print-Setup-1.2.7.exe` (SmartScreen: More info → Run anyway). Installs without "file in use".
2. [ ] Tray icon appears; right-click shows **MeelMate Print 1.2.7**, **Start with Windows** ticked.
3. [ ] Connect to the staging shop; Add printer → USB printer found; Superadmin → shop → Printers shows the card **online**, version 1.2.7.

## B. Printer check + setup checklist
4. [ ] Print app → **Check printer** step 1 (sensors): shows words for paper / cover (no paper used).
5. [ ] Step 2: test slip prints with two rulers and cuts. Answer the cut + ruler questions.
6. [ ] Step 3 drawer: "Yes, it opened" or **No drawer** (skip is fine).
7. [ ] Step 4 connections: USB listed; the WiFi IP listed (if the printer is on WiFi). Tick it as the same printer.
8. [ ] Beep test step: did it beep? (Yes / No buzzer).
9. [ ] Superadmin card shows **Printer check** results in plain words and the **setup checklist**; skipped hardware = grey "Not on this printer"; count matches ("Setup N of M").
10. [ ] Print app window shows the same checklist; a To do step has **Do it**.

## C. Normal printing
11. [ ] POS: make a bill, Cash → bill prints in < 3 s. Stamp PRINTED.
12. [ ] Print 5 bills quickly → all 5 print, in order, none twice.
13. [ ] Measure one bill with a ruler: ____ cm. Superadmin paper line moved (roll % used).

## D. Freeze fix (the Mazak problem)
14. [ ] Open the printer cover (or take the paper out) → make a bill → within ~10 s POS shows **NOT PRINTED** with "Printer not responding… check paper and cover". Write time: ____
15. [ ] Make a 2nd bill while still open → fails fast again; tray icon does **not** freeze (right-click menu still opens).
16. [ ] Close cover / put paper back → **Reprint** the bill → prints once. No old half bill prints by itself later (wait 1 min).
17. [ ] Superadmin: red trouble line appears after 3 failed bills ("… bills not printed in 30 min").
18. [ ] Pull the USB cable during idle → card shows printer offline within ~15 s; plug back → online again within ~5 s, **no PC restart**.
19. [ ] Pull the USB cable **while** a bill prints → bill fails, app keeps running, next bill after plug-in prints.

## E. Log button
20. [ ] Superadmin → printer card → **Get log** → "Asked · waiting…" → log appears within ~15 s.
21. [ ] View: newest lines at the end, today's test times visible; **no token / password** text anywhere. Download .txt works.

## F. Paper low
22. [ ] Superadmin: set Roll length to **1 m**, Warn at 5 → Save. Print bills until "Paper low · about N bills left" shows on POS pill, tray icon amber, Superadmin card.
23. [ ] POS → **New roll fitted** → confirm → warning goes (within ~10 s on tray too).
24. [ ] Paper-low switch **off** → no warning anywhere. Set roll length back to empty (default).
25. [ ] If the printer has a near-end sensor: near the end of a real roll the warning says "change the roll soon" (➖ if no sensor).

## G. WiFi backup (same printer, needs printer on WiFi)
26. [ ] Superadmin: turn on WiFi backup, pick the IP → Save.
27. [ ] Pull the USB cable → make a bill → it prints over WiFi; Superadmin job shows "(WiFi backup)".
28. [ ] Plug USB back → next bill goes over USB again.
29. [ ] Turn WiFi backup off → with USB out the bill fails (no WiFi).
29b. [ ] WiFi backup **on**, open the cover (or paper out) → make a bill → it must NOT give a half bill plus a full bill. Expected: fails once, nothing doubled. Close cover → Reprint → one bill.

## H. Backup printer (needs a 2nd printer; else ➖)
30. [ ] Set the 2nd printer as backup → main printer cover open → bill fails on main and prints on the 2nd with "COPY – main printer failed"; POS says "Printed on <name>".
31. [ ] A KOT never goes to the backup printer; one failed bill gives only **one** copy.

## I. Extras
32. [ ] Morning self-check: restart the app → Superadmin shows "Today hh:mm · OK" (with cover open: problem listed, tray notification).
33. [ ] KOT buzzer on (KOT printer) → KOT prints + beeps 3 times; bills don't beep.
34. [ ] Shop logo: upload in Superadmin, switch on → next bill shows the logo at the top, centred, not cut off. Switch off → no logo.
35. [ ] Tray → **Reprint last bill** → prints with REPRINT on top; Activity shows the reprint. Switch off → menu item gone.
36. [ ] Paper used report shows today's slips and metres.

## J. Keep-awake + restart safety
37. [ ] Leave the PC idle 30 min (screen may switch off) → make a bill → prints without waking the PC by hand.
38. [ ] Task Manager → end the "MeelMate Print" child process → within ~2 min it starts again by itself; Superadmin shows "Print app restarted"; a log arrives by itself.

Result: ____ pass · ____ fail · ____ ➖ — send me the failed numbers with what you saw.
