"""Present model identity from the runtime selected by the app."""
import re


def identity_question(text):
    body = " ".join(text.casefold().replace("’", "'").split()).strip(" .!?")
    body = re.sub(r"^(?:(?:hi|hey|hello|sir|zero|agent zero|please|so)[ ,]+)+", "", body)
    body = re.sub(r"(?:[, ]+(?:sir|please|right now|currently|exactly|today))+$", "", body)
    return bool(re.fullmatch(
        r"(?:what|which) (?:exact |actual |local |ai |language |underlying |base )*(?:llm|model)(?: version| name)? "
        r"(?:are you(?: (?:using|running)(?: on)?)?|is (?:running|selected|active)|(?:do|did) you use|powers (?:you|this chat))"
        r"|(?:what(?:'s| is)|tell me) your (?:actual |underlying |current )?(?:model|llm)(?: name| id| version)?"
        r"|are you (?:running (?:on )?|using )?(?:gpt[- ]?[0-9][\w.-]*|chatgpt|qwen[\w.:-]*)"
        r"(?: or (?:gpt[- ]?[0-9][\w.-]*|chatgpt|qwen[\w.:-]*))?", body))


def route_identity(agent, model, route, *, previous=False):
    names = {'local': 'local Ollama', 'local_large': 'Local large', 'server': 'your server',
             'provider': 'your API provider', 'inkling': 'local Inkling'}
    if not model:
        return f"I’m {agent} in TalkToAi Code. Auto routing will select a model when you send a model request."
    if not previous and route == 'local_large' and model == 'spectramind-q':
        model = 'SpectraMind Q ZChip · Fit 3 [spectramind-q]'
    prefix = "The last model selected for this conversation was" if previous else "The selected model is"
    return f"I’m {agent} in TalkToAi Code. {prefix} {model} ({names.get(route, route)})."
