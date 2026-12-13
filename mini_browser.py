"""Isolated, on-demand browser for reading pages and drafting a question in Studio."""
import json
import queue
import re
import threading
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap, QShortcut, QKeySequence, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPlainTextEdit, QPushButton, QSizePolicy, QTabWidget, QVBoxLayout, QWidget)

from browser_tools import BrowserTools, web_url


def page_address(value):
    value = value.strip()
    if not value or len(value) > 4096 or re.search(r'[\s\\\x00-\x1f]', value):
        return ''
    if '://' not in value and re.match(r'^(?:localhost\b|[\w-]+\.)', value, re.I):
        value = 'https://' + value
    try:
        return value if web_url(value) else ''
    except ValueError:
        return ''


def _browse(root, browser, commands, stop, deliver):
    """All calls into a Playwright instance stay on its owning thread."""
    engine = BrowserTools(root, stop, browser_name=browser, mode='headless')
    try:
        while not stop.is_set():
            job = commands.get()
            if job is None or stop.is_set():
                return
            action, target = job
            try:
                result = json.loads(engine.execute(action, target))
                url = page_address(result.get('url', ''))
                if not url:
                    raise ValueError('No web page available.')
                preview = engine.local_preview(full_size=True)
                if engine.observed_page is not engine.page or engine.page.url != url:
                    raise ValueError('Page changed.')
                result['preview'] = preview
            except InterruptedError:
                return
            except Exception:
                # Browser exceptions may expose private URLs or form values.
                result = {'error': 'Couldn’t load that page. Check the address, connection and installed browser.'}
            if not stop.is_set():
                deliver(stop, result)
    finally:
        engine.close()


