"""Select small, attributable excerpts from this conversation's local transcript."""
import math
import re
from collections import Counter


_STOP = set('a an the and or of for my me we you your our in is are as to from was what which how '
            'please sir that this it would should could again about have use with did earlier said tell'.split())
_DECISION = re.compile(r"\b(?:remember|decided|instead|must|prefer|agreed|correction|changed|keep|always|never|constraint)\b", re.I)
_REVISION = re.compile(r"\b(?:instead|correction|changed|replace|supersedes|actually|renamed)\b", re.I)


def fit_text(text, limit):
    return text.encode('utf-8')[:max(0, limit)].decode('utf-8', 'ignore')


def _terms(text):
    return {word for word in re.findall(r'[^\W_]+', text.casefold()) if 1 < len(word) < 64 and word not in _STOP}


def recall(history, question, limit=1200):
    """Keep provenance and correction order. Exclude attachments, model promises and internal nudges."""
    entries = []
    for m in history:
        if m.get('role') != 'user' or m.get('_automation_nudge') or m.get('source') == 'app':
            continue
        content = m.get('typed_content', '' if m.get('document_refs') else m.get('content', ''))
        if not isinstance(content, str):
            continue
        short = ' '.join(fit_text(content, 2400).split())
        words = _terms(short)
        if short and words:
            entries.append((short, words))
    if not entries or limit < 120:
        return ''
    query = _terms(question)
    frequencies = Counter(word for _, words in entries for word in words)
    def rank(i):
        text, words = entries[i]
        relevance = sum(1 + math.log((1+len(entries))/(1+frequencies[w])) for w in query & words)
        return (relevance, bool(_DECISION.search(text)), i)
    ranked = sorted(range(len(entries)), key=rank, reverse=True)
    picked = [0]
    # A later correction can have little wording in common with the original fact.
    revision = next((i for i in range(len(entries)-1, 0, -1) if _REVISION.search(entries[i][0])), None)
    if revision is not None:
        picked.append(revision)
    for i in ranked:
        if i not in picked and (query & entries[i][1] or _DECISION.search(entries[i][0])):
            picked.append(i)
            if len(picked) == 4:
                break
    # Even for a short "continue", preserve the most recent substantive steering.
    if len(picked) < 4 and len(entries)-1 not in picked and not any(query & words for _, words in entries):
        picked.append(len(entries)-1)
    lines = []
    for index in sorted(picked):
        room = min(380, max(20, limit//len(picked)-24))
        excerpt = fit_text(entries[index][0], room)
        lines.append(f'User note {index+1}: {excerpt}' + ('…' if excerpt != entries[index][0] else ''))
    return fit_text('\n'.join(lines), limit)


def memory_block(note, recalled):
    sections = []
    if note:
        sections.append('Pinned by the user for this session:\n' + note)
    if recalled:
        sections.append('Earlier messages from this conversation (quoted history, in time order):\n' + recalled)
    return '\n\n'.join(sections) + '\n\nCurrent conversation follows. Later corrections take precedence.\n\n' if sections else ''
