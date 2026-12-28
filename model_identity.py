"""Present model identity from the runtime selected by the app."""
import re


def identity_question(text):
    body = " ".join(text.casefold().replace("’", "'").split()).strip(" .!?")
    body = re.sub(r"^(?:(?:hi|hey|hello|sir|zero|agent zero|please|so)[ ,]+)+", "", body)
    body = re.sub(r"(?:[, ]+(?:sir|please|right now|currently|exactly|today))+$", "", body)
    return bool(re.fullmatch(
        r"(?:what|which) (?:exact |actual |local |ai |language |underlying |base )*(?:llm|model)(?: version| name)? "
        r"(?:are you(?: (?:using|running)(?: on)?)?|is (?:running|selected|active)|(?:do|did) you use|powers (?:you|this chat))"
        r"|(?:what|which) llm"
        r"|(?:what(?:'s| is)|tell me) your (?:actual |underlying |current )?(?:model|llm)(?: name| id| version)?"
        r"|are you (?:running (?:on )?|using )?(?:gpt[- ]?[0-9][\w.-]*|chatgpt|qwen[\w.:-]*)"
        r"(?: or (?:gpt[- ]?[0-9][\w.-]*|chatgpt|qwen[\w.:-]*))?", body))


def route_identity(agent, model, route, *, previous=False):
    names = {'local': 'local Ollama', 'local_large': 'Local large', 'server': 'your server',
             'provider': 'your API provider', 'inkling': 'local Inkling'}
    if not model:
        return f"I’m {agent} in TalkToAi Code. Auto routing will select a model when you send a model request."
    if route == 'local_large' and model == 'spectramind-q':
        model = 'SpectraMind Q ZChip · Fit 3 [spectramind-q]'
    source = names.get(route, route)
    if previous:
        return f"The last model selected for {agent} was {model} ({source})."
    return f"The selected model for {agent} is {model} ({source})."


# The model ID by itself can also be a user-defined alias on another provider.
# Only the local-large edition backed by the application's catalog is Fit 3.
FIT3_CONTEXT = (
    'SpectraMind Q ZChip · Fit 3 is the local Qwen4 35B A3B edition. '
    'ZChip here refers to an experiment that used a simulated circuit to adjust model weights. '
    'The GGUF stores fixed weights. Inference runs locally through llama.cpp. '
    'The desktop app runs ZMath separately for supported exact arithmetic and V14 operations. '
    'V14 encodes 32 possible payloads as 14-bit words. The signed ZMath and ZChip conventions differ. '
    'Do not claim to inspect weights, run quantum hardware, or know undocumented training details.'
)


# Technical names must form a complete question. Style requests change the
# length of a local definition, never the topic or the user's transcript.
_DEFINITIONS = {
    'v14': 'V14 uses 14 bits to encode one of 32 possible values.',
    'zchip': 'In SpectraMind Q Fit 3, ZChip refers to a simulated circuit experiment that adjusted model weights.',
    'zmath': 'ZMath Code is a programming language the app uses for calculations, voice timing and desktop checks.',
    'zba': 'Zero Boundary Algebra uses six labels for entry, boundary, emergence and their mirrors.',
}
_BRIEF_DEFINITION = re.compile(
    r"[, ]+(?:briefly|in (?:one|1|a) (?:short |simple )?sentence)(?:[, ]+(?:please|sir))?[ .!?]*$", re.I)


def about_question(text):
    """Route only standalone questions about this app. Keep combined tasks with the model."""
    body = " ".join(text.casefold().replace("’", "'").split()).strip(' .!?')
    body = re.sub(r'^(?:(?:oh i see|okay|ok|so|sir|please|hey|hello|hi|agent zero|ai person|zero)[ ,!.]+)+', '', body)
    body = re.sub(r'[, ]+(?:please|sir)$', '', body)
    for topic, pattern in (
        ('intro', r"(?:who(?: and what)?|what) are you|what(?:'s| is) your name|introduce yourself"),
        ('abilities', r"what can you do(?: for me)?|tell me (?:about yourself|who you are)(?: and what you can do)?"),
        ('training', r"(?:(?:were|was) you|you (?:were|was)) trained (?:with|using|on) "
                     r"(?:my |the )?quantum (?:research|hardware|computers?)(?:[, ]+did you know that)?"
                     r"|did you know (?:that )?you (?:were|was) trained using (?:my )?quantum research"
                     r"|how was (?:spectramind[ -]?q )?(?:zchip )?fit 3 trained"),
        ('zchip', r"(?:what(?:'s| is)|(?:can you )?explain|tell me about) (?:your )?z[ -]?chip(?: in (?:this model|spectramind q))?"),
        ('v14', r"(?:what(?:'s| is)|(?:can you )?explain|tell me about) (?:your )?v[ -]?14(?:[ -]bit)?(?: binary)?"),
        ('zba', r"(?:what(?:'s| is)|(?:can you )?explain|tell me about) (?:zero boundary algebra|zba)"),
        ('zmath', r"(?:what(?:'s| is)|(?:can you )?explain|tell me about) z[ -]?math(?: code)?"),
    ):
        target = _BRIEF_DEFINITION.sub('', body) if topic in _DEFINITIONS else body
        if re.fullmatch(pattern, target):
            return topic
    return None


