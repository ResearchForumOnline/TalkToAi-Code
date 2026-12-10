"""Inspect a selected Store package locally before opening Partner Center."""
import hashlib
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile


PACKAGE_EXT = r'\.(?:msix|appx)(?:bundle|upload)?'
FILE_FILTER = 'Store packages (*.msix *.msixbundle *.msixupload *.appx *.appxbundle *.appxupload)'
_STORE = re.compile(r'\b(?:(?:ms|microsoft) store|(?:microsoft )?partner cent(?:er|re))\b', re.I)
_START = re.compile(r'^(?:update|prepare|test|validate|preview|dry[ -]run|upload|submit|publish)\b', re.I)
_PREVIEW = re.compile(r"\b(?:test(?:ing)?|validate|preview|dry[ -]run|preflight|only check|"
                      r"(?:do not|don['’]t|without|before|no|never|hold off on) (?:any )?(?:updat|upload|submit|publish)|"
                      r"(?:hold|wait|stop) (?:until|before))", re.I)
_FILE = re.compile(r'["“]([^"”\r\n]{1,1024}' + PACKAGE_EXT + r')["”]|'
                   r'(?<![\w./\\:-])((?:[A-Za-z]:)?[\w./\\-]+' + PACKAGE_EXT + r')(?=[\s.,!?)]|$)', re.I)
_DIRS = ('', 'dist', 'release', 'releases', 'store', 'dist/store', 'store/out')


def update_request(body):
    if not (_STORE.search(body) and _START.match(body)):
        return None
    if re.search(r'\b(?:drivers?|installed apps|all (?:my )?apps|store cache|store itself|store client)\b', body, re.I):
        return None
    if re.search(r'\b(?:listing|screenshots?|description|price|ratings?|metadata)\b', body, re.I) and not _FILE.search(body):
        return None  # Listing-only requests use the ordinary Partner Center browser tools.
    return 'preview' if _PREVIEW.search(body) else 'update'


def find_package(body, project):
    named = {quoted or bare for quoted, bare in _FILE.findall(body)}
    if len(named) == 1:
        name = named.pop()
        path = (Path(project) / name).resolve()
        if not path.is_file():
            raise ValueError('The named Store package could not be found. Select its current location.')
        return path
    if not named:
        hits = set()
        for subdir in _DIRS:
            folder = Path(project) / subdir
            if folder.is_dir():
                for path in folder.iterdir():
                    if re.fullmatch(PACKAGE_EXT, path.suffix, re.I) and not path.is_symlink() and path.is_file():
                        hits.add(path.resolve())
                        if len(hits) > 1:
                            return None
        if len(hits) == 1:
            return hits.pop()
    return None


def _manifest(archive):
    for name in ('AppxManifest.xml', 'AppxMetadata/AppxBundleManifest.xml'):
        if name not in archive.namelist():
            continue
        info = archive.getinfo(name)
        if info.file_size > 2 * 1024 * 1024:
            raise ValueError('The package manifest is too large to inspect.')
        raw = archive.read(info)
        if b'<!DOCTYPE' in raw.replace(b'\x00', b'').upper():
            raise ValueError('Unsupported XML declaration in the package manifest.')
        root = ET.fromstring(raw)
        if root.tag.rsplit('}', 1)[-1] not in ('Package', 'Bundle'):
            break
        item = root.find('{*}Identity')
        if item is None:
            break
        identity = item.get('Name', '')
        version = item.get('Version', '')
        if not re.fullmatch(r'[A-Za-z0-9.-]{3,50}', identity) or not re.fullmatch(r'\d{1,5}(?:\.\d{1,5}){3}', version):
            break
        if any(int(part) > 65535 for part in version.split('.')):
            break
        arch = item.get('ProcessorArchitecture', 'bundle')
        if arch not in ('arm', 'arm64', 'x86', 'x64', 'neutral', 'bundle'):
            break
        publisher = item.get('Publisher', '').strip()
        if not publisher or len(publisher) > 8192:
            break
        return {'identity': identity, 'version': version, 'architecture': arch, 'publisher': publisher}
    raise ValueError('No valid app identity, publisher, architecture and version were found in this package.')


def digest_file(stream, cancel, *, copy_to=None):
    sha = hashlib.sha256()
    while block := stream.read(1024 * 1024):
        if cancel.is_set():
            raise InterruptedError()
        sha.update(block)
        if copy_to is not None:
            copy_to.write(block)
    return sha.hexdigest()


def inspect_package(path, cancel):
    path = Path(path)
    if not re.fullmatch(PACKAGE_EXT, path.suffix, re.I) or not path.is_file():
        raise ValueError('Choose an existing MSIX or APPX package, bundle or Store upload archive.')
    try:
        with path.open('rb') as file:
            digest = digest_file(file, cancel)
            file.seek(0)
            with ZipFile(file) as archive:
                if not path.suffix.lower().endswith('upload'):
                    result = _manifest(archive)
                else:
                    packages = [i for i in archive.infolist() if re.search(r'\.(?:msix|appx)(?:bundle)?$', i.filename, re.I)]
                    if len(packages) != 1 or packages[0].file_size > 8 * 1024**3:
                        raise ValueError('Choose an upload archive containing one app package or bundle.')
                    with archive.open(packages[0]) as inner, tempfile.TemporaryFile() as temp:
                        while block := inner.read(1024 * 1024):
                            if cancel.is_set():
                                raise InterruptedError()
                            temp.write(block)
                        temp.seek(0)
                        with ZipFile(temp) as nested:
                            result = _manifest(nested)
    except (BadZipFile, ET.ParseError, NotImplementedError) as exc:
        raise ValueError('The selected file is not a readable Microsoft Store package.') from exc
    return {**result, 'path': str(path.resolve()), 'sha256': digest}


def browser_brief(record, request):
    name = Path(record['path']).name
    if '"' in name or '\n' in name or '\r' in name:
        raise ValueError('Choose a package filename without quotes or line breaks.')
    request = _FILE.sub(lambda _: f'"{name}"', request)
    return (f'Open Microsoft Partner Center and use the browser to update the app matching package identity '
            f'{record["identity"]}. Open the product and check the identity against its Product identity page. '
            f'Use the existing update draft or create one if needed. Upload "{name}" to Packages. '
            f'Expected version {record["version"]}, architecture {record["architecture"]}, SHA-256 {record["sha256"]}. '
            'Check the validation result and report the actual submission status. '
            'Submit for certification only when the original request explicitly asks to publish or submit. Otherwise finish the draft after validation.'
            '\n\nOriginal request:\n' + request)
