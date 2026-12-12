# Speaks a sentence into "VoiceMeeter Input" (the call-audio cable), as if a caller said it.
param([string]$Text = "Hi Claude, this is an audio test. Please say hello back in one short sentence.")
$v = New-Object -ComObject SAPI.SpVoice
$out = @($v.GetAudioOutputs()) | Where-Object { $_.GetDescription() -like "VoiceMeeter Input*" } | Select-Object -First 1
if (-not $out) { throw "VoiceMeeter Input not found among speech outputs" }
$v.AudioOutput = $out
[void]$v.Speak($Text)
