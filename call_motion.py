"""Take selection for live portrait mode. No audio buffers or camera data."""
from functools import lru_cache

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage

from call_agents import AGENTS
from person_video import LIBRARY


@lru_cache(maxsize=1)
def _sheet():
    return QImage(str(LIBRARY/'call-portraits.png'))


@lru_cache(maxsize=9)
def portrait(agent):
    sheet = _sheet()
    if sheet.isNull():
        return QImage()
    row, col = divmod(tuple(AGENTS).index(agent),3)
    w,h = sheet.width()/3,sheet.height()/3
    return sheet.copy(QRect(round(col*w)+3,round(row*h)+3,int(w)-6,int(h)-6))


class Listener:
    """One visual acknowledgement per utterance, with a minimum gap.

    The VAD's speech onset arms the reaction. Do not infer sentiment or agreement
    from volume or react repeatedly to partial transcription strings.
    """
    def __init__(self):
        self.last = -100.
        self.number = 0
        self.onset = None

    def start(self, now):
        if self.onset is None:
            self.onset = now

    def reset(self):
        self.onset = None

    def sample(self, now, agent):
        if self.onset is None or now-self.onset < .42:
            return
        self.onset = None
        if now-self.last < 4.5:
            return
        options = {
            'happy': ('bright','focus','attentive'),
            'friendly': ('bright','attentive','focus'),
            'curious': ('focus','curious','glance'),
            'calm': ('focus','attentive','glance'),
            'mardy': ('consider','focus','mardy'),
            'angry': ('focus','angry','attentive'),
            'insane': ('curious','bright','glance'),
            'sad': ('attentive','glance','sad'),
        }.get(agent, ('focus','attentive','glance'))
        result = options[self.number % len(options)]
        self.number += 1
        self.last = now
        return result
