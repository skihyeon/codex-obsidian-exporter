use scripting additions

on run argv
	set bundlePath to POSIX path of (path to me)
	set runnerPath to quoted form of (bundlePath & "Contents/Resources/runner_loop.sh")
	if argv contains "--run-once" then
		do shell script runnerPath & " --run-once"
	else
		do shell script "/usr/bin/nohup " & runnerPath & " --worker >/dev/null 2>&1 &"
	end if
end run

