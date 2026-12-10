"""Read-only IonQ evidence for Quantum Zero. Chat text is never sent to IonQ."""
from datetime import datetime, timezone
import json
import os
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = 'https://api.ionq.co/v0.4'
_JOB = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.I)
_SAFE = re.compile(r'[a-zA-Z0-9._:+ -]{1,96}\Z')
_lock = threading.Lock()
_snapshot = None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _get(path, key=''):
    request = Request(BASE + path, headers={'Accept':'application/json', 'User-Agent':'TalkToAi-Code'})
    if key:
        if len(key) > 512 or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
            raise ValueError('Check your IonQ API key in Quantum Zero → Advanced.')
        request.add_unredirected_header('Authorization', 'apiKey ' + key)
    try:
        with build_opener(_NoRedirect).open(request, timeout=6) as response:
            data = response.read(262145)
        if len(data) > 262144:
            raise ValueError('IonQ returned an oversized response.')
        return json.loads(data)
    except HTTPError as exc:
        exc.close()
        raise ValueError(f'IonQ returned HTTP {exc.code}. Check access and try again.') from None
    except (URLError, OSError, ValueError) as exc:
        raise ValueError('IonQ telemetry is temporarily unavailable.') from exc


def _field(value):
    return value if isinstance(value, str) and _SAFE.fullmatch(value) else 'unknown'


def backend_report(*, refresh=False):
    global _snapshot
    with _lock:
        if not refresh and _snapshot and time.monotonic() - _snapshot[0] < 120:
            return _snapshot[1]
        rows = _get('/backends')
        if not isinstance(rows, list):
            raise ValueError('IonQ returned an unexpected backend list.')
        lines = []
        for row in rows[:100]:
            if not isinstance(row, dict) or row.get('status') == 'retired':
                continue
            name, status = _field(row.get('backend')), _field(row.get('status'))
            if name == 'unknown':
                continue
            values = [name, status]
            if row.get('degraded') is True:
                values.append('degraded')
            if type(row.get('qubits')) is int:
                values.append(f"{row['qubits']} qubits")
            wait = row.get('average_queue_time')
            if type(wait) is int and wait >= 0:
                values.append(f'average queue {wait/60000:.1f} min')
            values.append('reported ' + _field(row.get('last_updated')))
            lines.append(' · '.join(values))
        observed = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
        report = 'IonQ backend telemetry · retrieved ' + observed + '\n' + '\n'.join(lines or ['No active backends reported.'])
        report += '\nSource: ' + BASE + '/backends'
        _snapshot = (time.monotonic(), report)
        return report


def job_report(job_id, session_key=''):
    if not _JOB.fullmatch(job_id):
        raise ValueError('Use /ionq job followed by the IonQ job UUID.')
    key = session_key or os.environ.get('IONQ_API_KEY', '')
    if not key:
        raise ValueError('To read your job, connect your IonQ key in Quantum Zero → Advanced or set IONQ_API_KEY.')
    row = _get('/jobs/' + job_id, key)
    if not isinstance(row, dict) or row.get('id') != job_id:
        raise ValueError('IonQ did not return the requested job.')
    fields = [f'IonQ job {job_id}', 'Status: ' + _field(row.get('status')), 'Backend: ' + _field(row.get('backend'))]
    if type(row.get('shots')) is int:
        fields.append(f"Shots: {row['shots']}")
    return '\n'.join(fields)
