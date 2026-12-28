"""Choose local model settings from this computer's hardware.

Pure functions: nothing here measures, downloads or changes anything. The
figures are estimates made from the model's file size, and every plan says so
in plain words, so the user can see why a setting was chosen.

The rules follow what works for running a large model on a small graphics
card: give the model as much context as memory really allows, keep part of it
on the processor when it does not fit, use the sampling values the model's
makers publish, and never cut a slow local reply short with a cloud-sized
time or length limit.
"""
from dataclasses import dataclass, field
import re

from local_inference_zm import zmath_call as inference_rule


GIB = 1024 ** 3
CONTEXT_CHOICES = (8192, 16384, 32768, 65536)
# Options the app may pass to a local Ollama model. Anything else is ignored.
LOCAL_OPTION_KEYS = ('num_thread', 'num_gpu', 'num_batch', 'top_k', 'top_p', 'min_p', 'repeat_penalty', 'presence_penalty')
_OPTION_LIMITS = {'num_thread': (1, 256), 'num_gpu': (0, 999), 'num_batch': (16, 2048), 'top_k': (1, 1000),
                  'top_p': (0.0, 1.0), 'min_p': (0.0, 1.0), 'repeat_penalty': (0.5, 2.0), 'presence_penalty': (-2.0, 2.0)}
# Hosted first-party APIs whose current models all accept far more than the local default.
_LARGE_CONTEXT_HOSTS = ('https://api.openai.com/v1', 'https://api.anthropic.com/v1', 'https://api.x.ai/v1',
                        'https://generativelanguage.googleapis.com/v1beta/openai')


def local_options(performance):
    """The checked local-model options from a performance mapping."""
    supplied = (performance or {}).get('ollama_options')
    checked = {}
    for name in LOCAL_OPTION_KEYS:
        value = supplied.get(name) if isinstance(supplied, dict) else None
        if type(value) not in (int, float):
            continue
        low, high = _OPTION_LIMITS[name]
        if low <= value <= high and (type(value) is int or name not in ('num_thread', 'num_gpu', 'num_batch', 'top_k')):
            checked[name] = value
    return checked


def sampling_preset(model):
    """Published sampling values for a model family, or {} to leave the model's own defaults.

    Ollama's own library models already carry these. Models pulled from a GGUF
    repository often do not, and then the server's generic defaults apply.
    """
    name = (model or '').lower().rsplit('/', 1)[-1]
    if re.search(r'qwen[-_ ]?3\.8', name):
        return {'top_k': 20, 'top_p': 0.95, 'min_p': 0.0, 'repeat_penalty': 1.0, 'presence_penalty': 0.0}
    if re.search(r'qwen[-_ ]?3', name):
        return {'top_k': 20, 'min_p': 0.0, 'repeat_penalty': 1.0}
    return {}


def measured_bytes(value):
    """Normalize local inventory data before entering the bounded i64 rules."""
    try:
        size = int(value) if not isinstance(value, bool) else 0
    except (TypeError, ValueError, OverflowError):
        return 0
    return size if 0 < size < 2**63 and inference_rule('memory_size', size) else 0


def context_bytes(model_bytes, tokens, kv_cache='f16'):
    """Estimated memory for a context of this many tokens.

    Dense models with grouped-query attention keep roughly 110 to 260 KB per
    token at full precision, rising slowly with size: about 96 KB plus one
    100,000th of the model file. Models with sliding-window or linear-attention
    layers need less, so this errs towards a smaller context. It is an estimate
    for choosing between 8K, 16K, 32K and 64K, not a measurement.
    """
    divider = {'q8_0': 2, 'q4_0': 4}.get(kv_cache, 1)
    return max(0, inference_rule('context_bytes', measured_bytes(model_bytes), int(tokens), divider))


@dataclass(frozen=True)
class Plan:
    num_ctx: int
    placement: str                      # 'gpu', 'split', 'cpu', 'too_large' or 'unknown'
    options: dict = field(default_factory=dict)
    notes: tuple = ()
    model_bytes: int = 0

    def summary(self):
        return ' '.join(self.notes)


