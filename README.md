<p align="center"><img src="assets/store/icon-150.png" width="88" height="88" alt="Agent Zero"></p>

# TalkToAi Code

**Private AI for everyday work and projects.** Chat or dictate a message, compare sources, write code, and work on games or creative projects. No TalkToAi account is required. Local Ollama chat works without a subscription or API key; cloud providers are optional and use credentials you choose.

[**Download the latest published release**](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/latest) · [Microsoft Store](https://apps.microsoft.com/detail/9PPGFB30SHD9) · [What's new](store/RELEASE_NOTES_1.10.6.0.md) · [Get help](https://github.com/ResearchForumOnline/TalkToAi-Code/issues)

**Desktop 9.1.6** adds one-click media setup. Open **Models → Media**, choose a drive, then select **Set up recommended models** for local images, video, narration and dictation in Chat and Code. PC Pilot can wait for a visible result after clicking. A reopened Blender conversation can give you the exact paths of the scene and its rebuild script.

Use **New session in folder…** to work on a different drive. **Memory** shows where the conversation, project and models are stored. You can pin a goal for that session, change the folder for future GGUF downloads and see which earlier user messages were recalled when a long conversation filled the model’s context.

[Earlier changes in 9.1.3](docs/DESKTOP-9.1.3.md)

![Agent Zero in the TalkToAi Code conversation header on Windows](assets/screens/studio-zero-912.png)

**Watch Agent Zero type as replies stream.** The conversation header also shows when Zero is connecting, waiting for a tool, or building. [See how it works](docs/DESKTOP-9.1.2.md).

## Install

| System | Download | Install and open |
| --- | --- | --- |
| **Windows x64** | [Windows installer](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.1.6/TalkToAi-Code-9.1.6-Windows-Setup.exe) · [Microsoft Store](https://apps.microsoft.com/detail/9PPGFB30SHD9) | Run Setup or choose Install in the Store. Open **TalkToAi Code** from Start. |
| **macOS on Apple silicon** | [Mac disk image](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.1.6/TalkToAi-Code-9.1.6-macOS-arm64.dmg) | Open the DMG, drag **TalkToAi Code** to **Applications**, then open the app there. The GitHub build is ad hoc signed and has no Apple notarization. |
| **Linux x86-64** | [AppImage](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.1.6/TalkToAi-Code-9.1.6-x86_64.AppImage) · [Desktop archive](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/download/v9.1.6/TalkToAi-Code-9.1.6-Linux-x86_64.tar.gz) | Make the AppImage executable and open it, or extract the archive and run `./install.sh` for an applications-menu entry. The binaries require glibc 2.35 or newer. |

For local answers, install [Ollama](https://ollama.com/download) if you do not have it. TalkToAi reuses installed models and can set up Ollama on Windows. Choose **Models → Recommended → Install OpenZero 1.7B** to get started with about 1.1 GB of weights. If Qwen3.6 35B A3B already appears under **Installed Ollama**, select it without downloading again.

The small-model default remains OpenZero 1.7B, and Qwen3.6 35B remains the default for Local large. **Models → Recommended** also offers a one-click Ternary Bonsai 2.5 27B Q2_0 install for Ollama. The exact [PQ2_0 GGUF](https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF/blob/main/Ternary-Bonsai-2.5-27B-PQ2_0.gguf) can be saved for PrismML’s llama.cpp fork; PQ2_0 is not an Ollama import format.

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
| **Work in a browser or Windows app** | In Code, ask “Open my Brave browser and find the Privacy settings.” Inspect and control supported windows using Windows PC Pilot or an available browser session. |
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

TalkToAi Code 9.1.6 is free to use commercially under the MIT license. If your company group uses it commercially and earned more than US$1 million in consolidated net profit in its last financial year, please consider a voluntary US$1,000 annual contribution per group. To arrange a contribution, use the contact details on [Shafaet's website](https://talktoai.org/personal/#contact).

Created by **Shafaet Brady Hussain** in Nottingham, England. [TalkToAi.org](https://talktoai.org) · [Cite TalkToAi Code](CITATION.cff)

[Source downloads and SHA-256 checksums](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/latest) · [MIT license](LICENSE)
