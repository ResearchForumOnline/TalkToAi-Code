"""Explicit optional cloud providers; local inference stays the default."""
import threading
from providers import ASTRA_MODEL, OPENAI_MODELS, supports_max
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QComboBox, QLineEdit, QSpinBox, QCheckBox, QPushButton, QWidget, QScrollArea)
from providers import ANTHROPIC_URL, EFFORT_URLS, RESPONSES_URLS, ProviderProfile, save_profiles, store_api_key, forget_api_key, list_models, vault_status, validate_cost_policy


class ProviderDialog(QDialog):
    probe_finished=Signal(object)

    def __init__(self, owner, profiles_path):
        super().__init__(owner)
        self.owner=owner;self.profiles_path=profiles_path;self.original=None;self.probing=False
        self.setWindowTitle('Private API vault & models');self.resize(880,min(780,owner.screen().availableGeometry().height()-80))
        layout=QVBoxLayout(self)
        intro=QLabel('Connect your own model API. API tasks send conversation, project context and tool results to the selected provider. Enable fallback only for profiles allowed to receive task content. Free-only routing uses OpenRouter free models and self-hosted endpoints.')
        intro.setWordWrap(True);layout.addWidget(intro)
        links=QLabel('Keys and limits: <a href="https://console.groq.com/docs/rate-limits">Groq</a>  |  <a href="https://ai.google.dev/gemini-api/docs/rate-limits">Gemini</a>  |  <a href="https://openrouter.ai/docs/api-reference/limits">OpenRouter</a>  |  <a href="https://inference-docs.cerebras.ai/support/rate-limits">Cerebras</a>');links.setOpenExternalLinks(True);links.setWordWrap(True);layout.addWidget(links)
        meta_link=QLabel('Meta Model API: <a href="https://dev.meta.ai/docs/sdks">setup and compatibility</a>');meta_link.setOpenExternalLinks(True);layout.addWidget(meta_link)
        self.preset=QComboBox();self.preset.addItems(['Choose a provider preset…','OpenAI API','Groq API','Local compatible server (LM Studio)','Custom compatible API','OpenRouter free models','Gemini compatible API','Cerebras API','Meta Model API (Muse Spark)','DeepSeek API','Mistral API','xAI API','Claude API (Anthropic)'])
        self.preset.currentIndexChanged.connect(self.apply_preset);layout.addWidget(self.preset)
        row=QHBoxLayout();left=QVBoxLayout();left.addWidget(QLabel('Saved profiles'));self.listing=QListWidget();left.addWidget(self.listing);row.addLayout(left,1)
        scroll=QScrollArea();scroll.setWidgetResizable(True);form_widget=QWidget();form=QVBoxLayout(form_widget);scroll.setWidget(form_widget);row.addWidget(scroll,2);layout.addLayout(row,1)
        self.label=QLineEdit();self.url=QLineEdit();self.model=QComboBox();self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert);self.model.setPlaceholderText('Choose a model for Chat or Code')
        self.model.lineEdit().setPlaceholderText('Fetch models or type a model ID')
        self.env=QLineEdit();self.key=QLineEdit();self.key.setEchoMode(QLineEdit.Password);self.key.setPlaceholderText('Paste your key here, or use the environment variable')
        self.tokens=QSpinBox();self.tokens.setRange(256,32768);self.tokens.setValue(2048);self.tokens.setSingleStep(256)
        self.protocol=QComboBox()
        for title, value in (('Automatic','auto'),('Responses','responses'),('Chat Completions','chat_completions')):
            self.protocol.addItem(title,value)
        self.effort=QComboBox()
        for title, value in (('Model default',''),('Low','low'),('Medium','medium'),('High','high'),('Extra high','xhigh'),('Max (Astra 6.3 or Claude)','max')):
            self.effort.addItem(title,value)
        for title,widget in [('Profile name',self.label),('Base URL',self.url),('Model (type a model ID or fetch the list)',self.model),('API key environment variable (optional)',self.env),('API key (never shown again)',self.key),('Output-token limit per model response',self.tokens)]:
            form.addWidget(QLabel(title));form.addWidget(widget)
        self.remember=QCheckBox('Remember pasted key in the system credential store');form.addWidget(self.remember)
        self.fallback=QCheckBox('Allow automatic fallback and send task context to other enabled profiles');form.addWidget(self.fallback)
        self.free_only=QCheckBox('Require free-only routing: OpenRouter free models or my self-hosted endpoints');form.addWidget(self.free_only)
        self.cost_tier=QComboBox();self.cost_tier.addItems(['unknown','free','self_hosted','paid']);form.addWidget(QLabel('My account/model cost tier (verify in provider console)'));form.addWidget(self.cost_tier)
        self.vision=QCheckBox('This selected model accepts screenshots / vision inputs');form.addWidget(self.vision)
        form.addWidget(QLabel('API protocol (OpenAI and xAI)'));form.addWidget(self.protocol)
        effort_hint=QLabel('Model default follows the Effort setting in the main window. A level chosen here always applies to this profile.')
        effort_hint.setWordWrap(True);effort_hint.setObjectName('muted');form.addWidget(effort_hint)
        form.addWidget(QLabel('Reasoning effort (model-dependent)'));form.addWidget(self.effort)
        self.url.textChanged.connect(self.refresh_protocol_controls)
        self.model.currentTextChanged.connect(self.refresh_protocol_controls)
        self.refresh_protocol_controls()
        self.priority=QSpinBox();self.priority.setRange(0,1000);self.priority.setValue(100);form.addWidget(QLabel('Fallback order (lower numbers first)'));form.addWidget(self.priority)
        self.default_api=QCheckBox('Use this API profile by default when I next open the app');form.addWidget(self.default_api)
        fine=QLabel('Chat works with text models. Computer and coding actions need a model with function calling. Session keys expire when you quit. Remembered keys use your operating system’s credential storage. The token limit applies to each response. A task can make several billable requests.');fine.setWordWrap(True);fine.setObjectName('muted');form.addWidget(fine)
        self.status=QLabel('Select a provider above, add your own key if required and fetch available models.');self.status.setWordWrap(True);self.status.setTextFormat(Qt.PlainText);form.addWidget(self.status)
        actions=QHBoxLayout();layout.addLayout(actions)
        self.buttons={}
        for label,callback in [('New',self.new_profile),('Save profile',self.save_profile),('Fetch models',self.probe),('Use selected API',self.use_profile),('Forget saved key',self.forget_key),('Remove',self.remove_profile),('Close',self.accept)]:
            button=QPushButton(label);button.clicked.connect(callback);actions.addWidget(button);self.buttons[label]=button
        self.listing.currentRowChanged.connect(self.load_selected);self.probe_finished.connect(self.finish_probe)
        self.reload()

    def reload(self):
        self.listing.blockSignals(True);self.listing.clear()
        for profile in self.owner.provider_profiles:
            item=QListWidgetItem(profile.label+'\n'+profile.model);item.setData(Qt.UserRole,profile.label);self.listing.addItem(item)
        self.listing.blockSignals(False)

    def new_profile(self):
        if self.probing:return
        self.original=None;self.listing.setCurrentRow(-1);self.label.clear();self.url.clear();self.model.clear();self.env.clear();self.key.clear();self.remember.setChecked(False);self.default_api.setChecked(False);self.fallback.setChecked(False);self.free_only.setChecked(False);self.cost_tier.setCurrentText("unknown");self.priority.setValue(100);self.vision.setChecked(False)
        self.tokens.setValue(2048);self.protocol.setCurrentIndex(0);self.effort.setCurrentIndex(0)

    def refresh_protocol_controls(self):
        url = self.url.text().strip().rstrip('/')
        self.protocol.setEnabled(not self.probing and url in RESPONSES_URLS)
        self.effort.setEnabled(not self.probing and url in EFFORT_URLS)
        self.effort.model().item(self.effort.findData('max')).setEnabled(
            supports_max(url, self.model.currentText().strip()))

    def apply_preset(self,index):
        if index==0 or self.probing:return
        self.new_profile()
        if index==1:
            self.label.setText('OpenAI');self.url.setText('https://api.openai.com/v1');self.env.setText('OPENAI_API_KEY')
            self.model.addItems(OPENAI_MODELS)
            self.model.setEditText('gpt-6.2-sol');self.tokens.setValue(16384);self.vision.setChecked(True)
            self.cost_tier.setCurrentText('paid')
            self.status.setText('Choose GPT-6.3 Astra for coding, vision and research, or keep GPT-6.2 Sol. Fetch models checks access without generating a reply. Automatic uses the Responses API.')
        elif index==2:
            self.label.setText('Groq');self.url.setText('https://api.groq.com/openai/v1');self.env.setText('GROQ_API_KEY');self.model.setEditText('llama-3.3-70b-versatile')
            self.status.setText('Use your own Groq API key from console.groq.com/keys. The suggested model supports tools; Fetch models refreshes your account’s available IDs. Save, then Use selected API to run Chat and Code tasks here. Saving and fetching models make no generation request.')
        elif index==3:
            self.label.setText('Local compatible');self.url.setText('http://127.0.0.1:1234/v1');self.cost_tier.setCurrentText('self_hosted');self.status.setText('Start your local compatible server, then fetch models. No cloud API is configured by this preset.')
        elif index==5:
            self.label.setText('OpenRouter free');self.url.setText('https://openrouter.ai/api/v1');self.env.setText('OPENROUTER_API_KEY');self.cost_tier.setCurrentText('free');self.model.setEditText('openrouter/free');self.free_only.setChecked(True)
            self.status.setText('openrouter/free automatically selects an available free model with the requested capabilities. Fetch models lists only free IDs. Zero-price request ceilings apply; quota exhaustion stops or uses an approved free/self-hosted fallback. Your own OpenRouter key is required; no guaranteed allowance is included.')
        elif index==6:
            self.label.setText('Gemini');self.url.setText('https://generativelanguage.googleapis.com/v1beta/openai');self.env.setText('GEMINI_API_KEY');self.status.setText('Fetch models and verify free-tier eligibility in Google AI Studio. Some models or features require billing.')
        elif index==7:
            self.label.setText('Cerebras');self.url.setText('https://api.cerebras.ai/v1');self.env.setText('CEREBRAS_API_KEY');self.status.setText('Fetch models and verify free-tier quotas in your Cerebras console. Compatible streaming and tools depend on the selected model.')
        elif index==8:
            self.label.setText('Meta');self.url.setText('https://api.meta.ai/v1');self.env.setText('MODEL_API_KEY');self.model.setEditText('muse-spark-1.3')
            self.status.setText('Use your own Meta Model API account/key. This preset uses the documented Chat Completions endpoint; verify model access and billing in Meta’s console. A free allowance is not assumed. Saved profile metadata contains no API key.')
        elif index==9:
            self.label.setText('DeepSeek');self.url.setText('https://api.deepseek.com');self.env.setText('DEEPSEEK_API_KEY')
            self.model.setEditText('deepseek-flash');self.status.setText('Fetch models using your own DeepSeek key. The current direct models use non-thinking mode for tool calls.')
        elif index==10:
            self.label.setText('Mistral');self.url.setText('https://api.mistral.ai/openai/v1');self.env.setText('MISTRAL_API_KEY')
            self.status.setText('Fetch models using your own Mistral API key and choose a model with function-tool support.')
        elif index==11:
            self.label.setText('xAI');self.url.setText('https://api.x.ai/v1');self.env.setText('XAI_API_KEY')
            self.model.setEditText('grok-4.7');self.tokens.setValue(8192);self.vision.setChecked(True)
            self.status.setText('Use your xAI key and fetch models to check access. Automatic mode uses Responses for function tools and screenshots.')
        elif index==12:
            self.label.setText('Claude');self.url.setText(ANTHROPIC_URL);self.env.setText('ANTHROPIC_API_KEY')
            self.model.addItems(['claude-opus-5-5','claude-sonnet-5-5','claude-haiku-5-5','claude-fable-5-2'])
            self.model.setEditText('claude-opus-5-5');self.tokens.setValue(16384);self.vision.setChecked(True)
            self.cost_tier.setCurrentText('paid')
            self.status.setText('Use your own Claude API key from the Claude Console and fetch models to check access. The app uses the Messages API with adaptive thinking; Effort sets how much the model thinks. Saving makes no generation request.')
        else:self.status.setText('Enter your Chat Completions endpoint and a text model. For computer and coding actions, select a model with function calling.')

    def load_selected(self,row):
        if row<0:return
        label=self.listing.item(row).data(Qt.UserRole)
        profile=next(p for p in self.owner.provider_profiles if p.label==label)
        self.original=profile;self.label.setText(profile.label);self.url.setText(profile.base_url);self.model.clear();self.model.setEditText(profile.model);self.env.setText(profile.api_key_env);self.key.clear();self.tokens.setValue(profile.max_output_tokens)
        self.remember.setChecked(False);self.default_api.setChecked(self.owner.config.get('preferred_route')=='provider' and self.owner.config.get('active_provider')==profile.label)
        self.fallback.setChecked(profile.fallback_enabled);self.cost_tier.setCurrentText(profile.cost_tier);self.priority.setValue(profile.priority);self.vision.setChecked(profile.supports_vision)
        self.free_only.setChecked(profile.free_only)
        self.protocol.setCurrentIndex(self.protocol.findData(profile.api_mode));self.effort.setCurrentIndex(self.effort.findData(profile.reasoning_effort))
        if profile.is_openai:
            self.model.addItems(OPENAI_MODELS)
            self.model.setEditText(profile.model)
        newer=' GPT-6.3 Astra is available in the model menu.' if profile.is_openai and profile.model!=ASTRA_MODEL else ''
        self.status.setText('Saved profile. '+vault_status(profile)+'. Keys are not displayed.'+newer)

    def profile(self,listing=False):
        return ProviderProfile(self.label.text(),self.url.text(),self.model.currentText() or ('__model_listing__' if listing else ''),self.env.text(),max_output_tokens=self.tokens.value(),fallback_enabled=self.fallback.isChecked(),cost_tier=self.cost_tier.currentText(),priority=self.priority.value(),supports_vision=self.vision.isChecked(),free_only=self.free_only.isChecked(),api_mode=self.protocol.currentData() if self.protocol.isEnabled() else 'auto',reasoning_effort=self.effort.currentData() if self.effort.isEnabled() else '')

    def save_profile(self):
        if self.probing:return
        try:
            profile=self.profile()
            validate_cost_policy(profile)
            if self.key.text():store_api_key(profile,self.key.text(),self.remember.isChecked());self.key.clear()
            old=self.original.label if self.original else None
            profiles=[p for p in self.owner.provider_profiles if p.label not in (old,profile.label)]+[profile]
            save_profiles(self.profiles_path,profiles);self.owner.provider_profiles=profiles
            active=self.owner.config.get('active_provider')
            if self.default_api.isChecked():
                self.owner.config.update(active_provider=profile.label,preferred_route='provider')
            elif not active or active in (old,profile.label):
                self.owner.config['active_provider']=profile.label
                if self.owner.config.get('preferred_route')=='provider':
                    self.owner.config['preferred_route']='local'
            self.owner.write_config();self.original=profile;self.reload();self.listing.setCurrentRow(len(profiles)-1)
            self.status.setText('Profile saved. Click Use selected API to send tasks to this provider.')
        except Exception as exc:self.status.setText(str(exc))

    def use_profile(self):
        if not self.original:self.status.setText('Save or select a profile first.');return
        self.owner.config['active_provider']=self.original.label
        if self.default_api.isChecked():self.owner.config['preferred_route']='provider'
        self.owner.write_config();self.owner.route.setCurrentIndex(4)
        self.status.setText('API route selected: '+self.original.label+'. Sending a task uses this provider; its charges and limits apply.')

    def forget_key(self):
        try:
            profile=self.profile(listing=True);forget_api_key(profile);self.key.clear()
            self.status.setText('App-saved/session key removed. An external environment variable, if set, is unchanged.')
        except Exception as exc:self.status.setText(str(exc))

    def remove_profile(self):
        if not self.original:return
        label=self.original.label
        profiles=[p for p in self.owner.provider_profiles if p.label!=label]
        save_profiles(self.profiles_path,profiles);self.owner.provider_profiles=profiles
        if self.owner.config.get('active_provider')==label:
            self.owner.config['active_provider']=''
            if self.owner.config.get('preferred_route')=='provider':
                self.owner.config['preferred_route']='local'
            self.owner.write_config()
            if self.owner.route.currentIndex()==4:
                self.owner.route.setCurrentIndex(1)
        self.new_profile();self.reload();self.status.setText('Profile removed. Saved key is unchanged; use Forget saved key before removing if you want it deleted too.')

    def probe(self):
        if self.probing:return
        try:
            profile=self.profile(listing=True)
            if self.key.text():store_api_key(profile,self.key.text(),self.remember.isChecked());self.key.clear()
        except Exception as exc:self.status.setText(str(exc));return
        self.probing=True;self.status.setText('Fetching model metadata only… no generation request.');self.set_form_enabled(False)
        def work():
            try:result={'models':list_models(profile)}
            except Exception as exc:result={'error':str(exc)}
            try:self.probe_finished.emit(result)
            except RuntimeError:pass
        threading.Thread(target=work,daemon=True).start()

    def set_form_enabled(self,enabled):
        for widget in (self.preset,self.listing,self.label,self.url,self.model,self.env,self.key,self.tokens,self.remember,self.default_api,self.fallback,self.free_only,self.cost_tier,self.priority,self.vision):widget.setEnabled(enabled)
        for name,button in self.buttons.items():
            if name!='Close':button.setEnabled(enabled)
        self.refresh_protocol_controls()

    def finish_probe(self,result):
        self.probing=False;self.set_form_enabled(True)
        if 'error' in result:self.status.setText(result['error']);return
        previous=self.model.currentText();self.model.clear();self.model.addItems(result['models']);self.model.setEditText(previous)
        note = ''
        if self.url.text().strip().rstrip('/')=='https://api.openai.com/v1':
            note = (' GPT-6.3 Astra is listed for this key.' if ASTRA_MODEL in result['models']
                    else ' GPT-6.3 Astra was not listed for this key. Check the OpenAI project or choose a listed model.')
        self.status.setText(f"Found {len(result['models'])} models."+note+" Choose a model with function-tool support and save the profile.")
