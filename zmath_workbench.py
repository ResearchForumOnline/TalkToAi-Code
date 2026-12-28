"""A local review and execution dialog. No model, terminal or auto-install."""
import os
from pathlib import Path
import re

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QSyntaxHighlighter
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget)

import zmath_project as zm


class ZMathSyntax(QSyntaxHighlighter):
    """Small lexical pass for the editable file and the review snapshot."""
    tokens = re.compile(
        r'(?P<comment>\#.*)|(?P<string>"(?:[^"\\]|\\.)*")|'
        r'(?P<number>\b(?:0x[\da-fA-F]+|\d+(?:\.\d+)?)\b)|'
        r'(?P<keyword>\b(?:fn|let|if|else|while|for|in|return|and|or|not|use)\b)|'
        r'(?P<type>\b(?:i64|f64|z5|vec)\b)|(?P<call>\b[A-Za-z_]\w*(?=\s*\())')
    colors = dict(comment='#96adbf',string='#efca99',number='#b6adff',
                  keyword='#82dacf',type='#7ac5ff',call='#e4b8ed')

    def highlightBlock(self,text):
        if len(text)>4096:
            return
        # QTextDocument offsets use UTF-16 code units.
        offset = end = 0
        for token in self.tokens.finditer(text):
            offset += len(text[end:token.start()].encode('utf-16-le','surrogatepass'))//2
            width = len(token[0].encode('utf-16-le','surrogatepass'))//2
            self.setFormat(offset,width,QColor(self.colors[token.lastgroup]))
            offset += width
            end = token.end()


def style_source(editor, enabled):
    syntax = getattr(editor,'_zmath_syntax',None)
    if enabled and syntax is None:
        editor._zmath_original = editor.styleSheet(), editor.lineWrapMode()
        editor.setStyleSheet("QPlainTextEdit {font-family: Consolas, Menlo, monospace; background: #172534; color: #e8edf3;}")
        editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        editor._zmath_syntax = ZMathSyntax(editor.document())
    elif syntax is not None and not enabled:
        syntax.setDocument(None)
        syntax.deleteLater()
        editor._zmath_syntax = None
        style,wrap = editor._zmath_original
        editor.setStyleSheet(style)
        editor.setLineWrapMode(wrap)


