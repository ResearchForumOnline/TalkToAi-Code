"""Check and repair TalkToAi's local media library and saved conversation backup."""
import argparse
import json
from pathlib import Path
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from media_models import PRESETS, preferences
from media_setup import health_report, library_directory, setup
from platform_paths import state_dir
from runtime_diagnostics import running_probe
from session_store import decode_tasks, load_tasks
from updates import is_store_package


def recover_chats(history):
    backup = history.with_suffix('.json.bak')
    if not history.exists() and not backup.exists():
        return {'saved_chats': 0, 'status': 'This profile has no saved conversations.', 'issues': []}
    try:
        tasks = decode_tasks(history.read_bytes())
        return {'saved_chats': len(tasks), 'status': 'Current history is healthy.', 'issues': []}
    except (FileNotFoundError, ValueError, UnicodeError):
        try:
            decode_tasks(backup.read_bytes())
        except (OSError, ValueError, UnicodeError):
            return {'saved_chats': None, 'issues': ['A readable previous save is required to recover this history.']}
    tasks, notice = load_tasks(history)
    return {'saved_chats': len(tasks), 'status': notice, 'issues': []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, help='App profile to check. Defaults to the current desktop profile.')
    parser.add_argument('--folder', type=Path, help='Media drive or folder')
    parser.add_argument('--model', action='append', choices=sorted(PRESETS), help='May be used more than once.')
    parser.add_argument('--deep', action='store_true', help='Check the full model bytes against upstream checksums.')
    parser.add_argument('--repair', action='store_true', help='Resume downloads and repair selected model runtimes.')
    parser.add_argument('--recover-chats', action='store_true', help='Recover a damaged or missing chat file from its validated previous save.')
    options = parser.parse_args()
    state = (options.state or state_dir(is_store_package())).expanduser().resolve()
    saved = preferences(state)
    root = options.folder or library_directory(state, state / 'models' / 'Media')
    keys = options.model or [key for kind in ('image', 'video', 'speech', 'dictation')
                             if (key := saved.get(kind)) in PRESETS]
    cancel = threading.Event()
    def progress(message, _done, _total):
        if progress.last != message:
            print(message, file=sys.stderr, flush=True)
            progress.last = message
    progress.last = ''
    if options.repair and not keys:
        parser.error('Choose the model to repair with --model.')
    issues = []
    reports = {}
    if options.recover_chats:
        try:
            reports['chats'] = recover_chats(state / 'studio.json')
        except OSError as exc:
            reports['chats'] = {'saved_chats': None, 'issues': [str(exc)]}
        issues.extend(reports['chats']['issues'])
    for key in keys:
        folder = Path(options.folder or (saved.get('folders') or {}).get(key) or root)
        if options.repair:
            setup(state, folder, key, cancel, progress, accent=saved.get('accent', 'us'))
        report = health_report(state, folder, [key], cancel, deep=options.deep)
        reports[key] = report
        issues.extend(report['issues'])
    if not keys and (not options.recover_chats or options.folder):
        reports['profile'] = health_report(state, root, [], cancel, deep=options.deep)
        issues.extend(reports['profile']['issues'])
    ollama = running_probe(11434)
    print(json.dumps({'profile':str(state), 'local_chat_runtime':ollama['state'], 'checks':reports},
                     ensure_ascii=False, indent=2))
    return 1 if issues else 0


if __name__ == '__main__':
    sys.exit(main())
