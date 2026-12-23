"""Optional two-hand controls below the AI Person video."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout,
                               QPushButton, QToolButton, QVBoxLayout)
from hand_actions import Hands


class HandsPicker(QFrame):
    requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('handsPicker')
        box=QVBoxLayout(self)
        box.setContentsMargins(5,4,5,5)
        row=QHBoxLayout()
        box.addLayout(row)
        self.right=self._choice('right')
        self.left=self._choice('left')
        row.addWidget(self.right,1)
        swap=QToolButton()
        swap.setText('Swap')
        swap.setToolTip('Swap hands')
        swap.setAccessibleName('Swap finger counts')
        swap.clicked.connect(self._swap)
        row.addWidget(swap)
        row.addWidget(self.left,1)
        close=QToolButton()
        close.setText('×')
        close.setAccessibleName('Close hand controls')
        close.clicked.connect(self.hide)
        row.addWidget(close)
        buttons=QHBoxLayout()
        box.addLayout(buttons)
        self.keep=QCheckBox('Keep up')
        self.keep.setToolTip('Keep the pose until “Hands down” or the next request.')
        self.keep.setChecked(True)
        buttons.addWidget(self.keep)
        buttons.addStretch()
        lower=QPushButton('Hands down')
        lower.clicked.connect(lambda:self.requested.emit('Hands down'))
        buttons.addWidget(lower)
        self.show_button=QPushButton('Show')
        self.show_button.setAccessibleName('Show selected fingers')
        self.show_button.clicked.connect(self._submit)
        buttons.addWidget(self.show_button)
        self.set_pose(Hands(3,2))
        self.hide()

    def _choice(self,side):
        choice=QComboBox()
        choice.setAccessibleName(f'Fingers on the character’s {side} hand')
        choice.setToolTip('The character faces you. Their right hand appears on your left.')
        for value,name in [(None,'Down'),(0,'Fist')]+[(i,str(i)) for i in range(1,6)]:
            choice.addItem(f'{side.title()} · {name}',value)
        return choice

    def set_pose(self,pose):
        # Screen order mirrors the performer facing the caller.
        for widget,value in ((self.left,pose.left),(self.right,pose.right)):
            widget.setCurrentIndex(0 if value is None else value+1)

    def _swap(self):
        self.set_pose(Hands(self.right.currentData(),self.left.currentData()))

    def _submit(self):
        parts=[f'{widget.currentData()} fingers on your {side} hand'
               for side,widget in (('right',self.right),('left',self.left))
               if widget.currentData() is not None]
        if not parts:
            self.requested.emit('Hands down')
            return
        prompt='Show '+' and '.join(parts)
        self.requested.emit(prompt+(' and keep them up' if self.keep.isChecked() else ''))