class ZMathDialog(QDialog):
    completed = Signal(str, str, bool)

    def __init__(self, tools, relative, config, save_compiler, parent=None):
        super().__init__(parent)
        self.tools, self.config, self.save_compiler = tools, config, save_compiler
        self.compiler = self.process = None
        self.relative = self.source = ''
        self.setWindowTitle('ZMath Code · Check or run')
        self.resize(882,580)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        def button(row, title, slot):
            item = QPushButton(title)
            item.setAutoDefault(False)
            item.clicked.connect(slot)
            row.addWidget(item)
            return item

        def line(row, name):
            text = QLabel()
            text.setAccessibleName(name)
            text.setWordWrap(True)
            text.setTextFormat(Qt.PlainText)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            row.addWidget(text,1)
            return text

        row = QHBoxLayout()
        self.file_label = line(row,'Project source file')
        self.browse = button(row,'Open .zm…',self.choose_file)
        layout.addLayout(row)
        tip = QLabel('Review the saved file below. Check compiles it locally. Run executes the function '
                     'in the ZMath VM. This view supports standalone files without package imports.')
        tip.setWordWrap(True)
        layout.addWidget(tip)

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(9)
        split.setChildrenCollapsible(False)
        def pane(title):
            panel = QWidget()
            column = QVBoxLayout(panel)
            column.setContentsMargins(0,0,0,0)
            column.addWidget(QLabel(title))
            view = QPlainTextEdit()
            view.setAccessibleName(title)
            view.setReadOnly(True)
            view.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
            column.addWidget(view)
            split.addWidget(panel)
            return view
        self.review = pane('Source to review')
        style_source(self.review,True)
        self.output = pane('Local output')
        split.setSizes([510,340])
        layout.addWidget(split,1)

        row = QHBoxLayout()
        row.addWidget(QLabel('Function'))
        self.entry = QComboBox()
        self.entry.setEditable(True)
        self.entry.setAccessibleName('Function to run')
        self.entry.lineEdit().setMaxLength(64)
        self.entry.setMinimumWidth(122)
        row.addWidget(self.entry)
        row.addWidget(QLabel('Arguments'))
        self.arguments = QLineEdit()
        self.arguments.setAccessibleName('Comma-separated numbers or integer vectors')
        self.arguments.setPlaceholderText('Leave empty or enter numbers or vectors, e.g. 5, [1, 2]')
        self.arguments.setMaxLength(1024)
        row.addWidget(self.arguments,1)
        layout.addLayout(row)

        row = QHBoxLayout()
        self.compiler_label = line(row,'Local ZMath compiler')
        self.choose = button(row,'Choose compiler…',self.choose_compiler)
        self.reset = button(row,'Reset choice',lambda: self.set_compiler(None))
        self.reset.setToolTip('Forget the selected compiler and use the bundled one if included.')
        self.choose.setToolTip('Select a trusted installation outside your project. The choice is saved for future tasks.')
        layout.addLayout(row)
        row = QHBoxLayout()
        self.state = line(row,'ZMath status')
        self.check = button(row,'Check',lambda: self.start('check'))
        self.check.setObjectName('accent')
        self.run = button(row,'Run',lambda: self.start('run'))
        self.stop = button(row,'Stop',lambda: self.abort('Stopped'))
        button(row,'Close',self.reject)
        layout.addLayout(row)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.abort('The compiler did not finish in 15 seconds.'))
        self.update_compiler()
        if relative:
            self.load(relative)
        else:
            self.file_label.setText(str(self.tools.root))
            self.state.setText('Open a saved project .zm file to begin.')

    def update_buttons(self):
        idle = self.process is None
        for item in (self.browse,self.choose,self.reset,self.entry,self.arguments):
            item.setEnabled(idle)
        ready = idle and bool(self.compiler and self.source and self.tools.act)
        self.check.setEnabled(ready)
        self.run.setEnabled(ready)
        self.stop.setVisible(not idle)
        self.reset.setVisible(bool(self.config.get('zmath_compiler')))

    def update_compiler(self):
        try:
            self.compiler = zm.preferred_compiler(self.config,self.tools.root)
            if self.compiler:
                label = 'Selected compiler' if self.config.get('zmath_compiler') else 'Bundled compiler'
                self.compiler_label.setText(f'{label}   {self.compiler.path}')
                self.compiler_label.setToolTip('SHA-256  '+self.compiler.digest)
            else:
                self.compiler_label.setText('Choose a trusted ZMath installation outside this project. Nothing is downloaded.')
                self.compiler_label.setToolTip('')
        except (OSError,ValueError,RuntimeError) as exc:
            self.compiler = None
            self.compiler_label.setText(f'Compiler unavailable. {exc}')
            self.compiler_label.setToolTip('')
        self.update_buttons()

    def choose_compiler(self):
        initial = str(self.compiler.path) if self.compiler else zm.compiler_suggestion(self.tools.root)
        name,_ = QFileDialog.getOpenFileName(self,'Choose a trusted local ZMath compiler',
                                              initial,'ZMath compiler ('+zm.EXECUTABLE+')')
        if name:
            try:
                self.set_compiler(zm.identify_compiler(name,self.tools.root))
            except (OSError,ValueError,RuntimeError) as exc:
                self.state.setText(str(exc))

    def set_compiler(self, compiler):
        if self.process:
            return
        try:
            self.save_compiler(compiler)
        except OSError as exc:
            self.state.setText(f'Could not save your choice. {exc}')
            return
        self.output.clear()
        self.update_compiler()

    def choose_file(self):
        name,_ = QFileDialog.getOpenFileName(self,'Open project source',str(self.tools.root),
                                              'ZMath Code (*.zm)')
        if name:
            try:
                relative = Path(name).relative_to(self.tools.root)
            except ValueError:
                self.state.setText('Choose a .zm file in this project.')
                return
            self.load(str(relative))

    def load(self, relative):
        if self.process:
            return
        self.output.clear()
        self.entry.clear()
        self.entry.addItem('main')
        self.arguments.clear()
        self.relative = str(relative)
        self.file_label.setText(str(self.tools.root / relative))
        try:
            self.source = zm.read_source(self.tools,relative)
            self.state.setText('Ready for review')
        except (OSError,ValueError,RuntimeError) as exc:
            self.source = ''
            self.state.setText(str(exc))
        self.review.setPlainText(self.source)
        self.update_buttons()

    def start(self, action):
        if self.process or not self.compiler or not self.source:
            return
        self.output.clear()
        try:
            if zm.read_source(self.tools,self.relative) != self.source:
                self.load(self.relative)
                self.state.setText('The file changed. Review the new source before continuing.')
                return
            if zm.preferred_compiler(self.config,self.tools.root) != self.compiler:
                self.update_compiler()
                self.state.setText('The compiler changed. Review your selection before continuing.')
                return
            line = zm.request(action,self.source,self.entry.currentText().strip(),self.arguments.text())
        except (OSError, ValueError, RuntimeError) as exc:
            self.state.setText(str(exc))
            return
        self.action = action
        self.reply = bytearray()
        self.stopped = ''
        process = self.process = QProcess(self)
        # The bridge uses stdio only. Keep project tools, model keys and API
        # environment variables out of this child. Never invoke a shell.
        env = QProcessEnvironment()
        for key in ('SystemRoot','WINDIR','TMP','TEMP','TMPDIR','LANG','LC_ALL'):
            if key in os.environ:
                env.insert(key,os.environ[key])
        process.setProcessEnvironment(env)
        process.setWorkingDirectory(str(self.compiler.path.parent))
        process.readyReadStandardOutput.connect(self.receive)
        process.readyReadStandardError.connect(lambda: process.readAllStandardError())
        process.finished.connect(self.finish)
        process.errorOccurred.connect(self.failed)
        self.state.setText('Checking source…' if action=='check' else 'Running locally…')
        self.update_buttons()
        self.timer.start(15000)
        process.start(str(self.compiler.path),['bridge'])
        if self.process is process:
            process.write(line)
            process.closeWriteChannel()

    def receive(self):
        if self.process:
            self.reply.extend(bytes(self.process.readAllStandardOutput()))
            if len(self.reply)>2*1024*1024:
                self.abort('The compiler exceeded the output limit.')

    def failed(self, error):
        if self.process and error==QProcess.FailedToStart:
            self.stopped = 'Could not start the selected ZMath compiler.'
            self.finish(-1,QProcess.CrashExit)

    def finish(self, code, status):
        if not self.process:
            return
        self.timer.stop()
        self.receive()
        self.process.deleteLater()
        self.process = None
        self.update_buttons()
        if self.stopped or code or status!=QProcess.NormalExit:
            self.state.setText(self.stopped or f'The compiler exited with code {code}.')
            return
        try:
            ok, message, names = zm.response(self.action, self.reply)
        except ValueError as exc:
            self.state.setText(str(exc))
            return
        if names:
            prior = self.entry.currentText()
            self.entry.clear()
            self.entry.addItems(names)
            self.entry.setCurrentText(prior if prior in names else names[0])
        self.output.setPlainText(message)
        self.state.setText(self.action.title()+(' completed' if ok else ' failed'))
        self.completed.emit(self.relative,self.action,ok)

    def abort(self, message):
        if self.process:
            self.stopped = message
            self.process.kill()

    def reject(self):
        if self.process:
            self.abort('Stopped')
            self.process.waitForFinished(1000)
        super().reject()
