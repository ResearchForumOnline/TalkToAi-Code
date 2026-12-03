"""Find and describe an existing project scene for a non-destructive Blender addition."""
import json
import re

from scene_kit import SCENE_FORMAT
from session_recall import recall


ADDITION_FORMAT = {**SCENE_FORMAT, 'properties': {**SCENE_FORMAT['properties'],
                   'objects': {**SCENE_FORMAT['properties']['objects'], 'minItems': 1}}}
_ADD = re.compile(r'\b(?:add|insert|introduce|place|include)\b', re.I)
_CHANGE = re.compile(r"\b(?:remove|replace|delete|recolou?r|resize|reposition|move|rotate|rescale|rename)\b", re.I)


def addition_source(tools, history, current):
    """A filename from this project's chat or a delivery receipt identifies the baseline."""
    previous = list(history)
    if previous and previous[-1].get('role') == 'user':
        previous.pop()
    decisions = recall(previous, current, limit=2400)
    if _CHANGE.search(current) or not _ADD.search(current + '\n' + decisions):
        return None
    candidates = {p.name.casefold(): p for p in tools.root.glob('*.blend')
                  if p.is_file() and not p.is_symlink() and p.resolve().parent == tools.root}
    if not candidates:
        return None

    def named(text):
        return [path for name, path in candidates.items()
                if re.search(r'(?<![\w/\\.-])' + re.escape(name) + r'(?![\w-])', text.casefold())]

    # Explicit current references take precedence over older project history.
    if '.blend' in current.casefold():
        found = named(current)
        return (found[0], decisions) if len(found) == 1 else None
    for item in reversed(previous):
        if item.get('_automation_nudge') or item.get('source') == 'app':
            continue
        if item.get('role') == 'assistant':
            receipt = item.get('scene_delivery') or {}
            if receipt.get('project') != str(tools.root):
                continue
            name = str(receipt.get('name', '')).casefold()
            if name in candidates:
                return candidates[name], decisions
        elif item.get('role') == 'user':
            text = item.get('typed_content', '' if item.get('document_refs') else item.get('content', ''))
            if isinstance(text, str) and '.blend' in text.casefold():
                found = named(text)
                return (found[0], decisions) if len(found) == 1 else None
    if len(candidates) == 1:
        return next(iter(candidates.values())), decisions
    return None


_READ_BOUNDS = '''
import bpy, json
from mathutils import Vector
bpy.ops.wm.open_mainfile(filepath=SOURCE, use_scripts=False)
rows = []
for obj in bpy.context.scene.objects:
    if obj.type not in ('MESH', 'CURVE', 'SURFACE', 'FONT', 'META'):
        continue
    box = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    low = [round(min(c[i] for c in box), 2) for i in range(3)]
    high = [round(max(c[i] for c in box), 2) for i in range(3)]
    rows.append([obj.name, low, high])
    if len(rows) >= 100:
        break
print('TALKTOAI_BOUNDS=' + json.dumps(rows, separators=(',', ':')))
'''


def addition_prompt(tools, blender, source, decisions, current):
    script = 'SOURCE = ' + repr(str(source)) + '\n' + _READ_BOUNDS
    result = tools._engine_command('Blender', blender, ['--background', '--factory-startup', '--disable-autoexec',
                                   '--python-exit-code', '1', '--python-expr', script], 90)
    bounds = next((line.partition('=')[2] for line in result.splitlines() if line.startswith('TALKTOAI_BOUNDS=')), None)
    if not result.startswith('Exit 0\n') or bounds is None:
        raise ValueError('Blender could not read the reference geometry in ' + source.name)
    rows = json.loads(bounds)
    # Repeated trees or tiles should not crowd every architectural anchor out of the prompt.
    seen, anchors = set(), []
    for name, low, high in rows:
        key = re.sub(r'[\s._-]*\d+\s*$', '', name.casefold())
        if key not in seen:
            anchors.append([name, low, high])
            seen.add(key)
    return ('Design only the requested NEW geometry. TalkToAi will add it to a copy of the existing Blender scene. '
            'Return a single JSON object with title, background, up_axis="Z", objects. Each object needs name, '
            'shape, color (hex) and at [x,y,z] in the existing world coordinates. Use box, pyramid, sphere, '
            'cylinder, cone, crystal, torus, arch or plane. Use size [width,depth,height] for boxes and pyramids, '
            'radius and height for cylinders or cones, and metallic and roughness from 0 to 1. Respect counts, '
            'symmetry, clearance and materials. Keep existing architecture, ground, lights and camera out of the additions. '
            'Use the actual bounds below. Rest freestanding additions on top of the surface at their location. '
            'For an addition in front of a building, allow for its full footprint beyond the front edge '
            'of the foundation so the new surface stays visible.\n'
            'Base file: ' + source.name + '\nExisting parts [name,min XYZ,max XYZ]: '
            + json.dumps(anchors[:48], ensure_ascii=False, separators=(',', ':'))
            + '\nEarlier user decisions, in chat order:\n' + decisions + '\nCurrent request:\n' + current)
