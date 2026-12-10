# TalkToAi Code 9.3.2

- AI Person checks streamed answers before speaking them. If a model repeats a recent answer to a different question, Zero retries once using the caller’s remarks. A request to repeat something on purpose still works.
- Calls start warming the selected local model when you open the microphone. Clear live transcripts go straight to the conversation. Uncertain speech can still use the installed Whisper model. Zero can start speaking at the first complete clause.
- The call shows how long the selected model takes to produce its first text. Ending a call releases its native Research model when Studio is idle. Ollama call requests use a five-minute idle timeout.
- Ask Zero to try a tool during a call for a live local-clock reading and the device report. In AI Person’s model menu, Auto can use an installed 9B model on an 8 GB GPU. Studio retains its own selected model.
- Microsoft Store updates recognize package paths such as `test builds/Preview.msix`. The words in a filename no longer change an explicit update request into a local preview.
