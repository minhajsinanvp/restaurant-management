on appRoot()
	return POSIX path of (path to me)
end appRoot

on agentDir()
	return appRoot() & "Contents/Resources/agent/"
end agentDir

on agentBin()
	return agentDir() & "meelmate-print"
end agentBin

on res(name)
	return appRoot() & "Contents/Resources/" & name
end res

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
		do shell script "/bin/bash " & quoted form of res("stop_agent.sh")
		display dialog "MeelMate Print is stopped." buttons {"OK"} default button "OK" with title "MeelMate Print"
		return
	end if

	-- Free USB before Test Print (background agent otherwise causes Access denied)
	do shell script "/bin/bash " & quoted form of res("stop_agent.sh")

	try
		set out to do shell script "cd " & quoted form of agentDir() & " && " & quoted form of agentBin() & " --transport usb --test-page"
		display dialog "Look at the paper. You should see MEELMATE / USB TEST OK." & return & return & "If blank: flip the paper roll." & return & return & out buttons {"OK"} default button "OK" with title "MeelMate Print"
	on error errMsg
		display dialog "Printer not ready." & return & return & errMsg & return & return & "Open this app → Stop, unplug/replug USB, then Test Print again." buttons {"OK"} default button "OK" with title "MeelMate Print"
		return
	end try

	display dialog "Paper looks OK?" & return & return & "Start MeelMate Print in the background so kitchen and bills print automatically (also after restart)." buttons {"Not now", "Start"} default button "Start" with title "MeelMate Print"
	if button returned of result is not "Start" then return

	do shell script "/bin/bash " & quoted form of res("install_agent.sh")
	display dialog "MeelMate Print is running in the background." & return & return & "Leave this app in Applications. Do not move it after Start." & return & return & "Use MeelMate POS as usual (send kitchen / close bill)." buttons {"OK"} default button "OK" with title "MeelMate Print"
end run
