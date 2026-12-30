# TalkToAi Code 9.9.11

**Microsoft Store package 1.18.11.0**

## Calls

Calls can prepare an installed Kokoro voice in the background. Check the separate voice and model status before joining. To disable automatic voice preparation, open **Call tools** and turn off **Prepare local voice when Calls opens**. Preparing the voice leaves the microphone off.

Choose **Video options → Preview my camera** to see yourself next to the avatar. Camera preview starts only when you ask for it. Frames stay in the preview and never enter the chat history or the model. Use **Stop my camera** or leave Calls to end the preview. You can call without a webcam.

Call portraits release their speech textures as soon as the last owner closes. In a local Windows check, all 32 discarded portraits previously held their textures until garbage collection. With this change, all 32 released them immediately. The comparison frame was byte-identical.

When speech recognition is making progress, the call can allow a little extra time for it to finish. A high-confidence final transcript that arrives while backup transcription is still running can be used immediately. The call accepts the turn once.

You can ask for a one-word answer before or after the question. Calls keep the previous conversation and ignore late fragments after an answer is complete. Simple conversions between seconds, minutes, hours and 24-hour days use a local calculation. You can interrupt the voice or leave a call while its speech worker starts or shuts down.

If Agent Zero has given the same answer to several different questions, Calls can label the newest one-word question for the model. Earlier questions stay in the conversation. This helps Agent Zero switch topics without restarting the call.

## Creating media

You can ask for a video prompt without starting a render. Requests in minutes and seconds use the same clip limits of 0.5 to 10 seconds.

## Computer use

PC Pilot checks for a new dialog after a click. Inspect the new window before continuing. The dialog itself cannot confirm that the action succeeded. When waiting for a result after a click, PC Pilot checks that one matching control stays visible across two complete scans. It can tell the model that input was delivered even if the result remains uncertain.

## ZMath Code

This build includes ZMath Code 0.1.16 with the checked desktop decision modules.
