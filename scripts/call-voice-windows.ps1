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
        if (-not $voice -and $env:TALKTOAI_DEVICE_VOICE -eq '1') {
            $voice = $speaker.Voice
        }
        if (-not $voice) { throw 'Install a male Windows voice or set up the local Kokoro voices for Zero.' }
        $speaker.SelectVoice($voice.Name)
        # SAPI raises events on its own thread. Do not run PowerShell callbacks
        # there or write any output until the same utterance has completed.
        $timing = $null
        try {
            Add-Type -ReferencedAssemblies 'System.Speech' -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Speech.Synthesis;

public sealed class CallMouthTiming {
    private readonly List<object[]> events = new List<object[]>();

    public CallMouthTiming(SpeechSynthesizer voice) {
        voice.VisemeReached += OnViseme;
    }
    private void OnViseme(object sender, VisemeReachedEventArgs e) {
        lock (events) {
            events.Add(new object[] { "#" + e.Viseme,
                (int)Math.Round(e.AudioPosition.TotalMilliseconds),
                (int)Math.Round((e.AudioPosition + e.Duration).TotalMilliseconds) });
        }
    }
    public void Clear() { lock (events) events.Clear(); }
    public object[][] Snapshot() { lock (events) return events.ToArray(); }
}
'@
            $timing = [CallMouthTiming]::new($speaker)
        } catch { $timing = $null }
    }
    [Console]::WriteLine('{"ready":true}')
    while ($null -ne ($line = [Console]::ReadLine())) {
        $request = ConvertFrom-Json -InputObject $line
        $id = [long]$request.id
        if ($id -lt 0) { throw 'Invalid request' }
        try {
            if ($timing) { $timing.Clear() }
            $speaker.SetOutputToWaveFile([IO.Path]::Combine($env:TALKTOAI_CALL_AUDIO, "$id.wav"))
            $speaker.Speak([string]$request.text)
            $speaker.SetOutputToNull()
            $reply = @{id=$id; ready=$true}
            if ($timing) { $reply.phones = $timing.Snapshot() }
            [Console]::WriteLine((ConvertTo-Json -Depth 5 -Compress -InputObject $reply))
        } catch {
            $speaker.SetOutputToNull()
            [Console]::WriteLine((ConvertTo-Json -Compress -InputObject @{id=$id; error=$_.Exception.Message}))
        }
    }
} finally {
    $speaker.Dispose()
}