def call_about_question(text, *, typed):
    """Keep the original transcript. Treat uncertain spoken names as suggestions."""
    topic = about_question(text)
    if typed or topic:
        return topic, ''
    line = ' '.join(text.casefold().replace('’', "'").split()).strip(' .?!')
    if line in ('will you trained using quantum research', 'where you trained using quantum research'):
        return 'training', 'Did you mean whether I was trained using quantum research? '
    # A global Whisper glossary can turn unrelated words into product names.
    # Limit alternatives to short, complete questions in voice calls.
    match = re.fullmatch(
        r"(?:(?:please|so|sir|agent zero)[ ,]+)*(?:what(?:'s| is)|(?:can you )?explain|tell me about)"
        r" (?:your )?(.+?)(?:,? (?:please|sir))?", line)
    if not match:
        return None, ''
    name = _BRIEF_DEFINITION.sub('', match[1])
    if re.fullmatch(r'z(?:ee|ed)?[ -]?chip', name):
        return 'zchip', ''
    if re.fullmatch(r'z(?:ee|ed)?[ -]?math(?: code)?', name):
        return 'zmath', ''
    if re.fullmatch(r'v(?:ee)?[ -]?(?:fourteen|14)(?:[ -]bit)?(?: binary)?', name):
        return 'v14', ''
    # Reproduced with English speech recognition delivering "Zen Chimp" for
    # "Z Chip" and "Z-Moth" for "Z Math". Never silently rewrite these.
    if name in ('zen chimp', 'zenchimp', 'z-chimp', 'z chimp', 'z-chep'):
        return 'zchip', 'Did you mean ZChip? '
    if name in ('siro boundary algebra', 'there a boundary algebra'):
        return 'zba', 'Did you mean Zero Boundary Algebra? '
    if name in ('z-moth', 'z moth'):
        return 'zmath', 'Did you mean ZMath? '
    return None, ''


def about_answer(topic, agent, *, fit3=False, pc_pilot=False, question=''):
    if topic in _DEFINITIONS and _BRIEF_DEFINITION.search(' '.join(question.split())):
        return _DEFINITIONS[topic]
    # The assistant, the selected model and the actions available in this
    # workspace are different answers, even when asked in consecutive turns.
    if topic == 'intro':
        return (f'I’m {agent}, the assistant in TalkToAi Code. '
                'You can switch the language model I use without leaving this conversation.')
    if topic == 'abilities':
        tools = (' With PC Pilot enabled, I can also inspect windows and use desktop controls in Act mode.'
                 if pc_pilot else '')
        return ('I can explain a project, edit and test code, or work through a problem with you.'
                ' You can choose ZMath Code for a new task, talk with me in AI Person, or ask for a local '
                'Agent Zero portrait. Other image and video requests can use ComfyUI.' + tools)
    if topic == 'training':
        lead = ('Your selected model is SpectraMind Q ZChip Fit 3. ' if fit3 else
                'I can describe the Fit 3 study, but I can’t verify the training of your current model. ')
        return (lead + 'The researchers adapted Qwen4’s attention weights and tested output scales '
                'from a simulated quantum circuit. The study describes a simulation, with no quantum '
                'computer needed to run the model.')
    if topic == 'zba':
        return ('Zero Boundary Algebra is Shafaet Brady Hussain’s system of six labels for entry, '
                'boundary, emergence and their mirrors. The V14 codebook uses 32 pairs of labels, '
                'one for each five-bit input. Try **/v14 inspect 3629**.')
    if topic == 'v14':
        return ('V14 represents each of 32 payloads with a 14-bit word. For example, word 3629 means 0 in '
                'ZMath’s signed convention and −16 in ZChip’s. Try **/v14 inspect 3629** or **/v14 encode -7**.')
    if topic == 'zmath':
        return ('ZMath Code is the language used for the desktop calculator, V14 word checks, screenshot '
                'coordinate mapping and a call repeat check. Try **New ZMath Code task** to write a .zm '
                'program, or **/v14 encode 5** to see a word.'
                + (' You can also ask **What is 18 * (7 + 2)?** in Chat.' if fit3 else ''))
    if topic == 'zchip':
        return (('Your selected Fit 3 model' if fit3 else 'The optional SpectraMind Q ZChip Fit 3 model')
                + ' uses weights adjusted in a simulated circuit experiment. Those changes are stored in the '
                  'Qwen4 GGUF file. Chat runs locally through llama.cpp without live quantum hardware. '
                  'ZChip also uses a 14-bit format called V14. Try **/v14 inspect 3629** to see how it works.')
    raise ValueError('Unknown app question')
