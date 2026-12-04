# Local low-latency speech. All text enters as UTF-8 JSON over standard input.
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    if ($env:TALKTOAI_CALL_ACTOR -eq '1') {
        $voices = @($speaker.GetInstalledVoices() | Where-Object Enabled | ForEach-Object VoiceInfo)
        $voice = $voices | Where-Object { $_.Gender -eq 'Male' -and $_.Culture.Name -eq 'en-GB' } | Select-Object -First 1
        if (-not $voice) { $voice = $voices | Where-Object Gender -eq 'Male' | Select-Object -First 1 }
        if (-not $voice) { throw 'Install a male Windows voice or set up the local Kokoro voices for Zero.' }
        $speaker.SelectVoice($voice.Name)
    }
    [Console]::WriteLine('{"ready":true}')
    while ($null -ne ($line = [Console]::ReadLine())) {
        $request = ConvertFrom-Json -InputObject $line
        $id = [long]$request.id
        if ($id -lt 0) { throw 'Invalid request' }
        try {
            $speaker.SetOutputToWaveFile([IO.Path]::Combine($env:TALKTOAI_CALL_AUDIO, "$id.wav"))
            $speaker.Speak([string]$request.text)
            $speaker.SetOutputToNull()
            [Console]::WriteLine((ConvertTo-Json -Compress -InputObject @{id=$id; ready=$true}))
        } catch {
            $speaker.SetOutputToNull()
            [Console]::WriteLine((ConvertTo-Json -Compress -InputObject @{id=$id; error=$_.Exception.Message}))
        }
    }
} finally {
    $speaker.Dispose()
}
