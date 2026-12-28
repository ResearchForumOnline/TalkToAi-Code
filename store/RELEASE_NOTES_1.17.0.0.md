# TalkToAi Code 9.8.0 desktop

## Choose a picture or an editable model

Choose **Create an image** or **Design in Blender** in a new chat. Both shortcuts fill in an editable draft. Ask **Draw a picture of yourself** for a still image with ComfyUI. Ask **Draw a picture of yourself in Blender** for a 3D Agent Zero portrait. With Act enabled, reply **Use Blender instead** directly after an image request to switch. Open the saved project files from Evidence. If Blender is unavailable, the local scene builder can save a GLB and an offline viewer.

Open **Models → Media → Test local engine** to check a selected workflow. The app reports progress during a slow startup and waits up to six minutes for its managed ComfyUI process. A busy server, a failed process and missing models have different recovery steps.

## Conversations and calls

* Choose **Type and listen** to start with the microphone off. Interrupt, switch characters or end the call to stop old audio. You can keep typing while you listen.
* Auto prefers an installed Qwen3.5 9B when the alternative is one of the two 9B character models. Select a model directly to keep it pinned. This changes call routing without replacing any weights.
* Ask **What model are you?** for the model selected in that conversation. Calls can use a different model from Chat.
* Try **What is Z Chip?** or **Explain V fourteen** aloud. If speech recognition produces a familiar soundalike, the reply checks what you meant and leaves your original transcript visible.
* Agent Zero checks recent answers before speaking and retries a near-duplicate with fresh context. The check can briefly delay the first words. Explicit requests to repeat remain available.
* Type **Calculate 38 * 57** or **/v14 encode -7** in AI Person. Try **/v14 inspect 3629**, **/v14 check** or **/v14 dot 3 -4 | -5 2** to trace a signed calculation. Signed ZMath and ZChip readings are labeled separately.

## PC Pilot on Windows

Vision models use the coordinates of the screenshot they receive. A point click requires a fresh preview. The app limits desktop input to one action per model turn and reports when the requested change cannot be verified. Windows controls can be located by name and checked again after an action. Duplicate requests and stale targets are rejected. Existing permission settings still apply.
