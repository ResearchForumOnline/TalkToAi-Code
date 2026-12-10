"""Provenance of the nodes connected to a saved ComfyUI output."""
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
    info = record.get('provenance') or image_provenance(path)
    renderer = 'Local ComfyUI' if record.get('backend') == 'local-comfyui' or info else 'Local media'
    models = info.get('models') or []
    caption = renderer + ' · ' + (' + '.join(models) if models else 'Model not recorded')
    details = [caption]
    if info:
        details.append(f"Source: {info['source']}")
        if info.get('seeds'):
            details.append('Seed: ' + ', '.join(map(str, info['seeds'])))
        details.append('Workflow SHA-256: ' + info['workflow_sha256'])
    if record.get('prompt_id'):
        details.append('ComfyUI job: ' + str(record['prompt_id']))
    return caption, '\n'.join(details)