def plan(hardware, *, model='', model_bytes=0, configured_ctx=8192, context_limit=0, effort='high'):
    """Recommend a context size and options for one local model on this computer."""
    configured_ctx = int(configured_ctx) if configured_ctx in CONTEXT_CHOICES else 8192
    options = sampling_preset(model)
    notes = []
    if options:
        notes.append('Using the sampling values published for this model family.')
    hardware = hardware or {}
    ram = measured_bytes(hardware.get('ram_bytes'))
    vram = measured_bytes(hardware.get('vram_bytes'))
    model_bytes = measured_bytes(model_bytes)
    unified = int(bool(hardware.get('unified_memory')))
    limit = context_limit if type(context_limit) is int and 0 < context_limit < 2**63 else 0
    floor = min(limit, 8192) if limit else 8192
    minimum = inference_rule('memory_needed', model_bytes, floor)
    total_budget = inference_rule('memory_budget', ram, vram, unified, minimum)
    slot = inference_rule('placement_for_context', ram, vram, unified, model_bytes, floor)
    placement = ('unknown', 'cpu', 'split', 'gpu', 'too_large')[slot]
    chosen = inference_rule('plan_context', model_bytes, total_budget, slot, configured_ctx, limit,
                            {'low': 0, 'max': 2}.get(effort, 1))
    if placement == 'unknown':
        notes.append('Memory or model size is unknown, so the context size stays as set.'
                     if chosen == configured_ctx else 'The model limit reduces the saved context size.')
        return Plan(chosen, placement, options, tuple(notes), model_bytes)
    label = f'{chosen // 1024}K' if chosen % 1024 == 0 else f'{chosen:,} tokens'
    if placement == 'too_large':
        notes.append(f'This model needs about {minimum / GIB:.0f} GB for the {label} '
                     f'context; about {total_budget / GIB:.0f} GB is usable here. It may not load, or will be very slow. '
                     'A smaller model is the reliable choice.')
        return Plan(chosen, 'too_large', options, tuple(notes), model_bytes)

    where = {'gpu': 'It fits on the graphics card', 'split': 'It is shared between the graphics card and main memory',
             'cpu': 'It runs on the processor'}[placement]
    notes.append(f'{where}. Context {label} is the largest size estimated to fit in memory'
                 + (' at this Effort level.' if chosen < 65536 and effort != 'max' else '.'))
    if placement != 'gpu':
        notes.append('Replies will be slower than on a larger graphics card; the app waits for them instead of timing out.')
    return Plan(chosen, placement, options, tuple(notes), model_bytes)


def api_context(base_url, configured_ctx, *, effort='high', self_hosted=False):
    """Context the app may plan for with an API model.

    The saved context size is a local-memory setting. Hosted first-party models
    accept far more, so a conversation should not be trimmed to 8K for them.
    Other endpoints, free tiers and self-hosted servers keep the saved size.
    """
    configured_ctx = configured_ctx if configured_ctx in CONTEXT_CHOICES else 8192
    if self_hosted or effort == 'low' or (base_url or '').rstrip('/') not in _LARGE_CONTEXT_HOSTS:
        return configured_ctx
    return max(configured_ctx, 32768 if effort == 'max' else 16384)


def server_environment(hardware, existing=None):
    """Environment for an Ollama server the app starts itself. Never overrides the user's own values.

    Flash attention and an 8-bit context cache roughly halve the memory a
    context needs, which is what lets a larger context fit on a small card.
    """
    existing = existing if existing is not None else {}
    wanted = {'OLLAMA_FLASH_ATTENTION': '1', 'OLLAMA_KV_CACHE_TYPE': 'q8_0'}
    if not hardware or not (hardware.get('vram_bytes') or hardware.get('unified_memory')):
        return {}
    return {name: value for name, value in wanted.items() if not existing.get(name)}


def memory_check(model_bytes, hardware, *, label='This model'):
    """A plain warning when a model is unlikely to load on this computer, or ''."""
    hardware = hardware or {}
    ram = measured_bytes(hardware.get('ram_bytes'))
    vram = measured_bytes(hardware.get('vram_bytes'))
    model_bytes = measured_bytes(model_bytes)
    needed = inference_rule('download_warning', model_bytes, ram, vram, int(bool(hardware.get('unified_memory'))))
    if needed <= 0:
        return ''
    return (f'{label} is {model_bytes / GIB:.1f} GB and needs about {needed / GIB:.0f} GB of free memory. This computer has '
            f'{ram / GIB:.0f} GB of memory' + (f' and {vram / GIB:.0f} GB of graphics memory' if vram >= GIB else '')
            + ', so it is likely to load very slowly or not at all. A smaller model will work better here.')


def suggest_models(hardware):
    """Models from the app's list estimated to load on this computer, in list order.

    With unknown hardware every model is listed; the user decides.
    """
    if not (hardware or {}).get('ram_bytes'):
        return list(LOCAL_MODELS)
    return [item for item in LOCAL_MODELS
            if plan(hardware, model=item['id'], model_bytes=item['bytes'], effort='low').placement != 'too_large']


# Sizes are the published download sizes. "needs" is a plain guide, not a guarantee.
LOCAL_MODELS = (
    {'id': 'qwen3.5:4b', 'title': 'Qwen 3.5 4B', 'bytes': int(3.4 * GIB),
     'description': 'Small, quick and good with tools. Fits a 6 GB graphics card with room for a long context.'},
    {'id': 'hf.co/shafire/Zero-Gemma4-E4B-OpenZero-GGUF', 'title': 'OpenZero Gemma 4 E4B', 'bytes': int(5.46 * GIB),
     'description': 'The OpenZero tune of Gemma 4 E4B. Fits a 6 GB graphics card with a short context, or runs shared with memory.'},
    {'id': 'qwen3.5:9b', 'title': 'Qwen 3.5 9B', 'bytes': int(6.6 * GIB),
     'description': 'Stronger reasoning and code. Shared between a 6 GB card and main memory, or fits an 8 GB card.'},
    {'id': 'qwen3.8:27b', 'title': 'Qwen 3.8 27B', 'bytes': 18 * GIB,
     'description': 'The most capable of these. Needs about 24 GB of memory in total; slow but usable on a small card with enough RAM.'},
)
