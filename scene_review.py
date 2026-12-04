"""Observable checks for structured scene drafts, before any project file is written."""
import re
import json

from scene_kit import MAX_SOURCE_OBJECTS, SCENE_FORMAT
from file_draft import read_json_object


_PART = SCENE_FORMAT['properties']['objects']['items']
CONTINUATION_FORMAT = {'type': 'object', 'properties': {
    'objects': {'type': 'array', 'maxItems': 12, 'items': _PART}},
    'required': ['objects'], 'additionalProperties': False}
REVISION_FORMAT = {'type': 'object', 'properties': {
    'updates': {'type': 'array', 'maxItems': 24, 'items': {'type': 'object',
        'properties': {'index': {'type': 'integer'}, **_PART['properties']}, 'required': ['index']}},
    'add': {'type': 'array', 'maxItems': 16, 'items': _PART},
    'remove': {'type': 'array', 'maxItems': 16, 'items': {'type': 'integer'}},
}, 'required': ['updates', 'add', 'remove']}


def read_scene_draft(text, cut_off):
    """Keep complete JSON records when a model reaches its output limit inside the objects array."""
    try:
        return read_json_object(text), False
    except ValueError:
        if not cut_off:
            raise
    decoder = json.JSONDecoder()
    spaces = re.compile(r'\s*')

    def expect(token, pos):
        pos = spaces.match(text, pos).end()
        if text[pos:pos + 1] != token:
            raise ValueError('The interrupted scene has no usable list of complete objects.')
        return spaces.match(text, pos + 1).end()

    start = text.find('{')
    if start < 0:
        raise ValueError('The model reached its output limit before writing scene data.')
    cursor = expect('{', start)
    header = {}
    while True:
        key, cursor = decoder.raw_decode(text, cursor)
        if not isinstance(key, str) or key in header:
            raise ValueError('Invalid or repeated scene property.')
        cursor = expect(':', cursor)
        if key == 'objects':
            break
        header[key], cursor = decoder.raw_decode(text, cursor)
        cursor = expect(',', cursor)
    cursor = expect('[', cursor)
    parts = []
    while text[cursor:cursor + 1] == '{':
        try:
            part, cursor = decoder.raw_decode(text, cursor)
        except json.JSONDecodeError:
            break
        if not isinstance(part, dict) or not all(key in part for key in _PART['required']):
            raise ValueError('A complete scene part is missing its name, shape, position or colour.')
        parts.append(part)
        if len(parts) > MAX_SOURCE_OBJECTS:
            raise ValueError('The interrupted scene has too many parts.')
        cursor = spaces.match(text, cursor).end()
        if cursor == len(text) or text[cursor] == ']':
            break
        cursor = expect(',', cursor)
    if not parts:
        raise ValueError('The model reached its output limit before finishing a single scene part.')
    return dict(header, objects=parts), True


def continuation_prompt(raw, brief):
    locations = [[part['name'], part['at']] for part in raw['objects']]
    return ('The previous reply reached its output limit. The app has kept these completed parts '
            '[name, position]: ' + json.dumps(locations, ensure_ascii=False, separators=(',', ':'))
            + '\nContinue the original design: ' + brief
            + '\nUse the conversation for earlier design details. Supply only missing landmarks, geometry '
            'or finishing details in one compact {"objects":[...]} reply. Keep the same positions, units '
            'and up axis (' + str(raw.get('up_axis') or 'as before') + '). Use repeat, ring or scatter for groups. '
            'An empty list finishes a design that already has everything requested.')


def append_scene_parts(raw, patch):
    additions = patch.get('objects')
    if not isinstance(additions, list) or len(additions) > CONTINUATION_FORMAT['properties']['objects']['maxItems']:
        raise ValueError('The continuation must contain a short list of additional scene parts.')
    parts = list(raw['objects'])
    for part in additions:
        if not isinstance(part, dict) or not all(key in part for key in _PART['required']):
            raise ValueError('A continued scene part is missing required fields.')
        if part not in parts:
            parts.append(part)
    return dict(raw, objects=parts)


def revision_prompt(raw, report, brief):
    # Each compact row retains its actual list index even when context space is tight.
    rows = []
    for index, part in enumerate(raw['objects']):
        rows.append([index, str(part.get('name', part['shape']))[:48], part['shape'], part.get('at'),
                     part.get('color'), part.get('metallic', 0)])
    return (f'Original request: {brief}\nThe first scene is saved in memory. Fix only these observed issues:\n'
            + '\n'.join(report['issues'].values()) + '\nExisting parts [index,name,shape,position,color,metallic]:\n'
            + json.dumps(rows, ensure_ascii=False, separators=(',', ':')) +
            '\nReturn one JSON patch with updates, add and remove arrays. Each update contains index and just the '
            'changed fields. Add full named shapes. Remove by original index. Use empty arrays when appropriate.')


