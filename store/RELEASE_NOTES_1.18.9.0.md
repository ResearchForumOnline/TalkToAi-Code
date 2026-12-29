# TalkToAi Code 9.9.9

**Microsoft Store package 1.18.9.0**

## Voice and video calls

Agent Zero and AI Person handle repeated introductions and duplicate paragraphs more carefully. If a local model appends a previous introduction to a new answer, the conversation keeps the new material. Requests to repeat, quote or read an answer aloud preserve the requested words.

The call voice can prepare a short opening while the model continues. Interrupting a reply clears pending audio. Call startup still depends on the installed model, voice and system load.

## Speech input

A new ZMath Code routine prepares local recordings for recognition. It combines channel mixing, resampling and signal-level checks, with a second pass when quiet speech needs a boost. Normal 16 kHz mono dictation without gain already bypasses conversion. Existing installations without the new native component use the portable implementation.

## Computer use

Desktop controls respect cancellation and wait deadlines while inspecting a window, scrolling or receiving results. A result that arrives too late is discarded. This update does not grant any new Windows permissions.

## Source kit

The source kit includes the ZMath WAV header for clean native builds.
