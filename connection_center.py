"""Guided setup. Network work stays off Qt's UI thread and out of conversation history."""
import os
import threading

from PySide6.QtCore import Qt, QUrl, Signal, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QPlainTextEdit, QPushButton, QSpinBox, QTabWidget,
    QVBoxLayout, QWidget)

import github_connector as gh
import github_signin
import ionq_telemetry as ionq
import providers

ASTRA_LABEL = 'OpenAI · GPT-6.3 Astra'
ASTRA_ENV = 'TALKTOAI_ASTRA_API_KEY'


def astra_profile(effort='medium', *, env=ASTRA_ENV):
    return providers.ProviderProfile(ASTRA_LABEL,'https://api.openai.com/v1',providers.ASTRA_MODEL,
        env, cost_tier='paid', supports_vision=True, reasoning_effort=effort,
        max_output_tokens=16384,api_mode='responses')


def verify_astra(pasted,effort):
    profile=astra_profile(effort)
    if pasted:
        if not pasted.isascii() or not pasted.isprintable() or any(c.isspace() for c in pasted):
            raise ValueError('Paste only the key, without spaces.')
        key=pasted
    else:
        try:
            key=providers.api_key(profile)
        except ValueError:
            profile=astra_profile(effort,env='OPENAI_API_KEY')
            key=providers.api_key(profile)
    if providers.ASTRA_MODEL not in providers.list_models(profile,check_key=key):
        raise ValueError('This project did not list GPT-6.3 Astra. Check project access or choose a different model in API profiles.')
    return profile


def install_astra(owner,path,profile,pasted,remember):
    old=next((p for p in owner.provider_profiles if p.label==profile.label),None)
    if old and not (old.is_openai and old.model==providers.ASTRA_MODEL and
                    old.api_key_env in (ASTRA_ENV,'OPENAI_API_KEY')):
        raise ValueError('That profile name is in use. Rename it under API profiles before connecting.')
    if pasted:
        providers.store_api_key(profile,pasted,remember)
    profiles=[p for p in owner.provider_profiles if p is not old]+[profile]
    providers.save_profiles(path,profiles)
    owner.provider_profiles=profiles
    owner.config['active_provider']=profile.label
    owner.write_config()
    from studio import MODEL_ROUTES
    owner.route.setCurrentIndex(MODEL_ROUTES.index('provider'))
    owner.refresh_route_labels()


def label(box,text,title=False):
    widget=QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(True)
    if title:
        font=widget.font()
        font.setBold(True)
        font.setPointSize(15)
        widget.setFont(font)
    box.addWidget(widget)
    return widget


def row(box):
    layout=QHBoxLayout()
    box.addLayout(layout)
    return layout


def button(box,text,action,primary=False):
    widget=QPushButton(text.replace('&','&&'))
    widget.setAutoDefault(False)
    if primary:
        widget.setStyleSheet('QPushButton {color:#061b25;background:#90e4cc;font-weight:600;padding:8px 15px;border-radius:7px;}'
                             'QPushButton:disabled {color:#95aab3;background:#2e4550}')
    widget.clicked.connect(lambda _checked=False: action())
    box.addWidget(widget)
    return widget


def secret(box,text):
    edit=QLineEdit()
    edit.setPlaceholderText(text)
    edit.setAccessibleName(text)
    edit.setMaxLength(600)
    edit.setEchoMode(QLineEdit.Password)
    edit.setInputMethodHints(Qt.ImhHiddenText | Qt.ImhNoPredictiveText)
    box.addWidget(edit,1 if isinstance(box,QHBoxLayout) else 0)
    return edit


