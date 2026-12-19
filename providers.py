"""User-owned, OpenAI-compatible provider profiles without stored API keys."""
from __future__ import annotations

import json
import os
import re
import hashlib
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import urlsplit
from model_library import MUSE_Q_MODELS, NATIVE_QWEN_MODELS, QWEN4_MODEL


PROVIDER_KEY_HOSTS = {
    'TALKTOAI_ASTRA_API_KEY': 'api.openai.com',
    'OPENAI_API_KEY': 'api.openai.com',
    'GROQ_API_KEY': 'api.groq.com',
    'OPENROUTER_API_KEY': 'openrouter.ai',
    'MODEL_API_KEY': 'api.meta.ai',
    'GEMINI_API_KEY': 'generativelanguage.googleapis.com',
    'CEREBRAS_API_KEY': 'api.cerebras.ai',
    'DEEPSEEK_API_KEY': 'api.deepseek.com',
    'MISTRAL_API_KEY': 'api.mistral.ai',
    'XAI_API_KEY': 'api.x.ai',
    'ANTHROPIC_API_KEY': 'api.anthropic.com',
}
RESPONSES_URLS = {'https://api.openai.com/v1', 'https://api.x.ai/v1'}
ANTHROPIC_URL = 'https://api.anthropic.com/v1'
# The Messages API version the app speaks. Sampling parameters are not sent with it.
ANTHROPIC_VERSION = '2026-10-21'
EFFORT_URLS = RESPONSES_URLS | {ANTHROPIC_URL}
ASTRA_MODEL = 'gpt-6.3-astra'
OPENAI_MODELS = (ASTRA_MODEL, 'gpt-6.2-sol', 'gpt-6.2-astra')


def supports_max(url, model):
    return url == ANTHROPIC_URL or (url == 'https://api.openai.com/v1' and
        re.fullmatch(r'gpt-6\.3-astra(?:-\d{4}-\d{2}-\d{2})?', model) is not None)
API_MODES = ('auto', 'responses', 'chat_completions')
REASONING_EFFORTS = ('', 'low', 'medium', 'high', 'xhigh', 'max')
_EFFORT_ORDER = ('low', 'medium', 'high', 'xhigh', 'max')