def revise_scene(raw, patch):
    if not isinstance(patch, dict):
        raise ValueError('Expected a scene revision object.')
    parts = [dict(obj) for obj in raw['objects']]
    seen = set()
    def index_at(value):
        if type(value) is not int or not 0 <= value < len(parts) or value in seen:
            raise ValueError('Invalid or repeated scene part index.')
        seen.add(value)
        return value
    for key, limit in (('updates', 24), ('add', 16), ('remove', 16)):
        if not isinstance(patch.get(key), list) or len(patch[key]) > limit:
            raise ValueError('Invalid scene revision list.')
    for edit in patch['updates']:
        if not isinstance(edit, dict) or any(k not in _PART['properties'] and k != 'index' for k in edit):
            raise ValueError('Invalid scene part update.')
        index = index_at(edit.get('index'))
        parts[index].update({k: v for k, v in edit.items() if k != 'index'})
    remove = {index_at(value) for value in patch['remove']}
    parts = [part for i, part in enumerate(parts) if i not in remove] + patch['add']
    if not 1 <= len(parts) <= MAX_SOURCE_OBJECTS:
        raise ValueError('The revised scene has an unsupported number of parts.')
    return dict(raw, objects=parts)


def wants_detail(brief):
    return bool(re.search(r"\b(?:high[- ](?:detail(?:ed)?|quality)|detailed|intricate|"
                          r"more detail|(?:max(?:imum)?|extra) effort|try harder)\b", brief, re.I))


def review_scene(scene, brief):
    parts = [obj for obj in scene['objects'] if obj['shape'] != 'plane']
    names = list(dict.fromkeys(obj['name'] for obj in parts))
    labels = ' '.join(re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', name).replace('_', ' ') for name in names)
    issues = {}
    if wants_detail(brief):
        roles = {re.sub(r'[\d\W_]+', ' ', name.casefold()).strip() for name in names
                 if not re.fullmatch(r'(?:box|sphere|cylinder|cone|torus|pyramid|crystal|gem)\s*\d*', name, re.I)}
        if len(roles) < 6:
            issues['detail'] = f'The detailed brief has {len(roles)} distinct named part groups. Design structural parts and smaller details with different silhouettes.'
    geometry = {(obj['shape'], str(obj['params']), tuple(obj['at']), tuple(obj['rotate']),
                 tuple(obj['scale']), str(obj.get('array'))) for obj in parts}
    if len(parts) >= 3 and (len(parts) - len(geometry)) * 3 >= len(parts):
        issues['overlap'] = 'Several parts occupy exactly the same geometry. Place or scale the intended layers separately.'
    if re.search(r'\b(?:gold(?:en)?|silver|chrome|metallic|polished metal)\b', brief, re.I):
        gold = bool(re.search(r'\bgold(?:en)?\b', brief, re.I))
        def matches_metal(obj):
            material = scene['materials'][obj['material']]
            r, g, b = material['color']
            return material['metallic'] >= .55 and (not gold or r >= g > b and r - b > .15)
        if not any(matches_metal(obj) for obj in parts):
            issues['metal'] = 'Give the requested metal parts a metallic material above 0.55 and a matching base color. Color alone leaves them looking like painted plastic.'
    if re.search(r'\b(?:jungle|forest|woodland|rainforest)\b', brief, re.I) and not re.search(
            r'\b(?:trees?|trunks?|leaves|leaf|palms?|ferns?|canop\w*|vines?|foliage|bamboo|mangroves?)\b', labels, re.I):
        issues['setting'] = 'The forest setting has no identifiable vegetation parts. Add named trees, leaves, vines or canopy around the subject.'
    eye, aim = scene['camera']['at'], scene['camera']['look_at']
    forward = [b-a for a, b in zip(eye, aim)]
    if sum(x*x for x in forward) < .0001 or (parts and all(
            sum((x-e)*d for x, e, d in zip(obj['at'], eye, forward)) <= 0 for obj in parts)):
        issues['camera'] = 'Aim the camera toward the subject from a distinct position, or omit the camera to frame it automatically.'
    return {'issues': issues, 'parts': names[:24], 'authored_groups': len(parts), 'materials': len(scene['materials'])}


def prefer_revision(first, second):
    """Accept a repair only when it removes a measured issue without introducing another."""
    return set(second['issues']) < set(first['issues'])


def scene_sampling(model, thinking):
    """Model-card settings for these local model families, used only for scene data."""
    tag = model.lower()
    if not (re.search(r'\bqwen3[.-]6(?:[-:]|$)', tag) or 'ternary-bonsai' in tag):
        return {}
    return {'temperature': (.6 if 'qwen' in tag else 1.) if thinking else .7,
            'top_p': .95 if thinking else .8, 'top_k': 20, 'min_p': 0.,
            'presence_penalty': 0. if thinking else 1.5, 'repeat_penalty': 1.}
