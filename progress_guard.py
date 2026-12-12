"""Bound repeated unchanged discovery, without treating observations as completion."""
from collections import OrderedDict
import hashlib
import json
import os
import re


def source_excerpt(source, number):
    lines = source.splitlines()
    if not 1 <= number <= len(lines):
        raise ValueError(f'The requested line is outside this file ({len(lines)} lines).')
    excerpt = []
    for i in range(max(1, number - 4), min(len(lines), number + 4) + 1):
        line = lines[i - 1]
        excerpt.append(f'{i}: {line[:600]}' + (' …' if len(line) > 600 else ''))
    return '\n'.join(excerpt)


class CommandProgressGuard:
    """Keep successful shell results across model passes and context checkpoints."""
    WATCHED = frozenset({'run_command', 'desktop_run_command', 'remote_run_command', 'run_script'})

    def __init__(self, request=''):
        self.results = OrderedDict()
        # Allow explicit, bounded repeatability checks, never an unbounded replay.
        repeat = re.search(r'\b(?:repeat|run|test|execute)\b[^.\n]{0,65}?\b(\d{1,2}) (?:times|runs)\b', request, re.I)
        self.limit = min(25, max(2, int(repeat[1]))) if repeat else 2

    def key(self, name, args):
        if name not in self.WATCHED:
            return ''
        # A different timeout cannot turn the same successful command into progress.
        relevant = {k: v for k, v in args.items() if k not in ('timeout', 'timeout_seconds')}
        if isinstance(relevant.get('command'), str):
            relevant['command'] = relevant['command'].strip()
        return hashlib.sha256(json.dumps([name, relevant], sort_keys=True).encode()).digest()

    def blocked(self, name, args):
        return self.results.get(self.key(name, args), (None, 0))[1] >= self.limit

    def observe(self, name, args, output, *, changed=False, failed=False):
        if changed:
            self.results.clear()
            return False
        key = self.key(name, args)
        if not key:
            return False
        previous, count = self.results.pop(key, (None, 0))
        if failed:
            return False
        digest = hashlib.sha256(output.strip().encode('utf-8', 'replace')).digest()
        count = count + 1 if previous == digest else 1
        self.results[key] = (digest, count)
        if len(self.results) > 64:
            self.results.popitem(last=False)
        return count >= self.limit


class DiscoveryProgressGuard:
    WATCHED=frozenset({'list_files','project_info','desktop_list','project_map','search_code'})

    def __init__(self, project):
        self.project=str(project)
        self.entries=OrderedDict()
        self.blocked_repeats=0
        self.paused=False
        self.repeated_source=False
        self.traceback_lines={}

    def _path_key(self, path):
        return os.path.normcase(os.path.normpath(os.path.join(self.project, path)))

    def record_command(self, result, failed):
        self.traceback_lines.clear()
        if failed:
            _, marker, traceback = result.rpartition('Traceback (most recent call last):')
            if marker:
                frames = re.findall(r'^\s*File "([^"\n]+)", line (\d{1,8})\b', traceback, re.M)
                for path, number in frames[-12:]:
                    self.traceback_lines[self._path_key(path)] = int(number)

    def traceback_excerpt(self, name, args, source):
        # Only use source the requested read actually returned. A filename printed
        # by a process never grants permission to open that file.
        if name != 'read_file' or args.get('line'):
            return ''
        number = self.traceback_lines.get(self._path_key(args['path']))
        if number:
            try:
                excerpt = source_excerpt(source, number)
            except ValueError:
                return ''
            return f'The last command traceback named line {number}. Current project source:\n' + excerpt
        return ''

    @staticmethod
    def signature(name,args):
        return hashlib.sha256(json.dumps([name,args],sort_keys=True,ensure_ascii=False).encode()).hexdigest()

    def reset(self):
        self.entries.clear();self.blocked_repeats=0;self.paused=False;self.repeated_source=False

    def guidance(self):
        return ('[Agent progress guard] The same discovery request returned unchanged output three times. '+
                'Selected project: '+self.project+'. Use the observations already obtained: inspect a specific relevant '+
                'source file, choose a different focused search, or perform the next authorized task step. '+
                'Do not browse unrelated folders or repeat this unchanged discovery. If the project or requirement '+
                'is genuinely unresolved, report the precise blocker. This is not task completion.')

    def before(self,name,args):
        if name not in self.WATCHED:return None
        previous=self.entries.get(self.signature(name,args))
        if previous and previous[1]>=3:
            self.blocked_repeats+=1
            self.paused=self.blocked_repeats>=2
            return self.guidance()+' The redundant call was not executed.'
        return None

    def observe(self,name,args,result):
        self.repeated_source=False
        source_read = (name == 'read_file' and args.get('path')) or (name == 'read_project_files' and args.get('requests'))
        if name not in self.WATCHED and not source_read:
            self.blocked_repeats=0;self.paused=False
            return None
        key=self.signature(name,args)
        digest=hashlib.sha256(str(result).encode()).hexdigest()
        previous=self.entries.pop(key,None)
        count=previous[1]+1 if previous and previous[0]==digest else 1
        self.entries[key]=(digest,count)
        if len(self.entries)>128:self.entries.popitem(last=False)
        if source_read:
            # Always read the real file first. Another process or the user may have edited it.
            self.blocked_repeats=0;self.paused=False
            self.repeated_source=count>=4
            if count>=3:
                return ('This source was read again and matches the earlier result. Use the existing excerpt. '
                        'For a traceback, call read_file with the file path and its 1-based line number. '
                        'For the next section, use read_project_files with next_offset and expected_sha256. '
                        'If you have the failing line, apply the relevant repair and rerun the check.')
            return None
        if count>=3:return self.guidance()
        self.blocked_repeats=0;self.paused=False
        return None
