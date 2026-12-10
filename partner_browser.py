"""Prepare the reviewed package in the user's visible Microsoft Partner Center session."""
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit


ORIGIN = 'https://partner.microsoft.com'
ID = r'[A-Za-z0-9]{12}'
_IDENTITY = ('talktoai.TalkToAiCode-AICodingStudio', 'CN=9B704446-6F62-4D52-954E-775436315422')
_VALID = re.compile(r'\b(?:validated|validation (?:passed|succeeded|successful|complete(?:d)?)|'
                    r'passed (?:package )?validation|no (?:package )?validation errors)\b', re.I)
_INVALID = re.compile(r'\b(?:validation (?:failed|unsuccessful)|invalid package|package (?:has errors|was rejected))\b', re.I)
_SUBMITTED = re.compile(r'\b(?:(?:(?:update|submission|status)\s*[:·-]?\s*)?in certification|'
                        r'submitted for certification|certification in progress|publishing in progress)\b', re.I)


def product_id(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.username or parsed.password:
        return ''
    if parsed.netloc.lower() == 'partner.microsoft.com':
        match = re.search(r'/(?:products|apps)/(' + ID + r')(?:/|$)', parsed.path, re.I)
    elif parsed.netloc.lower() == 'apps.microsoft.com':
        match = re.search(r'/detail/(?:[^/]+/)?(' + ID + r')/?$', parsed.path, re.I)
    else:
        return ''
    return match[1].upper() if match else ''


def requested_product(request, record, remembered=''):
    ids = {key for url in re.findall(r'https://[^\s<>"\x60]+', request, re.I) if (key := product_id(url.rstrip('.,!?)')))}
    if len(ids) > 1:
        raise ValueError('Choose one Microsoft Store product for this update.')
    if ids:
        return ids.pop()
    if re.fullmatch(ID, remembered):
        return remembered.upper()
    return '9PPGFB30SHD9' if (record['identity'], record['publisher']) == _IDENTITY else ''


def requests_certification(body):
    if re.search(r"\b(?:draft only|only (?:a |the )?draft|stop after validation|do not submit|don['’]t submit)\b", body, re.I):
        return False
    return bool(re.match(r'^(?:publish|submit)\b', body, re.I) or
                re.search(r'\b(?:and|then) submit (?:it )?for certification\b', body, re.I))


class PartnerDraft:
    def __init__(self, browser, record, status, on_page=None):
        self.browser = browser
        self.record = record
        self.status = status
        self.on_page = on_page
        self.seen = {}
        self.product = ''

    def observe(self, action='inspect', target=''):
        if self.browser.cancel.is_set():
            raise InterruptedError()
        try:
            result = self.browser.execute(action, target)
        except ValueError as exc:
            if 'changed while they were being inspected' not in str(exc):
                raise
            # Navigation may have succeeded. Repeat only its observation.
            result = self.browser.execute('inspect')
        self.seen = json.loads(result)
        url = self.seen.get('url', '')
        if urlsplit(url).scheme != 'https' or urlsplit(url).netloc.lower() != 'partner.microsoft.com':
            raise ValueError('The browser is outside Microsoft Partner Center. Reopen the product to continue.')
        if self.product and product_id(url) != self.product:
            raise ValueError('The page changed to another product. Reopen the verified product to continue.')
        if self.on_page and action != 'inspect':
            self.on_page(action, self.seen)

    def wait(self, predicate, timeout, message):
        deadline = time.monotonic() + timeout
        while True:
            value = predicate()
            if value:
                return value
            if time.monotonic() >= deadline:
                raise ValueError(message)
            if self.browser.cancel.wait(.4):
                raise InterruptedError()
            self.observe()

    def control(self, *names):
        for name in names:
            options = [ref for ref, (_, role, label, _) in self.browser.observed_refs.items()
                       if role in ('button', 'link', 'menuitem') and label.casefold() == name.casefold()]
            if len(options) == 1:
                return options[0]
        return ''

    def packages_control(self):
        return next((ref for ref, (_, role, label, _) in self.browser.observed_refs.items()
                     if role in ('link', 'button') and re.match(r'^Packages(?:$|\s+Status\s*:)', label, re.I)), '')

    def click(self, *names):
        target = self.wait(lambda: self.control(*names), 18, 'Partner Center did not show a unique ' + names[0] + ' control.')
        self.observe('click', target)

    def text(self):
        return self.seen.get('page', '').partition('\n\nVisible page text\n')[-1]

    def run(self, request, remembered='', certify=False):
        key = requested_product(request, self.record, remembered)
        self.status('Opening Microsoft Partner Center…')
        overview = ORIGIN + '/en-us/dashboard/products/{}/overview'
        self.observe('open', overview.format(key) if key else ORIGIN + '/dashboard/home')
        if not key:
            name = self.record.get('display_name', '')
            def selected():
                current = product_id(self.seen['url'])
                if current:
                    return current
                matches = {product_id(link['url']) for link in self.seen.get('links', [])
                           if name and link.get('title', '').strip().casefold() == name.casefold()} - {''}
                return matches.pop() if len(matches) == 1 else ''
            self.status('Choose your app in the Partner Center browser. TalkToAi will verify its package identity.')
            key = self.wait(selected, 180, 'Select the product in Partner Center or include its Microsoft Store link in your request.')
        self.product = key
        if product_id(self.seen['url']) != key:
            self.observe('open', overview.format(key))
        self.click('Product Identity')
        identity, publisher = self.record['identity'], self.record['publisher']
        name_field = re.compile(r'(?:Package/Identity/Name|Package identity)\s*[:=]?\s*' + re.escape(identity) + r'(?![\w.-])', re.I)
        pub_field = re.compile(r'(?:Package/Identity/Publisher|Publisher)\s*[:=]?\s*' + re.escape(publisher) + r'(?=$|[\r\n]|\s+Package/)', re.I)
        def matching_identity():
            body = self.text().strip()
            return name_field.search(body) and pub_field.search(body)
        self.wait(matching_identity, 14, 'Partner Center did not confirm the exact package identity and publisher. The draft was left untouched.')
        self.status('Product identity and publisher verified. Opening its update draft…')
        self.observe('open', overview.format(key))
        drafts = ('Continue update', 'Continue submission', 'Edit submission', 'Resume update', 'Start update')
        self.wait(lambda: self.packages_control() or self.control(*drafts), 20, 'The product page did not show an editable update.')
        if not self.packages_control():
            self.click(*drafts)
        field = self.wait(self.packages_control, 20, 'The open submission did not show its Packages section.')
        self.observe('click', field)
        self.status('Checking the reviewed package in Partner Center…')
        package = Path(self.record['path'])
        def summary():
            text = self.text()
            if _INVALID.search(text):
                raise ValueError('Partner Center reported a package validation error. Open the draft to review the details.')
            name_at = text.casefold().find(package.name.casefold())
            if name_at >= 0 and self.record['version'] in text:
                nearby = text[max(0, name_at-100):name_at+len(package.name)+240]
                pending = re.search(r'\b(?:pending|uploading|validating|not (?:yet )?validated)\b', nearby, re.I)
                return bool(not pending and _VALID.search(nearby))
            return False
        if not summary():
            # Partner Center uses a native file input even when presented as a drop area.
            def picker():
                inputs = []
                for frame in self.browser.page.frames:
                    if urlsplit(frame.url).netloc.lower() != 'partner.microsoft.com':
                        continue
                    for element in frame.locator('input[type=file]').all():
                        accepts = (element.get_attribute('accept') or '').lower()
                        if not accepts or any(ext in accepts for ext in ('appx', 'msix', 'application/octet-stream')):
                            inputs.append(element)
                return inputs[0] if len(inputs) == 1 else None
            if package.name.casefold() not in self.text().casefold():
                field = self.wait(picker, 18, 'Partner Center did not show a unique package upload field.')
                self.browser.approved_partner_package = package.name
                self.browser.approved_partner_digest = self.record['sha256']
                self.browser._upload_partner_package(self.browser.page, field)
            self.status('Waiting for Microsoft to validate the uploaded file…')
            def ready_to_save():
                text = self.text()
                return (package.name.casefold() in text.casefold() and self.record['version'] in text
                        and not re.search(r'\b(?:uploading|validating)\b', text, re.I) and self.control('Save'))
            self.wait(lambda: summary() or ready_to_save(), 180, 'Microsoft has not finished processing the selected package. Open the draft to check its status.')
        draft_url = self.seen['url'].split('?')[0]
        validated = summary()
        if save := self.control('Save', 'Save and go back', 'Save draft'):
            self.observe('click', save)
        if not validated:
            def saved_validation():
                text = self.text()
                return (self.record['version'] in text and _VALID.search(text) and not _INVALID.search(text)
                        and not re.search(r'\b(?:pending|uploading|validating|not (?:yet )?validated)\b', text, re.I))
            self.wait(saved_validation, 90, 'The file is in the draft. Microsoft has not confirmed its validation status.')
        receipt = {'product': key, 'url': draft_url, 'certifying': False}
        if certify:
            if not self.control('Submit for certification', 'Submit to the Store'):
                self.observe('open', overview.format(key))
                if not self.control('Submit for certification', 'Submit to the Store'):
                    self.click('Continue update', 'Continue submission', 'Edit submission', 'Resume update')
            self.click('Submit for certification', 'Submit to the Store')
            self.wait(lambda: _SUBMITTED.search(self.text()), 45,
                      'Microsoft has not confirmed certification. Check the submission status before trying again.')
            receipt.update(certifying=True, url=self.seen['url'].split('?')[0])
        return receipt
