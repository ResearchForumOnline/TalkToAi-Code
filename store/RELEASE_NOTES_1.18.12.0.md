# TalkToAi Code 9.9.12

**Microsoft Store package 1.18.12.0**

## More reliable startup on Windows

An intermittent call startup crash was traced to a Windows hardware query. The app now reads processor architecture without that query when preparing a call, choosing a local engine or setting up media. A PC report also reads the Windows build directly.

## Shorter waits during calls

When Agent Zero or AI Person needs a second listen, a short English question can take less time to transcribe. For turns lasting 1 to 3.5 seconds including pauses, the standard whisper-cli with ggml-base.en-q5_1.bin can use a 384-step audio window. A ZMath Code rule checks the entire recording and the last 160 milliseconds. It keeps the full window for very faint input or a noisy ending. A longer turn, another model, a Python voice worker or ordinary dictation keeps its existing path. The recording is never cut to fit.

If the local CLI rejects that option or returns no usable transcript, Calls retries with its usual window and a separate output file. Stop and timeouts cancel the attempt. To keep the full window throughout a session, set the environment variable `TALKTOAI_WHISPER_FULL_CONTEXT=1` before starting the app.

## More control over recognition

When a busy streaming recognizer loses audio, the call falls back to the complete recording. This prevents a partial question from being submitted as a full turn.

In **Call tools**, enable **Recheck clear speech with local Whisper (slower)** before a call. Try this when the streaming recognizer sounds confident but keeps mishearing a phrase. The setting is saved separately for each character. It starts off. You need an installed local Whisper engine for the extra pass. If recognition fails, an available streaming transcript can still be used. A late result cannot add a second reply to a finished turn.

## Why the pause matters

A test with added background noise made an early version repeat words in a greeting. The new rule requires a quiet ending before trying the shorter window. This is a noise estimate and recognition mistakes are still possible. Microphone quality, accents, background noise and system load can change the results. Generating and speaking the answer takes additional time.
