<p align="center"><img src="assets/store/icon-150.png" width="88" height="88" alt="Agent Zero"></p>

# TalkToAi Code

**Private AI for everyday work and projects.** Chat or dictate a message, compare sources, write code, and work on games or creative projects. No TalkToAi account is required. Local Ollama chat works without a subscription or API key; cloud providers are optional and use credentials you choose.

[**Download the latest published release**](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/latest) · [Microsoft Store](https://apps.microsoft.com/detail/9PPGFB30SHD9) · [What's new](store/RELEASE_NOTES_1.15.6.0.md) · [Get help](https://github.com/ResearchForumOnline/TalkToAi-Code/issues)

## AppImage updates in 9.6.6

Download this Linux x86-64 AppImage once if you have 9.6.5 or earlier. In **About & updates**, choose **Check GitHub for updates** for future stable releases. Select **Download & verify AppImage**, then **Replace AppImage and quit**. Reopen the same path. The app verifies the GitHub URL, SHA-256, length and image header. GitHub and the publisher remain trusted.

The previous image stays alongside it with a versioned backup suffix. Keep it for recovery. Use a private, writable folder with hard-link support. If you use a shared or read-only location, download the new AppImage manually instead. [Release details](store/RELEASE_NOTES_1.15.6.0.md).

## Run Muse Q locally in 9.6.6

Open **Models → Recommended** and choose **Install Muse Q Q4_K_M** for the middle size. [SpectraMind Q - Muse Glimmer 1.5 30B](https://huggingface.co/shafire/SpectraMind-Q-Muse-Glimmer-1.5-30B-GGUF) is also available in Q3_K_M for lower memory use and Q5_K_M for higher weight precision. Each button installs a single standalone text GGUF and checks its length and SHA-256 at a pinned Hugging Face revision.

Already downloaded a GGUF? Choose **Use an existing Muse Q** for that size to verify and reuse it. [See setup and reasoning settings](store/RELEASE_NOTES_1.15.6.0.md).

On an RTX 3050 with 8 GB of VRAM and 32 GB of system RAM, Q4 answered 35 of 64 short questions exactly. The earlier Qwen4 version answered 32. [Read the paired comparison and its limits](https://doi.org/10.5281/zenodo.25402902).

## Run SpectraMind Q locally in 9.6.4

Open **Models → Recommended → Install SpectraMind Q**. The new **Local large** default is a [Qwen4 35B A3B model](https://huggingface.co/shafire/SpectraMind-Q) in one 30.13 GB GGUF. If you have the file, choose **Use an existing SpectraMind Q file**. TalkToAi checks its SHA-256 and prepares llama.cpp on your chosen drive. You can then run the model offline without an API key or Ollama. Web tools and hosted providers still use the network.

Try asking **“A qubit is in the state (3|0⟩ + 4|1⟩)/5. What is the probability of measuring 1?”** Check the answer by squaring the amplitude 4/5. You should get 16/25.

## Give Zero a different count on each hand in 9.6.3

In **AI Person**, turn on **Motion** and say **“Hold up two fingers on one hand and three on the other.”** Try **“Switch hands”**, **“Count to ten on your fingers”** or **“Hands down”**. Missed a pose? Say **“I didn’t see that”** straight away and Zero will repeat it and hold it. Zero faces you, so his right hand appears on your left.

Open **Hands → Set both hands…** beside **Video options** to choose each count, swap sides or lower a hand. Select **Keep up** to hold a pose. The controls work without a microphone or a chat model. A single pose shows **Displayed** once the call view draws it.

Start a call in **AI Person**. Open **Video options → Lip sync · filmed speech → Test lip sync** to hear a sample without sending a question to an AI model. If wireless headphones delay the sound, choose **Move lips 80 ms later** and replay the test. Choose **Automatic timing** to reset it.

The desktop builds use 16 measured mouth shapes, the recorded head pose and a separate jaw motion curve. The included Kokoro setup and compatible Windows voices supply speech timings. Other recorded audio uses an estimate. Leave **Responsive portrait** and **Use audio-paced filmed performance** on for the built-in face. This runs on the CPU in both camera views. Source checkouts can build the native renderer with `python scripts/build-person-signal.py native`.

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

**Try AI Person.** Open **Call tools → Warm up model before calling** to load your choice before switching on the microphone. **Video options → Responsive portrait** adds short listening reactions and speech-timed mouth movements. **Low power** limits animation to about 15 frames per second and pauses live GPU lip sync.

**Keep a list with Zero.** Say “Make a to-do list with inspect the app, run tests and write release notes.” You can tick a box, say “Mark item two done” or ask “What’s next on my to-do list?” Say “Ask Code to work on my to-do list” to draft the outstanding items. Checking off a step records progress without running commands.

**Check a click.** The browser and Windows computer tools can click once and look for a new label, such as “Saved”. The agent can see whether the input was sent and whether the expected result appeared. Search the mini browser’s Reader with **Ctrl+F**, **F3** and **Shift+F3**.

**No model wait for a wave.** Direct requests to wave, nod or dance use the built-in video player. Type or say "Wave then hold up one finger and dance". Interrupt with "Stop Zero" or a new request. A small live indicator shows microphone activity during listening.

**Give Zero directions.** Say “Raise your left arm then your right arm”, “Count to five on your fingers” or “Show two fingers on your right hand and four on your left”. Try “Now the other hand” after a single-hand pose. Choose **Call tools → Hands and counting** to try it without a mic. Zero faces you, so his left is on your right. The 1056 × 792 portrait camera uses recorded performances paced to speech. The default video camera switches to a wider performance for finger counts. The shoulder, elbow and sleeve are recorded together. A locally animated glove follows the tracked wrist. For two hands the second sleeve is mirrored, with independent fingers. The optional procedural portrait has illustrated arms. Try **Playful** or **Quick chat** for a different conversation style.

**Choose a call agent.** Tap a name above the portrait or say “Switch to the Mardy agent”. Zero, Friendly, Happy, Angry, Mardy, Sad, Insane, Calm and Curious share the same conversation and model. A small tag identifies each reply. Try “Count to ten on your fingers”, “Switch hands” or “Effects off”. Automatic effects include Angry’s red eyes and Sad’s rain. Eye positions are prepared from the supplied footage at build time, without accessing your camera. Imported clips keep their own eyes.

**Improve the app from inside Studio.** Ask “Improve yourself” or choose **Improve TalkToAi Code** under More. Edit the proposed goal, import the official source if needed and run checks in a disposable copy. Review the diff before applying any changes to your checkout. You can restore the last applied candidate. The installed program stays unchanged. Full checks require Git and a Python environment on PATH with [the runtime dependencies](requirements-runtime.txt).

**Take a build from a call into Code.** Say “Zero, check the latest build for TalkToAi Code” or paste a GitHub Actions run link. Zero checks the job results and shows the source links. Say “Ask Code to investigate this build” to open a draft with the run link. Check the project folder and press **Send**. For private builds, connect GitHub with read access to Actions.

**During a call.** AI Person warms the selected model as the call opens, sends clear speech straight to the conversation, and checks for repeated replies before speaking. The model label shows the time to first text. Try “show me a tool” for a local clock and hardware report. Auto can choose an installed 9B model on an 8 GB GPU. Your Studio model is selected separately.

**Search from AI Person.** Say or type “Zero, search the web for Python release notes.” Zero uses Studio’s preferred web search settings and adds clickable sources to the conversation. For an animated alternative to the filmed performances, turn on **Video options → Use 3D avatar**. The portrait uses CPU rendering and moves its lips in time with Zero’s voice.

**Explore Quantum Zero.** Open **Quantum Zero** in the sidebar for a separate chat with evidence-focused reasoning. Ask it to double-check a conclusion for a second model pass. **Advanced** has a local evidence-graph checker and examples for Bell, GHZ and rotation circuits. Select **Quantum Math** in another chat to use the same reasoning guidance.

**Call Zero in AI Person.** His [local agent profile](assets/zero-avatar/agent.json) describes his male voice, video avatar and conversational reactions. Each turn includes the microphone, motion and available gesture settings. Fourteen video performances cover listening, thinking, speaking, greetings, gestures and expressions. Ask “Wave, then hold up one finger,” “Look mardy,” or “Show me a dance.” The footage plays locally. Before each phrase plays, Zero matches its recorded voice to a sequence of intact frames of the actor. The mouth follows syllables and brief pauses while the eyes and head move with it. Between phrases he returns to listening. A microphone meter shows when your voice is reaching the call. Video options also offers an alternative renderer. Ask Zero to draw an image or create a 3D scene in Blender to open the brief in Studio. Your call ends when Studio takes over, and the new task shows progress and saved files. You can also type during a call, switch motion off or resume the conversation later. [Watch Zero speak in close-up](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.2.10/Zero-9.2.10-speaking-closeup.mp4)

Open **Call options → Set up local voice and microphone models** for English live captions, Whisper recognition and Kokoro voices. Zero offers three British male voices: Fable, George and Lewis. Natural prefers Fable when installed. With hands-free interruption enabled, say "Stop Zero", pause for the microphone, then ask your next question. You can also use the Interrupt button. AI Person Auto can use an installed Qwen3.5 9B or Qwen3 8B on an 8 GB GPU. You can choose **Natural** or **Fast** yourself. Under **Video options**, you can import a performance or install MuseTalk for speech-generated mouth movement on a compatible NVIDIA GPU. The included videos and speech animation work on CPU.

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

| System | Download | Install and open |
| --- | --- | --- |
| **Windows x64** | [Windows installer](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.6.6/TalkToAi-Code-9.6.6-Windows-Setup.exe) · [Microsoft Store](https://apps.microsoft.com/detail/9PPGFB30SHD9) | Run Setup or choose Install in the Store. Open **TalkToAi Code** from Start. |
| **macOS on Apple silicon** | [Mac disk image](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.6.6/TalkToAi-Code-9.6.6-macOS-arm64.dmg) | Open the DMG, drag **TalkToAi Code** to **Applications**, then open the app there. The GitHub build is ad hoc signed and has no Apple notarization. |
| **Linux x86-64** | [AppImage](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.6.6/TalkToAi-Code-9.6.6-x86_64.AppImage) · [Desktop archive](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.6.6/TalkToAi-Code-9.6.6-Linux-x86_64.tar.gz) | Make the AppImage executable and open it, or extract the archive and run `./install.sh` for an applications-menu entry. The binaries require glibc 2.35 or newer. |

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
