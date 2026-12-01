# TalkToAi Code 9.1.3 release candidate

This is a source and Store package candidate. The latest published direct installer remains 9.1.2, and the candidate has not been submitted to Microsoft Store.

- Save exported conversations through an atomic replacement so an interrupted write does not leave a partial transcript at the chosen destination.
- Validate updater metadata against the expected GitHub release and installer asset, require the published SHA-256 digest, download to a unique temporary file, and replace the destination only after the digest matches.
- Set the next Microsoft Store package version to 1.10.3.0 and make the Windows SDK `MakeAppx.exe` path configurable for reproducible packaging.
- Add a persistent **Search web** action to Chat and explain that TalkToAi performs public lookups before generation, including with local models. Attached files stay local; Chat asks the user to remove them before an explicit web search.
- Add verified one-click Ternary Bonsai 2.5 27B Q2_0 installation into Ollama and a separate exact PQ2_0 download for PrismML’s llama.cpp fork. OpenZero 1.7B and Qwen3.6 35B remain the fresh-install defaults until the user selects another model.
- Give each Skynet candidate pass 64 model/tool cycles and add three automatic local Super Agent reviews for security, performance and architecture. Their read-only findings can guide later passes and appear in the candidate report.
- No TalkToAi account is required. Local model use remains available without an API subscription or provider credential.

Cloud-provider credentials remain optional and are sent only to the provider selected by the user.
