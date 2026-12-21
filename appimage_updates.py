"""Explicit Linux AppImage updates from this project's stable GitHub releases.

The GitHub digest protects transfer integrity. Publisher and GitHub account
security remain trusted. Never invoke the new image from the updater.
"""
import hashlib
import json
import os
import platform
import re
import stat
import sys
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from updates import API, REPO, VERSION, version_tuple

MAX_BYTES = 1024 * 1024 * 1024
BLOCK = 1024 * 1024


def _header(data):
    # 64-bit, little-endian x86-64 ELF with the Type 2 AppImage marker.
    if (len(data) < 20 or data[:7] != b'\x7fELF\x02\x01\x01'
            or data[8:11] != b'AI\x02' or data[18:20] != b'\x3e\x00'):
        raise ValueError('Expected a Linux x86-64 Type 2 AppImage')


def _original(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not info.st_mode & stat.S_IXUSR:
        raise ValueError('AppImage must be an executable regular file')
    with path.open('rb') as f:
        _header(f.read(20))
    return info


def current_image():
    if (sys.platform != 'linux' or platform.machine() != 'x86_64'
            or not getattr(sys, 'frozen', False)):
        return None
    image = Path(os.environ.get('APPIMAGE', ''))
    mount = Path(os.environ.get('APPDIR', ''))
    if not image.is_absolute() or not mount.is_absolute():
        return None
    try:
        if (image.resolve(strict=True) != image
                or Path(sys.executable).resolve(strict=True)
                != (mount / 'usr/bin/TalkToAiCode').resolve(strict=True)):
            return None
        _original(image)
    except (OSError, ValueError, RuntimeError):
        return None
    return image


def select_image(item):
    if not isinstance(item, dict) or item.get('draft') or item.get('prerelease'):
        raise ValueError('Expected a published stable release')
    tag = item.get('tag_name')
    if not isinstance(tag, str) or not re.fullmatch(r'v(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}', tag):
        raise ValueError('Invalid stable tag')
    name = f'TalkToAi-Code-{tag[1:]}-x86_64.AppImage'
    url = f'{REPO}/releases/download/{tag}/{name}'
    assets = [a for a in item.get('assets', []) if isinstance(a, dict) and a.get('name') == name]
    if len(assets) != 1 or assets[0].get('browser_download_url') != url:
        raise ValueError('Expected exactly one official AppImage')
    digest, size = assets[0].get('digest'), assets[0].get('size')
    if not isinstance(digest, str) or not re.fullmatch(r'sha256:[a-fA-F0-9]{64}', digest):
        raise ValueError('No GitHub SHA-256 digest')
    if type(size) is not int or not 20 <= size <= MAX_BYTES:
        raise ValueError('Invalid image size')
    return dict(version=tag[1:], newer=version_tuple(tag) > version_tuple(VERSION),
                name=name, url=url, page=f'{REPO}/releases/tag/{tag}', size=size,
                digest=digest.lower(), notes=str(item.get('body') or ''))


def check_images():
    request = urllib.request.Request(API, headers={'User-Agent': 'TalkToAi-Code/'+VERSION})
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read(8 * BLOCK + 1)
    if len(raw) > 8 * BLOCK:
        raise ValueError('Release listing too large')
    entries = json.loads(raw)
    if not isinstance(entries, list):
        raise ValueError('Unexpected release listing')
    choices = []
    for item in entries:
        try:
            choices.append(select_image(item))
        except (TypeError, ValueError):
            continue
    if not choices:
        raise ValueError('No verified stable x86-64 AppImage is listed')
    return max(choices, key=lambda r: version_tuple(r['version']))


def _validate(release):
    fresh = select_image(dict(tag_name='v'+release['version'], assets=[
        dict(name=release['name'], browser_download_url=release['url'],
             size=release['size'], digest=release['digest'])]))
    if not fresh['newer']:
        raise ValueError('Only newer stable AppImages can be installed')
    return fresh


def _verified_copy(stream, output, release):
    sha = hashlib.sha256()
    total = 0
    first = bytearray()
    while chunk := stream.read(BLOCK):
        total += len(chunk)
        if total > release['size']:
            raise ValueError('Image larger than expected')
        if len(first) < 20:
            first.extend(chunk[:20-len(first)])
        sha.update(chunk)
        output.write(chunk)
    if total != release['size'] or 'sha256:'+sha.hexdigest() != release['digest']:
        raise ValueError('AppImage length or SHA-256 mismatch')
    _header(first)
    output.flush()
    os.fsync(output.fileno())


def download_image(release, folder):
    release = _validate(release)
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    out = tempfile.NamedTemporaryFile(dir=folder, prefix='appimage-', suffix='.part', delete=False)
    temp = Path(out.name)
    try:
        with out, urllib.request.urlopen(release['url'], timeout=60) as response:
            target = urlsplit(response.geturl())
            if (target.scheme != 'https' or target.netloc not in
                    ('github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com')):
                raise ValueError('Unexpected release asset location')
            _verified_copy(response, out, release)
        final = folder / (release['name']+'.verified')
        os.replace(temp, final)
        return str(final)
    finally:
        temp.unlink(missing_ok=True)


def install_image(image, staged, release):
    """Recheck a staged image, make a no-clobber backup, then replace atomically."""
    image = Path(image)
    if current_image() != image:
        raise ValueError('Could not confirm the running AppImage')
    release = _validate(release)
    info = _original(image)
    parent = image.parent.stat()
    if (info.st_uid != os.getuid() or parent.st_uid != os.getuid()
            or (info.st_mode | parent.st_mode) & 0o022):
        raise PermissionError('Use a private folder owned by you, or update manually from GitHub')
    backup = image.with_name(image.name+'.previous-'+VERSION)
    with tempfile.NamedTemporaryFile(dir=image.parent, prefix='.talktoai-', delete=False) as out:
        temp = Path(out.name)
        try:
            with Path(staged).open('rb') as stream:
                _verified_copy(stream, out, release)
            os.fchmod(out.fileno(), 0o700)
            out.close()
            # Hard-link the current inode. If the backup already exists or the
            # filesystem lacks this guarantee, leave the old image in place.
            if not os.path.samestat(info, image.lstat()):
                raise RuntimeError('The AppImage changed. Reopen it before updating.')
            os.link(image, backup, follow_symlinks=False)
            try:
                if not os.path.samestat(info, backup.lstat()) or not os.path.samestat(info, image.lstat()):
                    raise RuntimeError('The AppImage changed during the update')
                os.replace(temp, image)
            except Exception:
                if os.path.samestat(info, backup.lstat()) and os.path.samestat(info, image.lstat()):
                    backup.unlink()
                raise
        finally:
            out.close()
            temp.unlink(missing_ok=True)
    return backup