class ProviderProfile:
    def __init__(self, label: str, base_url: str, model: str, api_key_env: str = "", kind='compatible', engine='groq', max_output_tokens=2048, fallback_enabled=False, cost_tier="unknown", priority=100, supports_vision=False, free_only=False, api_mode='auto', reasoning_effort=''):
        if kind != 'compatible':raise ValueError('Unknown provider kind')
        self.kind=kind;self.engine=engine
        self.fallback_enabled = fallback_enabled is True
        if cost_tier not in {"unknown", "free", "self_hosted", "paid"}:raise ValueError("Unknown provider cost tier")
        self.cost_tier=cost_tier
        self.free_only=free_only is True
        self.supports_vision=supports_vision is True
        self.priority=max(0,min(1000,int(priority)))
        self.label = str(label or "Provider").strip()[:80]
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.model = str(model or "").strip()[:200]
        self.api_key_env = str(api_key_env or "").strip()[:80]
        parsed = urlsplit(self.base_url)
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('Provider URL must not contain credentials, query parameters or fragments.')
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Provider URL must be an http:// or https:// OpenAI-compatible endpoint.")
        if parsed.port == 0:
            raise ValueError('Provider URL must use a valid port.')
        if not self.model:
            raise ValueError("Provider model cannot be empty.")
        if self.api_key_env and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',self.api_key_env):
            raise ValueError("API key reference must be an environment variable name, not a key value.")
        self.max_output_tokens=int(max_output_tokens)
        if not 256<=self.max_output_tokens<=32768:raise ValueError('Output-token limit must be between 256 and 32768.')
        if parsed.hostname=='api.openai.com' and self.base_url!='https://api.openai.com/v1':
            raise ValueError('Use https://api.openai.com/v1 for the direct OpenAI API.')
        if parsed.hostname=='api.groq.com' and self.base_url!='https://api.groq.com/openai/v1':
            raise ValueError('Use https://api.groq.com/openai/v1 for the direct Groq API.')
        if parsed.hostname=='api.meta.ai' and self.base_url!='https://api.meta.ai/v1':
            raise ValueError('Use https://api.meta.ai/v1 for the direct Meta Model API.')
        if parsed.hostname=='openrouter.ai' and self.base_url!='https://openrouter.ai/api/v1':
            raise ValueError('Use https://openrouter.ai/api/v1 for the OpenRouter API.')
        if parsed.hostname=='api.anthropic.com' and self.base_url!=ANTHROPIC_URL:
            raise ValueError('Use https://api.anthropic.com/v1 for the Claude API.')
        if api_mode not in API_MODES or reasoning_effort not in REASONING_EFFORTS:
            raise ValueError('Unknown API protocol or reasoning effort.')
        if self.base_url not in RESPONSES_URLS and api_mode == 'responses':
            raise ValueError('Responses and configurable reasoning effort are available for direct OpenAI and xAI endpoints.')
        if self.base_url not in EFFORT_URLS and reasoning_effort:
            raise ValueError('Responses and configurable reasoning effort are available for direct OpenAI and xAI endpoints, and effort for the Claude API.')
        if reasoning_effort == 'max' and not supports_max(self.base_url,self.model):
            raise ValueError('Max effort is a Claude API setting and is also available on GPT-6.3 Astra. Choose Extra high or lower here.')
        self.api_mode = api_mode
        self.reasoning_effort = reasoning_effort

    @property
    def is_openai(self):return self.kind=='compatible' and self.base_url=='https://api.openai.com/v1'

    @property
    def is_groq(self):return self.kind=='compatible' and self.base_url=='https://api.groq.com/openai/v1'

    @property
    def is_openrouter(self):return self.base_url=='https://openrouter.ai/api/v1'

    @property
    def is_meta(self):return self.base_url=='https://api.meta.ai/v1'

    @property
    def is_anthropic(self):return self.kind=='compatible' and self.base_url==ANTHROPIC_URL

    @property
    def uses_responses(self):
        if self.base_url not in RESPONSES_URLS:
            return False
        if self.api_mode != 'auto':
            return self.api_mode == 'responses'
        if self.base_url == 'https://api.x.ai/v1':
            return True
        return bool(re.match(r'^(?:gpt-(?:5|6)(?:[.-]|$)|o[134](?:-|$))', self.model))

    @property
    def zero_price_route(self):
        # Other providers' free account labels cannot enforce request pricing.
        host = urlsplit(self.base_url).hostname.rstrip('.')
        return (self.is_openrouter and self.cost_tier=='free' and is_free_model(self.model)) or (self.cost_tier=='self_hosted' and host not in PROVIDER_KEY_HOSTS.values())

    def as_dict(self):
        return {"label": self.label, "base_url": self.base_url, "model": self.model, "api_key_env": self.api_key_env, 'kind':self.kind,'engine':self.engine,'max_output_tokens':self.max_output_tokens,'fallback_enabled':self.fallback_enabled,'cost_tier':self.cost_tier,'priority':self.priority,'supports_vision':self.supports_vision,'free_only':self.free_only,'api_mode':self.api_mode,'reasoning_effort':self.reasoning_effort}


def load_profiles(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data,list):return []
    profiles=[]
    for x in data:
        if not isinstance(x,dict) or x.get('kind','compatible')!='compatible':continue
        try:
            profiles.append(ProviderProfile(x.get("label", ""), x["base_url"], x["model"], x.get("api_key_env", ""),x.get('kind','compatible'),x.get('engine','groq'),x.get('max_output_tokens',2048),x.get('fallback_enabled',False),x.get('cost_tier','unknown'),x.get('priority',100),x.get('supports_vision',False),x.get('free_only',False),x.get('api_mode','auto'),x.get('reasoning_effort','')))
        except (ValueError,KeyError,TypeError):continue
    return profiles


def save_profiles(path: Path, profiles):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([p.as_dict() for p in profiles], indent=2), encoding="utf-8")
    tmp.replace(path)


_SESSION_KEYS={}


def key_identity(profile):
    return hashlib.sha256((profile.base_url+'\0'+profile.api_key_env).encode()).hexdigest()


def key_namespace():
    from updates import is_store_package
    return 'TalkToAi Code Store provider' if is_store_package() else 'TalkToAi Code provider'


def key_path(profile):
    from platform_paths import state_dir
    from updates import is_store_package
    return state_dir(store=is_store_package())/'provider-keys'/(key_identity(profile)+'.dpapi')


