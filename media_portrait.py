"""A CPU studio portrait of the editable Agent Zero mesh, independent of ComfyUI."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import tempfile
from uuid import uuid4


_SIZE = (1024, 1280)


def _backdrop(size):
    """Soft pools of light and a contact shadow on a seamless studio floor."""
    from PIL import Image

    # Evaluate low-frequency light falloff on a small grid.
    image = Image.new('RGB', (192, 240))
    pixels = image.load()
    for j in range(image.height):
        y = (j + .5) / image.height
        for i in range(image.width):
            x = (i + .5) / image.width
            teal = math.exp(-10 * ((x-.74)**2 + 1.5*(y-.35)**2))
            violet = math.exp(-12 * ((x-.24)**2 + 1.1*(y-.43)**2))
            floor = math.exp(-((y-.872)/.053)**2 - ((x-.5)/.68)**2)
            shadow = 1 - .94 * math.exp(-((x-.49)/.34)**4 - ((y-.886)/.052)**2)
            pixels[i, j] = tuple(round(v*shadow) for v in (
                6 + 7*teal + 42*violet + 17*floor,
                10 + 74*teal + 27*violet + 32*floor,
                22 + 77*teal + 63*violet + 41*floor))
    return image.resize(size, Image.Resampling.BICUBIC)


def _unit(v):
    length = math.hypot(*v) or 1.
    return tuple(value/length for value in v)


def _dot(a, b):
    return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]


def _shade(material, normal, centre, eye, lights):
    """Two-sided cloth, metallic highlights, a dark cowl and emissive trim."""
    colour = material['color']
    if not any(colour):
        return (1, 2, 6, 0)
    sight = _unit([a-b for a, b in zip(eye, centre)])
    rim = max(0., 1 - _dot(normal, sight))**2.8
    rough = material['roughness']
    metal = material['metallic']
    rgb = [v * (.41 + .12*normal[2]) for v in colour]
    for light in lights:
        delta = [a-b for a, b in zip(light['at'], centre)]
        direction = _unit(delta)
        diffuse = _dot(direction, normal)
        if diffuse <= 0:
            continue
        half = _unit([a+b for a, b in zip(sight, direction)])
        shine = max(0., _dot(normal, half)) ** (86 - 74*rough)
        sun = light['kind'] == 'sun'
        intensity = .32*light['power'] if sun else light['power'] / (58 * (6 + _dot(delta, delta)))
        # Include reflected edge light on the cloth around the dark opening.
        edge = 0. if sun or light['at'][1] < 0 or metal > .6 else rim*.55
        specular = shine * (.19 + .65*metal) * (1-.72*rough)
        for i, tint in enumerate(light['color']):
            rgb[i] += intensity*tint*(diffuse*(colour[i]*(1-.4*metal)+edge) + specular)
    glow = material['glow']
    weight = min(1., glow)
    rgb = [(1-weight)*v + weight*(1.14*c+.08) for v, c in zip(rgb, colour)]
    # The fourth channel tracks light emission, including occlusion by the
    # hood and suit. It is consumed before the final RGB image is saved.
    return (*[min(255, round(255*v)) for v in rgb], 255 if glow >= 1 else 0)


def _render(scene, check):
    from PIL import Image, ImageChops, ImageFilter
    from scene_kit import rasterize_scene

    canvas = _backdrop(tuple(n*3//2 for n in _SIZE))
    canvas.putalpha(0)

    def shade_face(material, normal, centre, depth):
        return _shade(material, normal, centre, scene['camera']['at'], scene['lights'])

    info = rasterize_scene(scene, canvas, shade_face, centre_x=.478, check=check)
    check()
    lanczos = Image.Resampling.LANCZOS
    rgb = canvas.convert('RGB').resize(_SIZE, lanczos)
    emission = canvas.getchannel('A').resize(_SIZE, lanczos)
    for radius, strength in ((5, .44), (22, .63)):
        check()
        mask = emission.filter(ImageFilter.GaussianBlur(radius))
        glow = Image.merge('RGB', [mask.point(lambda x: x*tint*strength) for tint in (.26, 1., .93)])
        rgb = ImageChops.add(rgb, glow)
    return rgb, {'source': scene['title'], **info}


def generate_portrait(directory, cancel, emit, *, reason=''):
    """Render the original mesh from scratch and publish a verified PNG only."""
    from PIL import Image
    from scene_kit import template_scene

    def check():
        if cancel.is_set():
            raise InterruptedError('Local media generation stopped.')

    check()
    emit('status', 'Rendering the Agent Zero 3D portrait locally…')
    check()
    _, scene = template_scene('A portrait of Agent Zero')
    image, info = _render(scene, check)
    check()
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / ('Agent-Zero-' + uuid4().hex[:16] + '.png')
    part = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, prefix='.media-', suffix='.partial', delete=False) as handle:
            part = Path(handle.name)
            image.save(handle, 'PNG')
        with Image.open(part) as saved:
            if saved.format != 'PNG' or saved.size != _SIZE:
                raise ValueError('The portrait could not be verified.')
            saved.verify()
        size = part.stat().st_size
        info['sha256'] = hashlib.sha256(part.read_bytes()).hexdigest()
        check()
        if final.exists():
            raise FileExistsError('This portrait filename is already in use. Please try again.')
        part.replace(final)
    finally:
        if part is not None:
            part.unlink(missing_ok=True)
    message = 'I rendered this portrait locally from the Agent Zero 3D scene.'
    return {'artifact': str(final), 'type': 'image', 'title': 'Agent Zero portrait',
            'backend': 'local-agent-zero', 'provenance': info,
            'width': image.width, 'height': image.height, 'format': 'PNG', 'bytes': size,
            'message': (reason + ' ' + message).strip()}
