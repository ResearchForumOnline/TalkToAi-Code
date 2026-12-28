"""Produce and register scene files from an already normalized design."""
import io
import json
import re
import uuid
from pathlib import Path

import scene_kit
from workspace_outputs import register_output


def saved_scene_locations(tools, brief, history, artifacts=()):
    """Resolve the last delivery in this project. Older receipts only listed their primary file."""
    record = next((m for m in reversed(history) if m.get('role') == 'assistant'
                   and isinstance(m.get('scene_delivery'), dict)
                   and m['scene_delivery'].get('brief') == brief
                   and m['scene_delivery'].get('project') == str(tools.root)), None)
    if not record:
        return 'There is no saved scene receipt for this request in the selected project.'
    receipt = record['scene_delivery']
    files = list(receipt.get('files') or [receipt])
    if 'files' not in receipt:
        # Match legacy companion files against both the controller's delivery and Evidence.
        for item in artifacts:
            if not isinstance(item, dict) or not isinstance(item.get('artifact'), str):
                continue
            path = Path(item['artifact'])
            if path.parent == tools.root and f'**{path.name}**' in record.get('content', ''):
                files.append({'name': path.name, 'sha256': item.get('sha256')})
    seen, lines = set(), []
    for file in files:
        name = file.get('name') if isinstance(file, dict) else None
        if not isinstance(name, str) or Path(name).name != name or name in seen:
            continue
        seen.add(name)
        try:
            actual = json.loads(register_output(tools, name))
        except (OSError, ValueError):
            lines.append(f'{name} (unavailable in the recorded project)')
            continue
        label = '' if actual['sha256'] == file.get('sha256') else ' (changed since the scene was saved)'
        lines.append(actual['artifact'] + label)
    fence = chr(96) * max(3, 1 + max((len(m[0]) for line in lines for m in re.finditer(r'\x60+', line)), default=0))
    return 'Last saved scene files\n\n' + fence + 'text\n' + '\n'.join(lines) + '\n' + fence


def requests_local_generator(brief):
    if scene_kit.agent_zero_request(brief) and not re.search(
            r'\b(?:using|use|with)\s+(?:the |my |a |an )?(?:llm|api|selected model|local model)\b', brief, re.I):
        return True
    return bool(re.search(r"\b(?:offline|without (?:an? |the )?(?:llm|model|api)|no (?:llm|model|api)|built[- ]in generator)\b", brief, re.I))


def local_design(brief):
    """Only draw into the selected project, and only for a supported subject."""
    if re.search(r'(?:[A-Za-z]:[\\/]|(?:^|\s)(?:~/|/\w+)|\b(?:desktop|downloads|documents|google drive|onedrive|dropbox)\b)', brief, re.I):
        return None
    return scene_kit.template_scene(brief)[1]


def build_scene_files(tools, design, blender, emit, *, base_scene=None):
    """Return the files, evidence and any Blender failure after checking the actual output."""
    if tools.cancel.is_set():
        raise InterruptedError('Task stopped.')
    stem = 'scene-' + uuid.uuid4().hex[:8]
    files = []
    blender_problem = ''
    if blender:
        emit('status', 'Building the scene in Blender…')
        try:
            if base_scene is None:
                blend = tools.build_blender_scene(blender, scene_kit.to_blender_script(design), timeout=300)
            else:
                source = scene_kit.to_blender_script(design, base_name=base_scene.name)
                blend = tools.build_blender_scene(blender, source, timeout=300, base_scene=base_scene)
        except InterruptedError:
            raise
        except (ValueError, OSError, RuntimeError) as exc:
            if base_scene is not None:
                raise
            blender_problem = str(exc)[:600]
            emit('status', 'Blender could not build the generated scene. Saving it as a GLB instead…')
        else:
            files.append((blend.name, 'file', 'Blender scene'))
            script = blend.with_suffix('.py')
            if script.is_file():
                files.append((script.name, 'file', 'Script that rebuilds the scene'))
            verified = 'Blender saved and reopened the scene and checked that it contains geometry.'
    if not files:
        model = tools.write_generated(stem + '.glb', scene_kit.to_glb(design))
        checked = scene_kit.check_glb(model.read_bytes())
        files.append((model.name, 'file', '3D scene (GLB)'))
        verified = (f"The GLB was written and read back: {checked['objects']} objects, "
                    f"{checked['triangles']} triangles, {checked['materials']} materials.")
        note = 'This page contains the geometry. You can view it offline.'
        viewer = tools.write_generated(stem + '-viewer.html', scene_kit.to_viewer_html(design, note).encode('utf-8'))
        files.append((viewer.name, 'viewer', 'Interactive 3D viewer'))
    if tools.cancel.is_set():
        raise InterruptedError('Task stopped.')
    try:
        if base_scene is None:
            picture = io.BytesIO()
            scene_kit.render_preview(design).save(picture, format='PNG', optimize=True)
            preview = tools.write_generated(stem + '-preview.png', picture.getvalue())
            files.append((preview.name, 'image', 'Preview picture'))
    except InterruptedError:
        raise
    except (ImportError, OSError, ValueError) as exc:
        emit('status', 'Preview picture skipped: ' + str(exc)[:120])
    evidence = {'status': 'passed', 'summary': verified, 'files': []}
    for name, kind, title in files:
        artifact = json.loads(register_output(tools, name, title))
        evidence['files'].append({'name': name, 'sha256': artifact['sha256']})
        if name == files[0][0]:
            evidence['primary_output'] = {'name': name, 'sha256': artifact['sha256']}
        artifact['type'] = kind
        if kind == 'viewer':
            artifact['auto_open'] = True
        emit('artifact', artifact)
    return files, evidence, blender_problem