def store_api_key(profile, key, remember=False):
    if not isinstance(key,str) or not key.strip() or len(key)>4096 or any(c.isspace() for c in key.strip()):
        raise ValueError('Enter a nonempty API key without whitespace.')
    key=key.strip()
    parsed=urlsplit(profile.base_url)
    if parsed.scheme!='https' and parsed.hostname not in ('localhost','127.0.0.1','::1'):
        raise ValueError('Use HTTPS before storing a key for a remote provider.')
    if remember:
        if os.name=='nt':
            import win32crypt
            encrypted=win32crypt.CryptProtectData(key.encode(),'TalkToAi Code provider',None,None,None,0)
            path=key_path(profile);path.parent.mkdir(parents=True,exist_ok=True)
            temporary=path.with_suffix('.tmp');temporary.write_bytes(encrypted);temporary.replace(path)
        else:
            import keyring
            _secure_keyring(keyring)
            keyring.set_password(key_namespace(),key_identity(profile),key)
    _SESSION_KEYS[key_identity(profile)]=key


def forget_api_key(profile):
    forget_session_api_key(profile)
    if os.name=='nt':key_path(profile).unlink(missing_ok=True)
    else:
        import keyring
        try:keyring.delete_password(key_namespace(),key_identity(profile))
        except keyring.errors.PasswordDeleteError:pass


def forget_session_api_key(profile):
    _SESSION_KEYS.pop(key_identity(profile), None)


def environment_key_allowed(profile):
    host = PROVIDER_KEY_HOSTS.get(profile.api_key_env.upper())
    endpoint = urlsplit(profile.base_url)
    return not host or (endpoint.hostname == host and endpoint.scheme == 'https' and endpoint.port in (None, 443))


def api_key(profile):
    env = os.environ.get(profile.api_key_env, '')
    key = _SESSION_KEYS.get(key_identity(profile), '')
    if not key and env:
        if not environment_key_allowed(profile):
            raise ValueError('This environment key belongs to a different API host. Paste a key for this endpoint or use its own environment variable.')
        key = env
    path=key_path(profile)
    if not key and os.name=='nt' and path.is_file():
        try:
            import win32crypt
            key=win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,0)[1].decode()
        except Exception:raise ValueError('Saved provider key could not be decrypted. Enter it again in API providers.') from None
    if not key and os.name!='nt':
        # A keyless local/self-hosted service does not require a desktop keyring.
        # Never read an insecure backend, or relax key storage for cloud profiles.
        keyless_allowed=(profile.cost_tier=='self_hosted' or
                         urlsplit(profile.base_url).hostname in {'localhost','127.0.0.1','::1'})
        try:
            import keyring
            _secure_keyring(keyring)
        except (ImportError,ValueError):
            if not keyless_allowed:
                raise ValueError('A secure system credential store is unavailable. Use session-only keys.') from None
        else:
            try:key=keyring.get_password(key_namespace(),key_identity(profile)) or ''
            except keyring.errors.KeyringError:key=''
    if profile.is_openai and not key:
        raise ValueError('OpenAI API key is missing. Enter one in API providers or set OPENAI_API_KEY, then restart the app.')
    if profile.is_groq and not key:
        raise ValueError('Groq API key is missing. Enter one in API providers or set GROQ_API_KEY, then restart the app.')
    if profile.is_meta and not key:
        raise ValueError('Meta Model API key is missing. Enter one in API providers or set MODEL_API_KEY, then restart the app.')
    if profile.is_anthropic and not key:
        raise ValueError('Claude API key is missing. Enter one in API providers or set ANTHROPIC_API_KEY, then restart the app.')
    if profile.is_openrouter and not key:
        raise ValueError('OpenRouter API key is missing. Enter one in API providers or set OPENROUTER_API_KEY, then restart the app.')
    if not key and urlsplit(profile.base_url).hostname in PROVIDER_KEY_HOSTS.values():
        raise ValueError('Provider API key is missing. Enter one in API providers or set the configured environment variable.')
    if key and urlsplit(profile.base_url).scheme!='https' and urlsplit(profile.base_url).hostname not in ('localhost','127.0.0.1','::1'):
        raise ValueError('API keys require HTTPS for remote providers.')
    if key and any(c.isspace() for c in key):
        raise ValueError('API keys must not contain whitespace. Check the saved key or environment variable.')
    return key


