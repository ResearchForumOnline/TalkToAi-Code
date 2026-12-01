# TalkToAi Code 9.1.3

The Microsoft Store package 1.10.3.0 entered certification on 1 December 2026. See GitHub Releases for published direct installers.

[Windows, macOS Apple Silicon and Linux installers](https://github.com/ResearchForumOnline/TalkToAi-Code/releases/tag/v9.1.3) were published on 1 December 2026 after the test and platform build jobs passed. SHA-256 checksums accompany the downloads.

- Save exported conversations through an atomic replacement so an interrupted write does not leave a partial transcript at the chosen destination.
- Validate updater metadata against the expected GitHub release and installer asset, require the published SHA-256 digest, download to a unique temporary file, and replace the destination only after the digest matches.
- Set the next Microsoft Store package version to 1.10.3.0 and make the Windows SDK `MakeAppx.exe` path configurable for reproducible packaging.
- Add a persistent **Search web** action to Chat and explain that TalkToAi performs public lookups before generation, including with local models. Attached files stay local; Chat asks the user to remove them before an explicit web search.
- Add verified one-click Ternary Bonsai 2.5 27B Q2_0 installation into Ollama and a separate exact PQ2_0 download for PrismML’s llama.cpp fork. OpenZero 1.7B and Qwen3.6 35B remain the fresh-install defaults until the user selects another model.
- Give each Skynet candidate pass 64 model/tool cycles and add three automatic local Super Agent reviews for security, performance and architecture. Their read-only findings can guide later passes and appear in the candidate report.
- No TalkToAi account is required. Local model use remains available without an API subscription or provider credential.

Cloud-provider credentials remain optional and are sent only to the provider selected by the user.

## Subsequent source improvements

The main branch also recovers from empty or unusable search-result pages using the public RSS fallback when the search preference is Auto or Bing. An explicitly selected different engine stays selected. Cancellation is checked after the fallback, and failed-page text is excluded from the answer evidence. Observations carry a UTC retrieval time, distinguished from publication time, and Chat shows the source count before writing the answer.

These subsequent changes are source updates and are not included in the frozen v9.1.3 installers or the submitted 1.10.3.0 Store package.