class ConnectionCenter(QDialog):
    result=Signal(object,object,object)
    device=Signal(object,str)
    message=Signal(object,str)

    def __init__(self,owner,state,profiles_path,section='github',action=''):
        super().__init__(owner)
        self.owner,self.state,self.profiles_path=owner,state,profiles_path
        self.pending=self.launch=None
        self.page=0
        self.rows=[]
        self.setWindowTitle('Connections · TalkToAi Code')
        self.resize(740,max(510,min(665,owner.screen().availableGeometry().height()-80)))
        box=QVBoxLayout(self)
        box.setContentsMargins(20,16,20,16)
        label(box,'Connections',True)
        label(box,'Sign in with your browser or use a private field. Keep keys out of messages.')
        self.tabs=QTabWidget()
        box.addWidget(self.tabs,1)
        for title,build in [('GitHub',self._github),('OpenAI',self._openai),('IonQ',self._ionq),('More',self._more)]:
            page=QWidget()
            layout=QVBoxLayout(page)
            layout.setContentsMargins(14,12,14,12)
            layout.setSpacing(9)
            build(layout)
            self.tabs.addTab(page,title)
        self.code_row=QWidget()
        line=QHBoxLayout(self.code_row)
        line.setContentsMargins(0,0,0,0)
        self.code=QLineEdit()
        self.code.setReadOnly(True)
        self.code.setAccessibleName('GitHub device code')
        line.addWidget(self.code)
        button(line,'Copy code',lambda: QApplication.clipboard().setText(self.code.text()))
        button(line,'Open GitHub',lambda:self.open_link(github_signin.DEVICE_URL))
        self.code_row.hide()
        box.addWidget(self.code_row)
        footer=row(box)
        self.status=label(footer,'')
        footer.setStretch(0,1)
        self.cancel=button(footer,'Stop',self.stop)
        self.cancel.hide()
        button(footer,'Done',self.accept)
        self.result.connect(self._done,Qt.QueuedConnection)
        self.device.connect(self._approve,Qt.QueuedConnection)
        self.message.connect(self._note,Qt.QueuedConnection)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tabs.setCurrentIndex({'github':0,'openai':1,'ionq':2,'other':3}.get(section,0))
        self._tab_changed()
        if action=='token':
            self.token.setFocus()
            self.status.setText('Use a fine-grained token for selected repositories, or sign in above.')
        elif action in ('browse','check','jobs','status') or action.startswith('compare:'):
            if action.startswith('compare:'):
                self.minimum.setValue(int(action.split(':')[1]))
            self.initial=action
            QTimer.singleShot(0,self._initial)

    def _initial(self):
        if not self.isVisible() or self.pending:
            return
        if self.initial=='check':
            self.check_github()
        elif self.initial=='browse':
            self.connect_github()
        elif self.initial=='jobs':
            if getattr(self.owner,'ionq_key','') or os.environ.get('IONQ_API_KEY'):
                self.jobs()
            else:
                self.ion_key.setFocus()
                self.status.setText('Paste the project key, then choose Check key & jobs.')
        else:
            self.backends(self.initial!='status')

    def _tab_changed(self,*_):
        self.status.setText(('Choose Sign in & browse to see your repositories.',
            'Only OpenAI receives your API access check.',
            'Status and queue comparisons are public. Job details stay in this window.',
            'Choose the service you need.')[self.tabs.currentIndex()])

    def open_link(self,url):
        if not QDesktopServices.openUrl(QUrl(url)):
            self.status.setText('Open this address in your browser · '+url)

    def _start(self,note,fn,success):
        if self.pending:
            return
        job=self.pending=threading.Event()
        self.on_success=success
        self.tabs.setEnabled(False)
        self.cancel.show()
        self.status.setText(note)
        def work():
            try:
                data,error=fn(job),None
            except InterruptedError:
                data,error=None,'Stopped.'
            except (ValueError,RuntimeError) as exc:
                data,error=None,str(exc)[:260]
            except Exception:
                data,error=None,'No response. Check your connection and try again.'
            if not job.is_set():
                try:
                    self.result.emit(job,data,error)
                except RuntimeError:
                    pass
        threading.Thread(target=work,daemon=True).start()

    def _note(self,job,text):
        if job is self.pending:
            self.status.setText(text)

    def _approve(self,job,code):
        if job is self.pending:
            self.code.setText(code)
            self.code_row.show()
            self.status.setText('Enter the code on github.com and approve access. Return here when finished.')
            self.open_link(github_signin.DEVICE_URL)

    def _done(self,job,data,error):
        if job is not self.pending:
            return
        callback=self.on_success
        self._reset()
        if error:
            self.status.setText(error)
            return
        try:
            callback(data)
        except (ValueError,RuntimeError,OSError) as exc:
            self.status.setText(str(exc)[:260])

    def _reset(self):
        self.pending=self.on_success=None
        self.tabs.setEnabled(True)
        self.cancel.hide()
        self.code.clear()
        self.code_row.hide()

    def stop(self):
        if self.pending:
            self.pending.set()
            self._reset()
            self.status.setText('Stopped. You can try again.')

    def done(self,code):
        self.stop()
        for field in (self.token,self.ai_key,self.ion_key):
            field.clear()
        super().done(code)


    def _github(self,box):
        self.gh_title=label(box,'Work with your repositories',True)
        if getattr(self.owner,'github_login',''):
            self.gh_title.setText('Connected as @'+self.owner.github_login)
        label(box,'Sign in on github.com without making a token. Or create one there, choose repositories and paste it below.')
        actions=row(box)
        button(actions,'Sign in & browse',self.connect_github,True)
        button(actions,'Create a token ↗',lambda:self.open_link('https://github.com/settings/personal-access-tokens/new'))
        button(actions,'Clear session',self.clear_github)
        line=row(box)
        self.token=secret(line,'Optional · GitHub token for selected repositories')
        self.token.returnPressed.connect(self.use_token)
        button(line,'Verify token',self.use_token)
        line=row(box)
        self.search=QLineEdit()
        self.search.setPlaceholderText('Filter loaded repositories by name or language')
        self.search.textChanged.connect(self.filter_rows)
        line.addWidget(self.search,1)
        self.more=button(line,'Load more',lambda:self.load_page(self.page+1))
        self.more.setEnabled(False)
        self.empty=label(box,'Your repositories will appear here.\n\nTry “Check latest build” to see what passed, or “Draft a better README” to start a local edit for review.')
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet('QLabel {padding:14px;color:#b1cada;background:#162734;border-radius:8px;}')
        box.setStretchFactor(self.empty,1)
        self.repos=QListWidget()
        self.repos.setAccessibleName('Repositories')
        box.addWidget(self.repos,1)
        self.repos.hide()
        actions=row(box)
        self.repo_action=QComboBox()
        self.repo_action.setAccessibleName('Repository action')
        for name,key in [('Inspect repository','check'),('Check latest build','workflow'),
                         ('Find a failed build','failed_workflow'),('Open a local copy in Code','open'),
                         ('Build in Code','build'),('Draft a better README','readme'),
                         ('List issues','issues'),('List pull requests','pulls'),('Check latest release','release')]:
            self.repo_action.addItem(name,key)
        actions.addWidget(self.repo_action,1)
        self.go=button(actions,'Continue in Studio',self.run_repo,True)
        self.go.setEnabled(False)
        self.repos.currentRowChanged.connect(self.selection)

    def connect_github(self):
        token=getattr(self.owner,'github_token','')
        self._start('Checking your GitHub sign-in…',lambda job:github_signin.connect(
            self.state,job,lambda note:self.message.emit(job,note),
            lambda code:self.device.emit(job,code),token),self._connected)

    def check_github(self):
        current=getattr(self.owner,'github_token','')
        def check(job):
            token=current or gh.signed_in_token(interactive=False)
            if not token:
                raise ValueError('No active session found. Choose Sign in & browse to connect GitHub.')
            return token,github_signin.account_name(token)
        def checked(result):
            self.owner.github_token,self.owner.github_login=result
            self.gh_title.setText('Connected as @'+result[1])
            self.status.setText('GitHub verified. Choose Sign in & browse to load repositories.')
        self._start('Checking GitHub access…',check,checked)

    def use_token(self):
        token=self.token.text().strip()
        self.token.clear()
        if not gh.TOKEN.fullmatch(token):
            self.status.setText('Paste the complete token, or choose Sign in & browse.')
            return
        self._start('Verifying with GitHub…',lambda job:(token,github_signin.account_name(token)),self._connected)

    def clear_github(self):
        self.owner.github_token=self.owner.github_login=''
        self.gh_title.setText('Work with your repositories')
        self.rows.clear()
        self.page=0
        self.repos.clear()
        self.repos.hide()
        self.empty.show()
        self.search.clear()
        self.token.clear()
        self.more.setEnabled(False)
        self.status.setText('Session cleared. GitHub CLI sign-in is managed separately.')

    def _connected(self,result):
        self.clear_github()
        self.owner.github_token,self.owner.github_login=result
        self.gh_title.setText('Connected as @'+self.owner.github_login)
        self.load_page(1)

    def load_page(self,page):
        token=self.owner.github_token
        def update(rows):
            self.page=page
            seen={r['name'] for r in self.rows}
            for item in rows:
                if item['name'] in seen:
                    continue
                seen.add(item['name'])
                self.rows.append(item)
                access='Private' if item['private'] else 'Public'
                self.repos.addItem(f"{item['name']}   ·   {item['language']}   ·   {access}")
            self.more.setEnabled(len(rows)==50 and page<1000)
            self.repos.setVisible(bool(self.rows))
            self.empty.setVisible(not self.rows)
            self.filter_rows()
        self._start('Getting your repositories…',lambda job:gh.repositories(token,page=page),update)

    def selection(self,i):
        self.go.setEnabled(0<=i<len(self.rows) and not self.repos.item(i).isHidden())

    def filter_rows(self,*_):
        term=self.search.text().strip().casefold()
        visible=0
        for i in range(self.repos.count()):
            item=self.repos.item(i)
            item.setHidden(term not in item.text().casefold())
            visible+=int(not item.isHidden())
        if self.page:
            self.status.setText(f'{visible} of {len(self.rows)} repositories shown. Choose one and an action.'
                if self.rows else 'No accessible repositories. Check your GitHub permissions.')
        i=self.repos.currentRow()
        if i>=0 and self.repos.item(i).isHidden():
            self.repos.setCurrentRow(-1)
        self.selection(self.repos.currentRow())

    def run_repo(self):
        i=self.repos.currentRow()
        if 0<=i<len(self.rows) and not self.repos.item(i).isHidden():
            self.launch=('repo',self.repo_action.currentData(),self.rows[i]['url'],self.repo_action.currentText())
            self.accept()

    def handoff(self,key):
        self.launch=(key,)
        self.accept()

    def _openai(self,box):
        label(box,'GPT-6.3 Astra',True)
        label(box,'Use an OpenAI API project with access to Astra. ChatGPT subscriptions and API billing are separate.')
        line=row(box)
        button(line,'Get an API key ↗',lambda:self.open_link('https://platform.openai.com/api-keys'))
        button(line,'Model details ↗',lambda:self.open_link('https://developers.openai.com/api/docs/models/gpt-6.3-astra'))
        button(line,'All API profiles',lambda:self.handoff('providers'))
        self.ai_key=secret(box,'OpenAI project key · leave blank to check your existing key')
        self.remember=QCheckBox('Remember this key in the system keyring')
        box.addWidget(self.remember)
        line=row(box)
        label(line,'Reasoning effort')
        self.effort=QComboBox()
        self.effort.setAccessibleName('Astra reasoning effort')
        for name,value in [('Low','low'),('Medium','medium'),('High','high'),('Extra high','xhigh'),('Max','max')]:
            self.effort.addItem(name,value)
        self.effort.setCurrentIndex(1)
        line.addWidget(self.effort,1)
        label(box,'Check access reads the model list only. Check & use switches Studio to the paid API. Future messages and attachments on this route go to OpenAI. Higher effort can take longer and cost more.')
        line=row(box)
        button(line,'Check access',lambda:self.astra(False))
        button(line,'Check & use Astra',lambda:self.astra(True),True)
        box.addStretch(1)

    def astra(self,activate):
        key=self.ai_key.text().strip()
        effort=self.effort.currentData()
        remember=self.remember.isChecked()
        def checked(profile):
            if activate:
                try:
                    install_astra(self.owner,self.profiles_path,profile,key,remember)
                except (OSError,ImportError,RuntimeError) as exc:
                    raise ValueError('Could not save the profile. Try a session key or open All API profiles.') from exc
                self.ai_key.clear()
                self.status.setText('Studio now uses GPT-6.3 Astra · '+self.effort.currentText()+' effort. No prompt sent.')
            else:
                self.status.setText('GPT-6.3 Astra is listed. No prompt sent. Your active model is unchanged.')
        self._start('Checking the OpenAI model list…',lambda job:verify_astra(key,effort),checked)


    def _ionq(self,box):
        label(box,'IonQ Quantum Cloud',True)
        label(box,'Compare reported queues and read job status. This panel never submits circuits.')
        line=row(box)
        label(line,'At least')
        self.minimum=QSpinBox()
        self.minimum.setRange(1,100000)
        self.minimum.setSuffix(' qubits')
        self.minimum.setAccessibleName('Minimum qubits')
        line.addWidget(self.minimum)
        button(line,'Compare QPUs',lambda:self.backends(True),True)
        button(line,'All backends',lambda:self.backends(False))
        button(line,'IonQ portal ↗',lambda:self.open_link('https://cloud.ionq.com/'))
        self.readout=QPlainTextEdit()
        self.readout.setAccessibleName('IonQ report')
        self.readout.setReadOnly(True)
        self.readout.setPlaceholderText('Public backend status works without a key. Use a project key below to view your jobs.')
        box.addWidget(self.readout,1)
        self.telemetry=QCheckBox('Include public backend status in Quantum Zero chats')
        self.telemetry.setChecked(self.owner.config.get('ionq_chat_telemetry') is True)
        self.telemetry.toggled.connect(self.owner.set_ionq_telemetry)
        box.addWidget(self.telemetry)
        line=row(box)
        self.ion_key=secret(line,'Optional · IonQ key for this session')
        self.ion_key.returnPressed.connect(self.jobs)
        button(line,'Check key & jobs',self.jobs)
        button(line,'Clear session',self.clear_ionq)
        line=row(box)
        self.job=QComboBox()
        self.job.setEditable(True)
        self.job.setInsertPolicy(QComboBox.NoInsert)
        self.job.setAccessibleName('IonQ job')
        self.job.lineEdit().setPlaceholderText('Choose a recent job or enter its UUID')
        self.job.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        line.addWidget(self.job,1)
        button(line,'Refresh job',self.refresh_job)

    def backends(self,compare):
        minimum=self.minimum.value() if compare else None
        def show(report):
            self.readout.setPlainText(report)
            self.status.setText('Live public snapshot. Queue times can change.')
        self._start('Reading IonQ availability…',
                    lambda job:ionq.backend_report(refresh=True,minimum=minimum),show)

    def clear_ionq(self):
        self.owner.ionq_key=''
        self.ion_key.clear()
        self.job.clear()
        self.job.clearEditText()
        self.readout.clear()
        self.status.setText('Cleared this session. Environment settings are unchanged.')

    def jobs(self):
        key=self.ion_key.text().strip() or getattr(self.owner,'ionq_key','')
        self.ion_key.clear()
        def show(rows):
            self.owner.ionq_key=key
            self.job.clear()
            self.job.clearEditText()
            for uid,state,backend,when in rows:
                self.job.addItem(f'{state} · {backend} · {uid}',uid)
            self.readout.setPlainText('\n\n'.join(
                f'{state} · {backend} · {when}\n{uid}' for uid,state,backend,when in rows)
                or 'No recent jobs for this project.')
            self.status.setText('Project access verified. Showing up to eight recent jobs.')
        self._start('Checking IonQ project access…',lambda job:ionq.recent_jobs(key),show)

    def refresh_job(self):
        uid=self.job.currentText().strip()
        if self.job.currentIndex()>=0 and uid==self.job.itemText(self.job.currentIndex()):
            uid=self.job.currentData()
        pasted=self.ion_key.text().strip()
        key=pasted or getattr(self.owner,'ionq_key','')
        self.ion_key.clear()
        def show(text):
            if pasted:
                self.job.clear()
                self.job.setEditText(uid)
            self.owner.ionq_key=key
            self.readout.setPlainText(text)
            self.status.setText('Job refreshed. Showing status and timing only.')
        self._start('Reading IonQ job status…',lambda job:ionq.job_report(uid,key),show)

    def _more(self,box):
        label(box,'Other connections',True)
        for title,key in [('Connect to a server','server'),('Saved SSH connections','ssh'),
                          ('Connect Gmail','gmail'),('Manage API profiles','providers'),
                          ('More integrations','plugins')]:
            button(box,title,lambda key=key:self.handoff(key))
        box.addStretch(1)