class MiniBrowser(QDialog):
    result = Signal(object, object)
    add_url = Signal(str)

    def __init__(self, parent, root, browser):
        super().__init__(parent)
        self.setWindowTitle('Mini browser · TalkToAi Code')
        self.resize(920, 670)
        self.root, self.browser = root, browser
        self.token = self.worker = self.commands = None
        self.url = ''
        self.image = QPixmap()
        self.busy = False
        self.result.connect(self.receive, Qt.QueuedConnection)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)

        def button(row, label, slot, hint):
            control = QPushButton(label)
            control.setAutoDefault(False)
            control.setToolTip(hint)
            control.setAccessibleName(hint)
            control.clicked.connect(slot)
            row.addWidget(control)
            return control

        back = button(toolbar,'←',lambda:self.navigate('back'),'Back')
        forward = button(toolbar,'→',lambda:self.navigate('forward'),'Forward')
        refresh = button(toolbar,'↻',lambda:self.navigate('reload'),'Reload page')
        self.address = QLineEdit()
        self.address.setPlaceholderText('Enter a website address, for example talktoai.org')
        self.address.setAccessibleName('Website address')
        self.address.returnPressed.connect(self.go)
        toolbar.addWidget(self.address, 1)
        self.go_button = button(toolbar,'Go',self.go,'Open website')
        self.stop_button = button(toolbar,'Stop',self.end_session,'Stop loading and close this isolated session')
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setWordWrap(True)
        self.view.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        self.view.setStyleSheet('background:#0c141e; color:#bbd1e5; padding:6px; border-radius:8px')
        self.tabs.addTab(self.view, 'Page')
        self.reader = QPlainTextEdit()
        self.reader.setReadOnly(True)
        reading = QWidget()
        reader_box = QVBoxLayout(reading)
        find_row = QHBoxLayout()
        self.search_text = QLineEdit()
        self.search_text.setAccessibleName('Find in reader')
        self.search_text.setPlaceholderText('Find in this page · Ctrl+F')
        self.search_text.setMaxLength(250)
        self.search_text.setClearButtonEnabled(True)
        find_row.addWidget(self.search_text,1)
        self.match_count = QLabel()
        find_row.addWidget(self.match_count)
        button(find_row,'↑',lambda:self.find_text(True),'Previous match')
        button(find_row,'↓',self.find_text,'Next match')
        reader_box.addLayout(find_row)
        reader_box.addWidget(self.reader,1)
        self.tabs.addTab(reading,'Reader')
        self.search_text.textChanged.connect(self._start_search)
        self.search_text.returnPressed.connect(self.find_text)
        QShortcut(QKeySequence.StandardKey.Find,self,activated=self._focus_reader)
        QShortcut(QKeySequence('F3'),self,activated=self.find_text)
        QShortcut(QKeySequence('Shift+F3'),self,activated=lambda:self.find_text(True))
        links_tab = QWidget()
        links_box = QVBoxLayout(links_tab)
        self.find = QLineEdit()
        self.find.setPlaceholderText('Filter links by name or domain')
        self.find.textChanged.connect(self.filter_links)
        links_box.addWidget(self.find)
        self.links = QListWidget()
        self.links.itemActivated.connect(lambda item:self.open_url(item.data(Qt.UserRole)))
        links_box.addWidget(self.links)
        links_box.addWidget(QLabel('Double-click a link or press Enter to follow it here.'))
        self.tabs.addTab(links_tab,'Links')
        footer = QHBoxLayout()
        layout.addLayout(footer)
        up = button(footer,'↑ Page',lambda:self.navigate('scroll','up'),'Scroll page up')
        down = button(footer,'↓ Page',lambda:self.navigate('scroll','down'),'Scroll page down')
        footer.addStretch()
        self.draft = button(footer,'Add link to draft',self.share,'Add the page URL without its query or fragment')
        self.draft.setStyleSheet('background:#83e0d0; color:#091a22; font-weight:600')
        self.navigation = [back, forward, refresh, up, down, self.draft, self.links]
        self.reset_view()

    def reset_view(self):
        self.url = ''
        self.image = QPixmap()
        self.view.setText('Browse a site in an isolated session.\n\nUse Reader for text and Links to follow a link.\n'
                          'Only the address goes into your draft when you choose Add link.')
        self.reader.clear()
        self.search_text.clear()
        self.links.clear()
        self.find.clear()
        self.tabs.setTabText(2,'Links')
        self.tabs.setCurrentIndex(0)
        self.status.setText('Mini browser  ·  Separate from signed-in tabs  ·  Form fields masked in preview')
        self.set_busy(False)

    def set_busy(self, busy):
        self.busy = busy
        for control in self.navigation:
            control.setEnabled(bool(self.url) and not busy)
        self.go_button.setEnabled(not busy)
        self.address.setReadOnly(busy)
        self.stop_button.setEnabled(busy)

    def go(self):
        self.open_url(self.address.text())

    def open_url(self, text):
        url = page_address(text)
        if not url:
            self.status.setText('Enter an HTTP or HTTPS address without a username or password.')
            return
        self.address.setText(url)
        self.tabs.setCurrentIndex(0)
        self.navigate('open',url)

    def navigate(self, action, target=''):
        if self.busy:
            return
        if self.token is None:
            self.commands = queue.Queue()
            self.token = threading.Event()
            self.worker = threading.Thread(target=_browse, daemon=True, args=(
                self.root, self.browser, self.commands, self.token, self.result.emit))
            self.worker.start()
        self.set_busy(True)
        self.status.setText('Loading page…')
        self.commands.put((action, target))

    def receive(self, token, data):
        if token is not self.token or token.is_set():
            return
        if data.get('error'):
            self.reset_view()
            self.status.setText(data['error'])
            return
        self.url = data['url']
        self.address.setText(self.url)
        self.address.setCursorPosition(0)
        host = urlsplit(self.url).hostname
        title = ' '.join(data.get('title','').split())[:100]
        footer = '  ·  End of page' if data.get('at_end') else ''
        self.status.setText(f'{host}  ·  {title}{footer}')
        self.image = QPixmap()
        if data.get('preview'):
            self.image.loadFromData(data['preview'],'JPEG')
        self.show_image()
        text = data.get('page','')
        self.reader.setPlainText(text.split('\n\nVisible page text\n',1)[-1].strip())
        self.search_text.clear()
        self.links.clear()
        self.find.clear()
        seen = set()
        for link in data.get('links',[]):
            address = page_address(link.get('url',''))
            if address and address not in seen:
                item = QListWidgetItem(f"{urlsplit(address).hostname}   ·   {link['title'][:150]}")
                item.setData(Qt.UserRole, address)
                item.setToolTip(address)
                self.links.addItem(item)
                seen.add(address)
        self.tabs.setTabText(2, f'Links ({len(seen)})')
        self.set_busy(False)

    def _focus_reader(self):
        self.tabs.setCurrentIndex(1)
        self.search_text.setFocus()
        self.search_text.selectAll()

    def _start_search(self):
        self.reader.moveCursor(QTextCursor.Start)
        self.match_count.clear()
        if self.search_text.text():
            self.find_text()

    def find_text(self, backwards=False):
        self.tabs.setCurrentIndex(1)
        query=self.search_text.text()
        if not query:
            self._focus_reader()
            return
        flags=QTextDocument.FindBackward if backwards else QTextDocument.FindFlags()
        if not self.reader.find(query,flags):
            self.reader.moveCursor(QTextCursor.End if backwards else QTextCursor.Start)
            if not self.reader.find(query,flags):
                self.match_count.setText('No matches')
                return
        cursor=self.reader.textCursor()
        self.match_count.setText(f'Line {cursor.blockNumber()+1}')
        self.reader.centerCursor()

    def filter_links(self, query):
        for i in range(self.links.count()):
            item = self.links.item(i)
            item.setHidden(query.casefold() not in item.text().casefold())

    def show_image(self):
        if self.image.isNull():
            self.view.setText('No page image available. Open Reader or Links.')
        else:
            self.view.setPixmap(self.image.scaled(self.view.contentsRect().size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.image.isNull():
            self.show_image()

    def share(self):
        if self.url and not self.busy:
            self.add_url.emit(urlsplit(self.url)._replace(query='', fragment='').geturl())
            self.close()

    def end_session(self):
        if self.token is not None:
            self.token.set()
            self.commands.put(None)
            self.token = None
        self.reset_view()

    def done(self, result):
        self.end_session()
        self.address.clear()
        super().done(result)
