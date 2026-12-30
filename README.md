<p align="center"><img src="assets/store/icon-150.png" width="88" height="88" alt="Agent Zero"></p>

# TalkToAi Code

**Private AI for everyday work and projects.** Chat or dictate a message, compare sources, write code, and work on games or creative projects. No TalkToAi account is required. Local Ollama chat works without a subscription or API key; cloud providers are optional and use credentials you choose.

[**Download the latest published release**](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/latest) · [Microsoft Store](https://apps.microsoft.com/detail/9PPGFB30SHD9) · [9.9.12 release notes](store/RELEASE_NOTES_1.18.12.0.md) · [Get help](https://github.com/ResearchForumOnline/TalkToAi-Code/issues)

## New in 9.9.12

* **Less waiting on short questions.** Agent Zero and AI Person can use a smaller Whisper window on short English turns that end quietly. ZMath checks both the length and the sound level at the end of the recording. Longer speech and ordinary dictation keep the full window.
* **A second listen when you need it.** If a clear-sounding phrase keeps coming through incorrectly, enable **Call tools → Recheck clear speech with local Whisper (slower)** before calling. Each character remembers the choice. This uses your installed voice engine and can add a delay. Leave it off for the fastest replies.

## Earlier in 9.9.11

* **Calls can prepare your installed Kokoro voice silently.** Opening Calls starts the local voice worker after a short pause. The microphone stays off. Turn this off in **Call tools → Prepare local voice when Calls opens**. The separate warm-up command prepares the model too. Look for the individual model and voice status before joining.
* **Optional local camera mirror.** In a call, choose **Video options → Preview my camera**. Only you see the preview. Frames stay out of the chat and model. Select **Stop my camera** or leave Calls to turn it off. The setting is never remembered. The avatar works without a webcam.
* **Short answers stay short.** If you ask for one word, the call can withhold an exact repeated word or a trailing “That’s it.” before the caption and speech are released. Requests to repeat or quote words are preserved.
* **Ask either character about time units.** Questions like “How many minutes are in two hours?” use a local calculation for seconds, minutes, hours and fixed 24-hour days. No earlier chat topic or model lookup is needed.
* **Ask for a prompt without rendering.** “Make a video of the ocean. I only want the prompt” stays in text chat. Local video requests in minutes use the same duration check as seconds. Individual clips support 0.5 to 10 seconds.
* **PC Pilot can flag a new Windows dialog after a click.** Inspect the dialog before continuing. Its appearance alone cannot confirm a successful action.
* **Desktop packaging uses ZMath Code 0.1.16.** The build checks the compiler archive, bundled licence files, V14 and vector bridge, and regenerated decision modules.

## Earlier in 9.9.10

* **Start speaking sooner.** The Kokoro worker can prepare the verified voice graph while it loads other speech components. To prepare before joining, use **Call tools → Warm up model and voice before calling**.
* **Use fresh screenshots.** PC Pilot includes capture and saving time in its 30-second point-click limit and checks for a changed window or stop request before accepting the image.
* **Choose ZIP workers.** Type **/zchip auto** in Chat for an offline guide to adaptive ZIP workers in [ZChip Auto](https://github.com/ResearchForumOnline/ZChip), a separate Windows companion. The guide does not open or change any files.

## Earlier in 9.9.9

The source kit now includes the native WAV header so a clean build can compile the same speech input routine as the desktop packages.

* **Hear the new answer once.** AI Person and Agent Zero can catch a repeated introduction at the end of a fresh reply. Requested repetitions, quotes and corrections are preserved.
* **Prepare audio faster.** Local transcription uses ZMath Code for channel mixing, resampling and quiet input. The original portable path remains available if the native library is missing.
* **Keep control of desktop tasks.** Stop requests and time limits are checked around window inspection, scrolling and worker replies. Late results are discarded.

## Earlier in 9.9.7

* **Spend less time waiting for speech.** AI Person and Agent Zero can prepare one likely opening while the local model finishes. TalkToAi plays it only when it matches the accepted answer. Interrupting a reply cancels outdated speech while keeping the Kokoro voice ready.
* **Give a one-word answer once.** The call can catch a model that repeats the same word across blank lines when you asked for just one word. A different answer or a request for repetition stays intact.
* **Simulate small circuits locally.** The built-in `/quantum` command uses a ZMath Code plan to find the active pairs of amplitudes. Try `/quantum ghz 8`. [See how the code is checked](native/zmath/README.md).

### Also included since 9.9.5

* **Hear the first phrase sooner.** Agent Zero and AI Person can split long replies at a natural pause. Interrupting a Kokoro reply cancels stale synthesis while keeping the local voice ready. In the call menu, choose **Warm up model and voice before calling** to prepare both without opening the microphone.
* **Check local ZChip models faster.** TalkToAi can verify two groups of protected weight ranges at the same time. On one PC the median verification time for SpectraMind Q ZChip Fit 3 dropped from 2.00 s to 0.97 s over eight paired runs. [See the benchmark and its limits](native/zmath/FIT3-BENCHMARK.md).
* **Spend less CPU time animating calls.** New ZMath routines process blocks of audio samples and narrow the area the renderer checks for hand and mouth movement. [How the renderer works](native/person-signal/README.md).

## New in 9.9.5

* **Start a ZMath project from the editor.** In Act mode, choose **Check or run .zm → Native starters…**. Pick a device, raster, inference or matrix example and choose **Create folder**. Review its source, then choose **Check** or **Run**. The desktop packages include ZMath Code 0.1.16. Compiling the C example separately requires a C compiler.
* **Check speech animation before drawing.** ZMath validates the face mesh and texture coordinates for each active speech shape. [How the renderer works](native/person-signal/README.md).
* **Respect small model limits.** If a context limit below 8,192 tokens is supplied to the local planner, both the memory estimate and the selected context now use it.
* **Stay on the stable release channel.** Update checks skip draft and prerelease builds. [Release details](store/RELEASE_NOTES_1.18.5.0.md).

## New in 9.9.4

* **Keep a call on topic.** When an introduction comes back, TalkToAi can keep the new part of the answer. Ask about the active model or the difference between V14 and a model weight.
* **Follow the speaker.** Native ZMath routines process microphone levels and drive the lip surface, finger placement and upper body motion. Gesture timing follows elapsed speech even if the display misses a frame. [See the renderer](native/person-signal/README.md).
* **Plan local model memory.** Automatic selection takes account of the available memory and explicit context limits. A smaller call model can still be active while SpectraMind Q ZChip is selected for a large chat.
* **Build with ZMath Code 0.1.13.** Use the local compiler with C17 or C++11 for audio, drawing and model buffers. The bundled examples include a desktop starter. [Release details](store/RELEASE_NOTES_1.18.4.0.md).

## New in 9.9.3

* **Write ZMath Code inside TalkToAi.** Version 0.1.12 shipped in the 9.9.3 desktop packages. Choose **More → New ZMath Code task**, open a trusted project in Act, then **Check or run .zm**. In the starter, select `score` and enter `[3, 2], [1465, 12382]`. The signed result is −23. [Explore the call and desktop rules](native/zmath/README.md#call-and-computer-use-rules).

* **End a call mid-sentence.** Windows releases the call immediately while a separate worker returns the audio buffer. A late playback event cannot start the face on the next call.
* **Ask for a short answer.** The call checks repeated introductions and unwanted closing offers before speaking. Replay follows the spoken answer, so a command shown below it stays on screen.
* **Check an action before retrying.** PC Pilot and the browser tools sample the result again. A changing clock alone cannot turn a previous click into permission to click twice.

[See the call and PC Pilot checks](store/RELEASE_NOTES_1.18.3.0.md).

## New in 9.9.2

* **Ask three questions in a row.** Try “Who are you?”, “What LLM are you?” and “What can you do?” in Chat. The first answer introduces the assistant, the second identifies its model and the third gets straight to the tools you can use.

* **Code in ZMath.** Choose **Code language → ZMath Code (.zm)** for one task. In Act mode, start a project, review the file and check or run it locally. The packaged desktop builds include the compiler. Try the signed V14 starter with two integer vectors. [Walk through the example](store/RELEASE_NOTES_1.18.2.0.md).
* **Ask for an Agent Zero portrait.** A local CPU renderer can make a still image from the 3D scene when the image service is unavailable. The saved result names the renderer.
* **Keep control of the renderer.** Say “Draw yourself offline” for a local portrait. If TalkToAi can’t tell which renderer you want to exclude, it asks before starting a job.
* **Watch the speaker.** AI Person and Agent Zero use speech timing to coordinate gaze, hand gestures, sleeves and emphasis. A V14 record carries the measured speech levels.
* **Use a browser or a desktop control.** PC Pilot checks which controls are visible and whether text or a submission reached its target. Stale controls trigger a fresh check.

## Chat, media and calls

* Ask **Who and what are you?** and **What is ZChip?** to check the selected agent and model. AI Person has its own model menu.
* Use **Create an image**, **Design in Blender** or **Inspect a V14 word** on the welcome screen to start an editable draft. Try **Draw a picture of yourself** for a still portrait, or **Draw a picture of yourself in Blender** for an editable Agent Zero bust. In Act mode, **Use Blender instead** can carry over the subject of the last image request. **Models → Media → Test local engine** checks the local workflow without submitting a generation.
* Type **/v14 inspect 3629** or **/v14 encode -7** in Chat or AI Person. The [ZMath desktop source](native/zmath/desktop.zm) also handles the call overlap check and PC Pilot screenshot coordinates.
* Run **/v14 check** for a local check of all 16,384 inputs and 1,024 signed products. Try **/v14 dot 3 -4 | -5 2** to see the words for each input and weight, the individual products and their sum **−23**.
* In AI Person, **Type and listen** lets you hear answers with the microphone off. Auto prefers an installed Qwen3.5 9B over the two 9B call editions when both are present. You can still choose either character and pin its model in the call menu.
* If a call answer loops, say **You are repeating yourself**. Agent Zero can retry the missed question. The call checks speech for repeated phrases, including phrases split between streamed chunks. Short replies from the two 9B call editions may take a little longer to start.

## AI Person video calls in 9.7.3

Say **“Show me all your fingers”**, **“Show two fingers on your left hand”** or **“Now three on the other hand”**. You can also use the **Hands** menu. The character faces you, so their left hand appears on your right. Use **“Keep them up”** to hold a pose and **“Hands down”** to lower it. Enable **Motion** in the call if you have turned it off.

Hands stay at rest during ordinary conversation. A wave or demonstration starts when requested. Finger counts use the live camera view and stay readable after a delayed frame. With headphones, a recognized direction in a quiet gap can change the pose while the answer continues. Speak between phrases to avoid echo suppression.

## SpectraMind Q ZChip · Fit 3

[Read the free Fit 3 paper and compare both scoring methods](https://talktoai.org/research/spectramind-q-zchip-fit-3/). Attention tuning added ten correct answers on 200 reused prompts. Simulated circuit scales changed two replies and left their grades unchanged.

Choose **Models → Recommended → Install SpectraMind Q ZChip · Fit 3**. This optional [Qwen4 35B A3B download](https://huggingface.co/shafire/SpectraMind-Q-ZChip-GGUF) uses one 30.13 GB file, `SpectraMind-Q-ZChip-Fit3-UD-IQ3_S.gguf`. You can also choose **Use an existing Fit 3 GGUF**. The app verifies the file's full SHA-256, prepares llama.cpp and keeps the model on the drive you picked. The previous SpectraMind Q download has different weights and its own verification record.

Select **Local large** in **Chat**. Try `What is 18 * (7 + 2)?` and look for **162** under the **ZMath** heading. A small local calculator compiled from [arithmetic.zm](native/zmath/arithmetic.zm) answers supported expressions before the model loads. Fractions, ambiguous questions and requests for explanations go through regular chat. For another test, ask who is youngest if Cora is older than Bo and Bo is older than Arun.

Before a new model session, the app checks the header, 40 trained attention matrices and output scales on disk. It rechecks the output scales on reuse. A mismatch blocks the request. Open **Models** and reinstall from a verified copy if this happens. Your other models and existing chat history stay in place.

The GGUF contains fixed weights from a simulated circuit experiment. The calculator and file checks run in the desktop app. After setup, local chat works offline without a separate ZChip app, Ollama or quantum hardware. Web tools and hosted services still use the network. See the [Fit 3 study](https://doi.org/10.5281/zenodo.25676708) for the evaluation and its limits. The weights use Apache 2.0. Source builds need a C++17 compiler for [ZMath](native/zmath/README.md).

## AI Person and Agent Zero

Open **AI Person · Agent Zero** in the Studio sidebar. Pick a character at the top of the call, or say “Switch to Agent Zero” or “Switch to AI Person”. Each has a separate conversation, voice choice, tone, checklist and model selection. Changing the character stops the previous reply. You can still choose a different conversation model from the menu.

* **AI Person** has a visible face, speech-timed lips, blinks, gaze shifts, bare hands and a leather jacket.
* **Agent Zero** wears a hood, suit and black leather gloves. The inside of the hood stays black. His head, shoulders and lighting respond to the call.

Try **“Wave with both hands”**, **“Left thumbs up”**, **“Clap”**, **“Wave, then nod”** or **“Explain with your hands”**. Ask for different numbers on each hand, switch hands or lower them. Use the gesture menu while a reply is playing to move the hands without cutting off the voice. **Stop Zero** interrupts the reply.

The desktop call renderer computes the current pose from timing, audio levels and gesture requests. It uses still surface textures. There is no clip playback, camera cut or imported performance mode in either call. Older custom files are left on disk. The listener uses audio levels and has no view of you. In 9.8, Auto prefers an installed Qwen3.5 9B over either 9B call edition. A model you pin in the call menu takes priority.

**Video options → Ultra motion** targets 30 frames per second. Low power targets 15. Turn off **Motion** for a still picture. To build from source, run `python scripts/build-person-signal.py native` with a C++ compiler before launching the app. Without that library the portraits and hand controls use simplified fallbacks.

Run `python studio.py --agent-zero` to launch the separate Agent Zero edition. For a Windows build, run `./store/build-payload.ps1 -BuildName 9.9.12-zero -AgentZero` in the normal Windows build environment. Its settings and call histories live under `TalkToAiCode-AgentZero` in the local application data directory. It reads installed voice engine locations on first use. The standard edition keeps its own profile.

The separate edition starts with [Agent Zero](https://huggingface.co/shafire/Agent-Zero-GGUF) for the hooded character and Studio, and [AI Person Agent Zero](https://huggingface.co/shafire/AI-Person-Agent-Zero-GGUF) for the original character. The local Ollama tags are `agent-zero:iq4-xs` and `ai-person-agent-zero:iq4-xs`. Weights are separate. If a tag is unavailable, open **Models** or pick **Auto**. Studio starts at **Max** effort in this profile. In calls, **Deep dive** requests more detail and **Quick chat** skips extra review.

For some questions, Agent Zero does an extra local check. It can propose an expression for exact rational arithmetic or a dependency map for a topological sort. The result depends on whether the model interpreted the problem correctly. Always check the inputs for important decisions.

## AppImage updates in 9.6.6

Download this Linux x86-64 AppImage once if you have 9.6.5 or earlier. In **About & updates**, choose **Check GitHub for updates** for future stable releases. Select **Download & verify AppImage**, then **Replace AppImage and quit**. Reopen the same path. The app verifies the GitHub URL, SHA-256, length and image header. GitHub and the publisher remain trusted.

The previous image stays alongside it with a versioned backup suffix. Keep it for recovery. Use a private, writable folder with hard-link support. If you use a shared or read-only location, download the new AppImage manually instead. [Release details](store/RELEASE_NOTES_1.16.0.0.md).

## Run Muse Q locally in 9.6.6

Open **Models → Recommended** and choose **Install Muse Q Q4_K_M** for the middle size. [SpectraMind Q - Muse Glimmer 1.5 30B](https://huggingface.co/shafire/SpectraMind-Q-Muse-Glimmer-1.5-30B-GGUF) is also available in Q3_K_M for lower memory use and Q5_K_M for higher weight precision. Each button installs a single standalone text GGUF and checks its length and SHA-256 at a pinned Hugging Face revision.

Already downloaded a GGUF? Choose **Use an existing Muse Q** for that size to verify and reuse it. [See setup and reasoning settings](store/RELEASE_NOTES_1.16.0.0.md).

On an RTX 3050 with 8 GB of VRAM and 32 GB of system RAM, Q4 answered 35 of 64 short questions exactly. The earlier Qwen4 version answered 32. [Read the paired comparison and its limits](https://doi.org/10.5281/zenodo.25402902).

## Give Zero a different count on each hand in 9.6.3

In **AI Person**, turn on **Motion** and say **“Hold up two fingers on one hand and three on the other.”** Try **“Switch hands”**, **“Count to ten on your fingers”** or **“Hands down”**. Missed a pose? Say **“I didn’t see that”** straight away and Zero will repeat it and hold it. Zero faces you, so his right hand appears on your left.

Open **Hands → Set both hands…** beside **Video options** to choose each count, swap sides or lower a hand. Select **Keep up** to hold a pose. The controls work without a microphone or a chat model. A single pose shows **Displayed** once the call view draws it.

Start a call in **AI Person**. Open **Video options → Lip sync · live speech → Test lip sync** to hear a sample without sending a question to an AI model. If wireless headphones delay the sound, choose **Move lips 80 ms later** and replay the test. Choose **Automatic timing** to reset it.

The desktop builds use 16 measured mouth shapes, a live head pose and a separate jaw motion curve. The included Kokoro setup and compatible Windows voices supply speech timings. Other recorded audio uses an estimate. The built-in face runs on the CPU. Source checkouts can build the native renderer with `python scripts/build-person-signal.py native`.

## Connect without editing files

Open **Connections** in Chat, Code or Quantum Zero. Try one of these requests. In AI Person, asking for setup ends the call before opening the private fields.

| Say or type | What happens |
| --- | --- |
| “Connect my GitHub” | Reuse an existing sign-in or approve GitHub in the browser. A fine-grained token is optional. |
| “Browse my GitHub repos” | Filter by name or language, select a repository and choose an action. Use **Load more** to include older repositories. |
| “Set up GPT-6.3 Astra” | Paste an OpenAI API project key and choose **Check access** to read the model list. **Check & use Astra** switches Studio to the paid Responses API. |
| “Compare IonQ queues for 24 qubits” | Compare reported waits on available hardware. The app excludes simulators, degraded machines and undersized devices from the recommendation. |
| “Show my recent IonQ jobs” | Use a session key to check up to eight jobs or enter a job UUID. The viewer keeps the results outside chat history. |

Use private fields for keys. Astra supports Low through Max effort. API use is billed separately by OpenAI. Local models remain available, and setup never adds a paid fallback. Public IonQ telemetry is optional. The viewer sends no prompts or circuits to IonQ.

**Try a quick PC check.** Type “Check my PC and tools” in Chat, Code or Quantum Zero, or ask Zero on a call. The app reads local system information and looks for common programs on PATH. It doesn’t install packages or launch a benchmark.

**Keep control of a run.** Type “Stop and tell me what you found” to cancel and see recorded results. Ask “Are you still running?” for status without interrupting. Code detects repeated shell commands with unchanged output and pauses if the model tries again without progress.

**Browse without leaving Studio.** Choose **Browse** beside **Search web** and enter a website. Use **Reader** for text or **Links** to follow a link. **Add link to draft** leaves the message for you to check before sending. This separate, temporary browser uses a supported installed browser. Use the regular browser connection for signed-in, interactive tasks.

**Talk to your current Chat or Code project.** Select **Voice mode**, speak and pause. The reply plays aloud and the microphone opens for your next turn. **Interrupt** gives you the floor. With headphones, enable **Interrupt by speaking** in Call options.

**Try AI Person.** Open **Call tools → Warm up model before calling** to load your choice before switching on the microphone. **Video options → React to speech and listening** adds short listening reactions and speech-timed mouth movements. **Low power** limits animation to about 15 frames per second.

**Keep a list with Zero.** Say “Make a to-do list with inspect the app, run tests and write release notes.” You can tick a box, say “Mark item two done” or ask “What’s next on my to-do list?” Say “Ask Code to work on my to-do list” to draft the outstanding items. Checking off a step records progress without running commands.

**Check a click.** The browser and Windows computer tools can click once and look for a new label, such as “Saved”. The agent can see whether the input was sent and whether the expected result appeared. Search the mini browser’s Reader with **Ctrl+F**, **F3** and **Shift+F3**.

**Direct controls.** Type or say “Wave, then nod” with either character. Both can also dance. Say “Stop Zero” to interrupt. A small meter shows microphone activity while you speak.

**Give hand directions.** Say “Raise your left arm then your right arm” or “Count to five on your fingers”. Try “Now the other hand” after a single-hand pose. Choose **Hands** to try it without a mic. The character’s left is on your right. Both can show a different count on each hand.

**Choose a call agent.** Tap a name above the portrait or say “Switch to the Mardy agent”. Zero, Friendly, Happy, Angry, Mardy, Sad, Insane, Calm and Curious share the same conversation and model. A small tag identifies each reply. Try “Count to ten on your fingers”, “Switch hands” or “Effects off”. Automatic effects include Angry’s red eyes and Sad’s rain. Eye positions are prepared from the supplied footage at build time, without accessing your camera.

**Improve the app from inside Studio.** Ask “Improve yourself” or choose **Improve TalkToAi Code** under More. Edit the proposed goal, import the official source if needed and run checks in a disposable copy. Review the diff before applying any changes to your checkout. You can restore the last applied candidate. The installed program stays unchanged. Full checks require Git and a Python environment on PATH with [the runtime dependencies](requirements-runtime.txt).

**Take a build from a call into Code.** Say “Zero, check the latest build for TalkToAi Code” or paste a GitHub Actions run link. Zero checks the job results and shows the source links. Say “Ask Code to investigate this build” to open a draft with the run link. Check the project folder and press **Send**. For private builds, connect GitHub with read access to Actions.

**During a call.** AI Person warms the selected model as the call opens, sends clear speech straight to the conversation, and checks for repeated replies before speaking. The model label shows the time to first text. Try “show me a tool” for a local clock and hardware report. Auto can choose an installed 9B model on an 8 GB GPU. Your Studio model is selected separately.

**Search during a call.** Ask either character to search for Python release notes. The call uses Studio’s preferred web search settings and adds clickable sources to the conversation. The original AI Person also has a **Video options → Use 3D avatar** setting with CPU rendering and speech animation.

**Explore Quantum Zero.** Open **Quantum Zero** in the sidebar for a separate chat with evidence-focused reasoning. Ask it to double-check a conclusion for a second model pass. **Advanced** has a local evidence-graph checker and examples for Bell, GHZ and rotation circuits. Select **Quantum Math** in another chat to use the same reasoning guidance.

**How calls move.** The [portrait controller](live_portrait.py) coordinates gaze, breathing, speech and listening. The [gesture controller](live_gestures.py) sets targets for the [arm, wrist and finger renderer](native/person-signal/live_hands.h). The two share a clock, so a hand can move during a word or a pause.

Open **Call options → Set up local voice and microphone models** for English live captions, Whisper recognition and Kokoro voices. In **Call options → Speaking voice**, choose Fable, George or Lewis. When available, the original character defaults to Fable through Automatic and Agent Zero prefers George. Voice selections are saved separately. With hands-free interruption enabled, say “Stop Zero”, pause for the microphone, then ask your next question.

Generated media shows its rendering checkpoint below the preview, with workflow and seed details on hover. In Quantum Zero, **Advanced → Show live backend status** retrieves public IonQ telemetry.

For images and video, open **Models → Media**, choose your drive and select **Set up recommended models**.

To work with GitHub, ask “Check this repo https://github.com/owner/repo” or replace “Check” with “Build” or “Improve” to open a local Code project. Say **“Connect my GitHub”** to reuse your sign-in or approve GitHub CLI in the browser. TalkToAi downloads a verified copy of the official CLI when needed. You can also enter a fine-grained token in **Settings → Connections → GitHub connection**. Ask “Show open issues” or “What is the latest release?” after naming a repository. A fine-grained token with repository Contents read access works for importing the repositories you select. Use your regular Git sign-in for remote Git operations.

Say **“Connect to my server”** to enter a host or IP address, port and username. **Sign in for agent** uses an SSH key or a password entered in a private field. After sign-in, Code can work on the selected server using the authenticated connection. **Open terminal** starts an interactive OpenSSH session. Windows users can choose PowerShell or Command Prompt. On the first password sign-in, compare the displayed fingerprint with the one from your server. “Disconnect my SSH session” ends the agent connection.

Say **“Test my Microsoft Store update”** to inspect an MSIX, APPX or bundle on your computer. The result shows its package identity, version, architecture and SHA-256. To prepare a live draft, say **“Update my Microsoft Store app”**, choose the package and select **Continue in Partner Center**. The browser checks the product identity and publisher, opens the update draft, verifies the file hash before upload and reads the validation result. Include the Store link on your first update, or choose the product in the browser. Ask explicitly to submit for certification when you are ready.

Use **New session in folder…** to work on a different drive. **Memory** shows where the conversation, project and models are stored. You can pin a goal for that session, change the folder for future GGUF downloads and see which earlier user messages were recalled when a long conversation filled the model’s context.

[Earlier changes in 9.1.3](docs/DESKTOP-9.1.3.md)

![Agent Zero in the TalkToAi Code conversation header on Windows](assets/screens/studio-zero-912.png)

**Watch Agent Zero type as replies stream.** The conversation header also shows when Zero is connecting, waiting for a tool, or building. [See how it works](docs/DESKTOP-9.1.2.md).

## Install

The GitHub downloads below are for **9.9.10**. Compare your file’s SHA-256 with the [published checksums](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.9.10/SHA256SUMS.txt) before opening it.

| System | Download | Install and open |
| --- | --- | --- |
| **Windows x64** | [Windows installer](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.9.10/TalkToAi-Code-9.9.10-Windows-Setup.exe) · [Microsoft Store](https://apps.microsoft.com/detail/9PPGFB30SHD9) | Run Setup or choose Install in the Store. Open **TalkToAi Code** from Start. The GitHub installer is unsigned. |
| **macOS on Apple silicon** | [Mac disk image](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.9.10/TalkToAi-Code-9.9.10-macOS-arm64.dmg) | Open the DMG, drag **TalkToAi Code** to **Applications**, then open the app there. The GitHub build is ad hoc signed and has no Apple notarization. |
| **Linux x86-64** | [AppImage](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.9.10/TalkToAi-Code-9.9.10-x86_64.AppImage) · [Desktop archive](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.9.10/TalkToAi-Code-9.9.10-Linux-x86_64.tar.gz) | Make the AppImage executable and open it. If it won’t launch, extract the desktop archive. From the extracted folder, run `./TalkToAiCode/TalkToAiCode` directly or `./install.sh` for an applications-menu entry. Both require glibc 2.35 or newer. |

**Upgrading an existing installation?** For the Windows installer or an AppImage from 9.6.6 or later, choose **About & updates → Check GitHub for updates**. The Microsoft Store manages its own installations. For macOS or the Linux archive, choose **About & updates → Open GitHub release notes** and download the matching package.

For smaller local models, install [Ollama](https://ollama.com/download) if you do not have it. TalkToAi reuses installed models and can set up Ollama on Windows. Choose **Models → Recommended → Install OpenZero 1.7B** to get started with about 1.1 GB of weights. If Qwen3.6 35B A3B already appears under **Installed Ollama**, select it without downloading again.

**Other large models.** Existing Research v2 installations remain available. In **Models → Recommended**, you can also choose [Research v2](https://huggingface.co/shafire/Qwen4-35B-A3B-TALKTOAICODE-Research-v2-GGUF) (31.3 GB, merged fine-tune) or the [Runtime Edition](https://huggingface.co/shafire/Qwen4-35B-A3B-Uncensored-TALKTOAICODE) (31.1 GB, custom chat template). Already have the v2 file? Use the import button to verify it locally. The app checks the published SHA-256 and prepares llama.cpp on the selected drive. Research v1 remains available. Both need substantial memory. Qwen3.6 35B remains a one-click Ollama option. Smaller machines can start with OpenZero 1.7B.

In Code, try “Open https://example.org/ and tell me the page title and source URL.” TalkToAi reads the page in your configured browser and saves the result in the chat. You can also request the page headings. A page can have a title and no headings.

## Start with an example

| What you want | Try in TalkToAi |
| --- | --- |
| **Review a long filing** | Attach a 10-K PDF and ask “Who signed the final certification?” Ask “Review the entire filing” for a page-by-page reading in batches. |
| **Search live public information** | In Chat, click **Search web** or ask “Search the web for …”. TalkToAi retrieves public sources before the selected model answers, so this works with local models too. |
| **Improve a project with Skynet** | In Code, choose **Skynet Mode**. It works in a separate copy, uses 64 model/tool cycles per pass, and adds three automatic local specialist reviews for security, performance and architecture. Review its report and diff before applying the candidate. |
| **Write or learn** | In Chat, ask “Explain this PDF in plain English.” Attach the PDF, then continue with a follow-up. |
| **Compare options** | Ask “Find a 2 TB SSD under £100 and compare delivery and returns.” Auto selects Shopping to check public seller pages and bring back links. |
| **Talk and listen** | Use **Record** to dictate a draft and **Read aloud** to hear the last reply in Chat or Code. Choose a Piper voice and a Whisper speech model under **More → Local voice settings**. [Local voice and media setup](docs/LOCAL-VOICE-AND-MEDIA.md) |
| **Check a project with multiple agents** | In Code, say “Use three agents to review the implementation, tests and README.” Agent Zero gathers separate read-only reports and brings the findings back into the task. |
| **Work in a browser or Windows app** | In Code, ask “Open my Brave browser and find the Privacy settings.” Watch the activity card for the selected browser or window and the result of each action. Local browser previews mask form fields. Windows PC Pilot refreshes the available controls after each input. |
| **Follow a long task** | In Code, choose **Keep going** and **Until done**. Ask "show my to-do list" to see progress while the job runs. |
| **Create a scene offline** | Ask "Make a 3D winter scene offline." Open the result in Evidence. Ask "Show it in my browser" for a local preview. |
| **Build a game or scene** | Open a Godot or Unity project, import a Kenney pack under **Game assets**, or ask Agent Zero to run a Blender script from the project. |
| **Make local replies quicker** | Type **`/tune`** to measure a cold and warm reply before adjusting how long Ollama keeps the model in memory. The default is now one hour. |
| **Create an image or video** | Try “Create an image of a lighthouse at blue hour” or “Create a video of waves breaking at dawn, quick preview.” The app can start your local ComfyUI installation and saves the finished file in the session’s project folder. [Supported models and setup](docs/LOCAL-VOICE-AND-MEDIA.md) |

## Learn more

- [Local task checklists, scene recovery and browser previews](docs/DESKTOP-9.1.1.md)
- [Effort levels, automatic installs, C/C++, 3D scenes without Blender, Claude API and auto-tune](docs/DESKTOP-9.1.0.md)
- [Project Python, task recovery, custom agents and long documents](docs/DESKTOP-9.0.8.md)
- [Inkling 2 Mini GPU repair and the saved-model GPU test](docs/DESKTOP-9.0.7.md)
- [Inkling 2 Mini setup, reuse and model deletion](docs/DESKTOP-9.0.4.md)
- [Agent Zero specialists and automatic project teams](docs/DESKTOP-9.0.3.md)
- [Voice, automatic tools and local media setup](docs/DESKTOP-9.0.2.md)
- [Browser, Blender, Godot, Unity and optional integrations](docs/DESKTOP-8.8.0.md)
- [Local models, provider keys and free-only routing](docs/FREE-API-ROUTING.md)
- [Project instructions and reversible source improvement](docs/CUSTOMIZE-AND-IMPROVE.md)
- [Research and protocol evidence](docs/DESKTOP-9.0.0.md#research)
- [Earlier features, screenshots and release history](docs/archive/README-8.9.0.md)

## Support development

TalkToAi Code is free to use commercially under the MIT license. If your company group uses it commercially and earned more than US$1 million in consolidated net profit in its last financial year, please consider a voluntary US$1,000 annual contribution per group. To arrange a contribution, use the Contact link on [TalkToAi.org](https://talktoai.org/).

[Cite TalkToAi Code](CITATION.cff) · [Research and evaluations](https://talktoai.org/research/) · Shafaet Brady Hussain · [ORCID iD 0009-0003-3420-7544](https://orcid.org/0009-0003-3420-7544)

[Source downloads and SHA-256 checksums](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/latest) · [MIT license](LICENSE)