def http_error(status, code=None, parameter=None):
    invalid = 'Check the selected model and API protocol in your private API vault.'
    advice={400:invalid,401:'Check your API key.',402:'Provider quota or billing limit reached.',403:'Check account/model access.',404:'Check the endpoint and model name.',422:invalid,429:'Check provider quota, billing or rate limits.'}
    if code == 'insufficient_quota':
        advice[429] = 'Check API credits and billing limits.'
    elif code == 'context_length_exceeded':
        advice[400] = advice[413] = advice[422] = 'The conversation exceeds the model’s context window. Shorten the message or start a new chat.'
    elif code in ('model_not_found', 'unsupported_model'):
        advice[400] = advice[404] = advice[422] = 'Fetch models in the API vault and select a model your API project can use.'
    elif code == 'tools_unsupported':
        advice[400] = advice[404] = advice[422] = 'This model cannot use function tools. Use Chat for ordinary questions. For computer or coding actions, select a model with tool support in the API vault.'
    elif code == 'invalid_function_parameters':
        advice[400] = advice[422] = 'The API rejected a function schema. Check that the selected model and endpoint accept OpenAI-compatible function tools.'
    elif parameter in {'temperature','stream_options','parallel_tool_calls','max_tokens','max_completion_tokens','max_output_tokens','reasoning','reasoning_effort','stream','store'}:
        advice[400] = advice[422] = f'The selected API model rejected the {parameter} option. Check the model’s settings and API protocol in the vault.'
    return f'Provider HTTP {status}. '+advice.get(status,'Check provider availability and settings.')


def is_free_model(model):
    return model=='openrouter/free' or (model.endswith(':free') and not any(c.isspace() for c in model))


def validate_cost_policy(profile):
    """Enforce policy on the transport path, including profiles edited outside the UI."""
    if profile.is_openrouter and profile.cost_tier=='free' and not is_free_model(profile.model):
        raise ValueError('Choose openrouter/free or an OpenRouter model ID ending :free for a free profile.')
    if profile.free_only and not profile.zero_price_route:
        raise ValueError('Free-only routing requires an OpenRouter free model or your self-hosted endpoint. Other account tiers cannot enforce zero API pricing.')


