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
        if exc.code in (401,403):
            raise ValueError('IonQ did not allow this request. Check the key and its project under Connections → IonQ.') from None
        if exc.code==429:
            raise ValueError('IonQ is rate limiting requests. Wait a minute and refresh.') from None
        raise ValueError(f'IonQ returned HTTP {exc.code}. Check access and try again.') from None
    except (URLError, OSError, ValueError) as exc:
        raise ValueError('IonQ telemetry is temporarily unavailable.') from exc


def _field(value):
    return value if isinstance(value, str) and _SAFE.fullmatch(value) else 'unknown'


def _wait_text(ms):
    if type(ms) is not int or ms<0:
        return 'not reported'
    if ms<3600000:
        return f'{ms/60000:.1f} min'
    hours,minutes=divmod(round(ms/60000),60)
    return f'{hours} h {minutes:02} min'


def _format_backends(rows, minimum):
    if not isinstance(rows,list):
        raise ValueError('IonQ returned an unexpected backend list.')
    lines, candidates = [], []
    for row in rows[:100]:
        if not isinstance(row,dict) or row.get('status')=='retired':
            continue
        name,status = _field(row.get('backend')), _field(row.get('status'))
        qubits,wait = row.get('qubits'),row.get('average_queue_time')
        if name=='unknown':
            continue
        quantum=name.startswith('qpu.')
        if minimum is not None:
            if not quantum or type(qubits) is not int or qubits<minimum:
                continue
            if (status=='available' and row.get('degraded') is not True
                    and type(wait) is int and wait>=0):
                candidates.append((wait,name))
        values=[name,status]
        if row.get('degraded') is True:
            values.append('degraded')
        if type(qubits) is int:
            values.append(f'{qubits} qubits')
        values.append('average queue '+_wait_text(wait))
        values.append('reported '+_field(row.get('last_updated')))
        lines.append(' · '.join(values))
    if minimum is not None:
        candidates.sort()
        first=(f'Shortest reported queue on available hardware · {candidates[0][1]} · {_wait_text(candidates[0][0])}'
               if candidates else 'No available, non-degraded QPU reported a queue for this size.')
        lines=[first, f'Minimum {minimum} qubits. Estimates can change. No job submitted.', *lines]
    stamp=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    return ('IonQ backend telemetry · retrieved '+stamp+'\n'+'\n'.join(lines or ['No active backends reported.'])
            +'\nSource: '+BASE+'/backends')


def backend_report(*, refresh=False, minimum=None):
    if minimum is not None:
        if type(minimum) is not int or not 1<=minimum<=100000:
            raise ValueError('Choose a positive qubit count up to 100,000.')
        return _format_backends(_get('/backends'),minimum)
    global _snapshot
    with _lock:
        if not refresh and _snapshot and time.monotonic() - _snapshot[0] < 120:
            return _snapshot[1]
        report = _format_backends(_get('/backends'),None)
        _snapshot = (time.monotonic(), report)
        return report


def recent_jobs(session_key):
    """Verify a project key and keep job names, circuits and metadata off the UI."""
    key=session_key or os.environ.get('IONQ_API_KEY','')
    if not key:
        raise ValueError('Paste the project key in the private IonQ field first.')
    data=_get('/jobs?limit=8',key)
    if not isinstance(data,dict) or not isinstance(data.get('jobs'),list):
        raise ValueError('IonQ did not return a project job list.')
    results=[]
    for row in data['jobs'][:8]:
        if not isinstance(row,dict) or not isinstance(row.get('id'),str) or not _JOB.fullmatch(row['id']):
            continue
        results.append((row['id'],_field(row.get('status')),_field(row.get('backend')),
                        _field(row.get('submitted_at'))))
    return results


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
    if type(row.get('predicted_wait_time_ms')) is int:
        fields.append('Predicted wait · '+_wait_text(row['predicted_wait_time_ms']))
    if type(row.get('execution_duration_ms')) is int and row['execution_duration_ms']>=0:
        fields.append(f"Execution time · {row['execution_duration_ms']/1000:.3f} seconds")
    return '\n'.join(fields)
