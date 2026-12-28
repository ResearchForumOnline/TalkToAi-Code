"""Media credits for local 3D portraits and submitted ComfyUI workflows."""
import hashlib
import json
from pathlib import Path


def workflow_provenance(graph, output, *, source='submitted workflow'):
    if not isinstance(graph, dict) or len(graph) > 2048 or output not in graph:
        return {}
    models, seeds, seen, pending = [], [], set(), [output]
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        node = graph.get(key)
        if not isinstance(node, dict) or not isinstance(node.get('inputs'), dict):
            continue
        for name, value in node['inputs'].items():
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str) and value[0] in graph:
                pending.append(value[0])
            elif name in ('ckpt_name', 'unet_name', 'diffusion_model_name', 'lora_name') and isinstance(value, str):
                filename = value.replace('\\', '/').rsplit('/', 1)[-1]
                if filename and filename.isprintable() and len(filename) <= 200 and filename not in models:
                    models.append(filename)
            elif name in ('seed', 'noise_seed') and type(value) is int and 0 <= value < 2**64 and value not in seeds:
                seeds.append(value)
    encoded = json.dumps(graph, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return {'models': models[:12], 'seeds': seeds[:12], 'workflow_sha256': hashlib.sha256(encoded).hexdigest(),
            'source': source}


def image_provenance(path):
    if Path(path).suffix.lower() != '.png':
        return {}
    from PIL import Image
    try:
        with Image.open(path) as image:
            raw = image.info.get('prompt')
        if not isinstance(raw, str) or len(raw) > 1_000_000:
            return {}
        graph = json.loads(raw)
        if isinstance(graph, dict):
            outputs = [k for k, v in graph.items() if isinstance(v, dict) and v.get('class_type') == 'SaveImage']
            if len(outputs) == 1:
                return workflow_provenance(graph, outputs[0], source='embedded PNG workflow')
    except (OSError, ValueError, RecursionError, Image.DecompressionBombError):
        pass
    return {}


def provenance_caption(record, path):
    info = record.get('provenance')
    if record.get('backend') == 'local-agent-zero':
        caption = 'Agent Zero · Local 3D render'
        details = [caption, 'Rendered on the CPU from the built-in V14 portrait scene.']
        if isinstance(info, dict):
            if type(info.get('objects')) is int and type(info.get('triangles')) is int:
                details.append(f"{info['objects']} objects · {info['triangles']:,} triangles")
            if info.get('sha256'):
                details.append('PNG SHA-256: ' + str(info['sha256']))
        return caption, '\n'.join(details)
    if not isinstance(info, dict) or not info:
        info = image_provenance(path)
    renderer = 'Local ComfyUI' if record.get('backend') == 'local-comfyui' or info else 'Local media'
    models = [name for name in info.get('models', []) if isinstance(name, str)] if isinstance(info.get('models'), list) else []
    caption = renderer + ' · ' + (' + '.join(models) if models else 'Model not recorded')
    details = [caption]
    if info.get('source'):
        details.append('Source: ' + str(info['source']))
    if isinstance(info.get('seeds'), list) and info['seeds']:
        details.append('Seed: ' + ', '.join(map(str, info['seeds'])))
    if info.get('workflow_sha256'):
        details.append('Workflow SHA-256: ' + str(info['workflow_sha256']))
    if record.get('prompt_id'):
        details.append('ComfyUI job: ' + str(record['prompt_id']))
    return caption, '\n'.join(details)