def list_models(profile, *, check_key=None):
    """Metadata only. No inference, workspace content, or redirect with credentials."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    key=api_key(profile) if check_key is None else check_key
    headers={'Authorization':'Bearer '+key} if key else {}
    base = profile.base_url.removesuffix('/chat/completions')
    if base == 'https://api.mistral.ai/openai/v1':
        base = 'https://api.mistral.ai/v1'
    listing = base+'/models'
    if profile.is_anthropic:
        headers={'x-api-key':key,'anthropic-version':ANTHROPIC_VERSION}
        listing += '?limit=1000'
    request=urllib.request.Request(listing,headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect).open(request,timeout=12) as response:
            raw=response.read(2_000_001)
        if len(raw)>2_000_000:raise ValueError('Model listing exceeds the response limit.')
        data=json.loads(raw)
        models_data = data.get('data') if isinstance(data, dict) else data if base == 'https://api.mistral.ai/v1' else None
        if not isinstance(models_data, list):
            raise ValueError('The provider did not return an OpenAI-compatible model list.')
        models={m['id'] for m in models_data if isinstance(m,dict) and isinstance(m.get('id'),str)}
        if profile.is_openrouter and (profile.cost_tier=='free' or profile.free_only):
            models={model for model in models if is_free_model(model)}
            models.add('openrouter/free')
        return sorted(models)
    except urllib.error.HTTPError as exc:raise RuntimeError(http_error(exc.code)) from None


def request_effort(profile, options=None):
    """The reasoning effort for one request, or '' to leave the provider's default.

    A setting saved on the profile wins over the app's Effort level. The one
    exception is a ceiling the app sets after a reply ran out of output while
    reasoning: that request may only use less effort, never more.
    """
    if profile.base_url not in EFFORT_URLS:
        return ''
    options = options if isinstance(options, dict) else {}
    hint = options.get('reasoning_effort')
    ceiling = options.get('reasoning_ceiling')
    effort = profile.reasoning_effort or (hint if hint in _EFFORT_ORDER else '')
    if ceiling in _EFFORT_ORDER and (not effort or _EFFORT_ORDER.index(effort) > _EFFORT_ORDER.index(ceiling)):
        effort = ceiling
    if effort == 'max' and not supports_max(profile.base_url,profile.model):
        effort = 'xhigh'
    return effort


def configure_request(profile, request, options):
    """Keep compatible endpoints unchanged; use current first-party parameters."""
    validate_cost_policy(profile)
    if profile.is_openrouter and profile.cost_tier=='free':
        # Do not allow caller-supplied model fallbacks or paid plugins to widen
        # a free request. OpenRouter enforces these endpoint price ceilings.
        request.pop('models',None);request.pop('plugins',None);request.pop('route',None)
        request['model']=profile.model
        request['provider']={'max_price':{'prompt':0,'completion':0,'request':0,'image':0},'require_parameters':True}
    if profile.is_openai:
        request['max_completion_tokens']=profile.max_output_tokens
        request['store']=False
        request['stream_options']={'include_usage':True}
        effort = request_effort(profile, options)
        if effort:
            request['reasoning_effort'] = effort
        # Leave sampling defaults alone: some reasoning models reject temperature.
    elif profile.engine == 'llama.cpp' and profile.model in NATIVE_QWEN_MODELS and urlsplit(profile.base_url).hostname == '127.0.0.1':
        # Glimmer has a medium level and no off level. Keep Qwen4's own vocabulary.
        if profile.model in MUSE_Q_MODELS:
            aliases = {'off': 'low', 'minimal': 'low', 'max': 'xhigh'}
            levels = ('low', 'medium', 'high', 'xhigh')
            default_effort = 'low'
        else:
            aliases = {'minimal': 'low', 'medium': 'low', 'max': 'xhigh'}
            levels = ('off', 'low', 'high', 'xhigh')
            default_effort = 'high'
        effort = options.get('reasoning_effort', default_effort)
        effort = aliases.get(effort, effort)
        if effort not in levels:
            effort = default_effort
        ceiling = aliases.get(options.get('reasoning_ceiling'), options.get('reasoning_ceiling'))
        if ceiling in levels and levels.index(effort) > levels.index(ceiling):
            effort = ceiling
        request['chat_template_kwargs'] = {'reasoning_effort': effort}
        if effort == 'off':
            request['chat_template_kwargs']['enable_thinking'] = False
        limit = options.get('num_predict')
        request['max_tokens'] = min(profile.max_output_tokens, limit) if type(limit) is int and limit > 0 else profile.max_output_tokens
        request['temperature'] = options.get('temperature', .7 if effort == 'off' else 1.0)
        request['top_p'] = .8 if effort == 'off' else .95
        request['top_k'] = 20
        request['min_p'] = 0.0
        request['stream_options'] = {'include_usage': True}
        request['return_progress'] = True
        request['sse_ping_interval'] = 10
        schema = request.pop('format', None)
        if isinstance(schema, dict):
            request['response_format'] = {
                'type':'json_schema',
                'json_schema':{'name':'project_draft', 'schema':schema},
            }
            if options.get('native_file_draft') is True and effort != 'off':
                # llama.cpp counts reasoning and the complete file against one
                # max_tokens limit. Leave room for geometry or code at every
                # effort level, while allowing heavier drafts more planning.
                divisor = {'low':8, 'high':4, 'xhigh':3}[effort]
                request['reasoning_budget_tokens'] = request['max_tokens'] // divisor
        elif schema == 'json':
            request['response_format'] = {'type':'json_object'}
    elif profile.is_groq:
        request['max_completion_tokens']=profile.max_output_tokens
        request['temperature']=options.get('temperature',.1)
    else:
        request['max_tokens']=profile.max_output_tokens
        request['temperature']=options.get('temperature',.1)
        if profile.base_url == 'https://api.x.ai/v1' and request_effort(profile, options):
            request['reasoning_effort'] = request_effort(profile, options)
        if urlsplit(profile.base_url).hostname == 'api.deepseek.com' and profile.model.startswith(('deepseek-flash','deepseek-v4-','deepseek-chat')):
            request['thinking'] = {'type': 'disabled'}
    return request


def _secure_keyring(keyring):
    """Refuse plaintext/null keyring backends; never fall back to a file of keys."""
    backend=keyring.get_keyring()
    name=type(backend).__module__+'.'+type(backend).__name__
    if any(marker in name.lower() for marker in ('plaintext','null','fail')):
        raise ValueError('A secure system credential store is unavailable. Use session-only keys.')
    # Chained backends may include insecure file stores, even with a positive priority.
    children=getattr(backend,'backends',())
    if any(any(marker in (type(child).__module__+'.'+type(child).__name__).lower() for marker in ('plaintext','null','fail')) for child in children):
        raise ValueError('Configure a secure system keyring or use session-only keys.')

def vault_status(profile):
    """Report secret location only, without retrieving or returning any key."""
    if key_identity(profile) in _SESSION_KEYS:return 'Session key available'
    if profile.api_key_env and os.environ.get(profile.api_key_env):
        return 'Environment key available' if environment_key_allowed(profile) else 'Environment key belongs to a different API host'
    if os.name=='nt' and key_path(profile).is_file():return 'Encrypted system key saved'
    return 'System keyring or no saved key' if os.name!='nt' else 'No saved key'


def key_ready(profile):
    """Boolean readiness; does not return secrets or transmit requests."""
    if profile.cost_tier=='self_hosted':return True
    try:return bool(api_key(profile)) or urlsplit(profile.base_url).hostname in {'localhost','127.0.0.1','::1'}
    except (ValueError,ImportError):return False
