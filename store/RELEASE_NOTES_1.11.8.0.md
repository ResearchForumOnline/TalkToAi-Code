# TalkToAi Code 9.2.8

Zero's default speaking performance follows the local voice audio using mouth shapes tracked across 250 frames of the actor's footage. This runs on the CPU alongside the video player.

AI Person now passes its local agent profile, microphone state, motion settings and available gestures to the chat model. Silent reaction cues animate the avatar during a conversation. On an 8 GB GPU, Auto can use an installed Qwen3.5 9B or Qwen3 8B for calls.

Zero recognizes both [mardy] and [look mardy] as silent facial cues. A short greeting and its next sentence are synthesized together to avoid a mid-reply pause.

Natural voice prefers the British male Kokoro voice Fable. George and Lewis are available through local voice setup. For hands-free interruption, enable the option, say “Stop Zero”, pause, then ask your next question. The call listens for that cue during playback to keep loudspeakers from starting another conversation turn.

Microsoft Store package 1.11.8.0
