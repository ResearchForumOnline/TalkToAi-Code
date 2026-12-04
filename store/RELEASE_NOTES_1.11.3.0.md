# TalkToAi Code 9.2.3

Windows now uses Media Foundation for Zero video calls in both desktop editions. The avatar copies decoded RGB frames directly into the displayed image. This avoids Qt's GPU texture conversion on the tested Windows playback path and leaves the GPU available for inference and lip sync.

Microsoft Store package 1.11.3.0
