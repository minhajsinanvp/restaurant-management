on appRoot()
	return POSIX path of (path to me)
end appRoot

on agentDir()
	return appRoot() & "Contents/Resources/agent/"
end agentDir

on agentBin()
	return agentDir() & "meelmate-print"
end agentBin

on stopAgent()
	set bin to agentBin()
	do shell script "LABEL=com.meelmate.print; PLIST=\"$HOME/Library/LaunchAgents/$LABEL.plist\"; launchctl bootout \"gui/$(id -u)/$LABEL\" 2>/dev/null || true; launchctl unload \"$PLIST\" 2>/dev/null || true; pkill -f " & quoted form of bin & " 2>/dev/null || true; pkill -f /meelmate-print 2>/dev/null || true; sleep 1; exit 0"
end stopAgent

on installAgent()
	set bin to agentBin()
	set work to agentDir()
	do shell script "LABEL=com.meelmate.print; PLIST=\"$HOME/Library/LaunchAgents/$LABEL.plist\"; LOG=\"$HOME/Library/Logs/MeelMate\"; BIN=" & quoted form of bin & "; WORK=" & quoted form of work & "; mkdir -p \"$HOME/Library/LaunchAgents\" \"$LOG\"; launchctl bootout \"gui/$(id -u)/$LABEL\" 2>/dev/null || true; launchctl unload \"$PLIST\" 2>/dev/null || true; cat > \"$PLIST\" <<EOF
<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\"><dict>
<key>Label</key><string>com.meelmate.print</string>
<key>ProgramArguments</key><array>
<string>$BIN</string><string>--transport</string><string>usb</string>
</array>
<key>WorkingDirectory</key><string>$WORK</string>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><true/>
<key>EnvironmentVariables</key><dict>
<key>PYTHONUNBUFFERED</key><string>1</string>
</dict>
<key>StandardOutPath</key><string>$LOG/print-agent.log</string>
<key>StandardErrorPath</key><string>$LOG/print-agent.err.log</string>
</dict></plist>
EOF
launchctl bootstrap \"gui/$(id -u)\" \"$PLIST\" 2>/dev/null || launchctl load \"$PLIST\""
end installAgent

on run
	try
		do shell script "test -x " & quoted form of agentBin()
	on error
		display dialog "This copy of MeelMate Print is incomplete. Ask MeelMate to send the full app again." buttons {"OK"} default button "OK" with title "MeelMate Print"
		return
	end try
	try
		do shell script "test -f " & quoted form of (agentDir() & "config.yaml")
	on error
		display dialog "This shop is not configured yet. Ask MeelMate to send the app with your shop already set up." buttons {"OK"} default button "OK" with title "MeelMate Print"
		return
	end try

	display dialog "MeelMate Print" & return & return & "Plug the USB printer (power ON), then choose:" buttons {"Stop", "Test Print"} default button "Test Print" with title "MeelMate Print"
	set choice to button returned of result

	if choice is "Stop" then
		stopAgent()
		display dialog "MeelMate Print is stopped." buttons {"OK"} default button "OK" with title "MeelMate Print"
		return
	end if

	stopAgent()

	try
		set out to do shell script "cd " & quoted form of agentDir() & " && " & quoted form of agentBin() & " --transport usb --test-page"
		display dialog "Look at the paper. You should see MEELMATE / USB TEST OK." & return & return & "If blank: flip the paper roll." & return & return & out buttons {"OK"} default button "OK" with title "MeelMate Print"
	on error errMsg
		display dialog "Printer not ready." & return & return & errMsg & return & return & "Open this app → Stop, unplug/replug USB, then Test Print again." buttons {"OK"} default button "OK" with title "MeelMate Print"
		return
	end try

	display dialog "Paper looks OK?" & return & return & "Start MeelMate Print in the background so kitchen and bills print automatically (also after restart)." buttons {"Not now", "Start"} default button "Start" with title "MeelMate Print"
	if button returned of result is not "Start" then return

	installAgent()
	display dialog "MeelMate Print is running in the background." & return & return & "Leave this app in Applications. Do not move it after Start." & return & return & "Use MeelMate POS as usual (send kitchen / close bill)." buttons {"OK"} default button "OK" with title "MeelMate Print"
end run
