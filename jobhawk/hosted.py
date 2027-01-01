"""One public guest form in a fresh Chromium context. No accounts or API fallback."""

from base64 import b64encode
from contextlib import contextmanager, ExitStack
from copy import deepcopy
import json
from pathlib import PurePath
import re
from secrets import token_hex
from urllib.parse import urlsplit

from . import ledger, links, resume, workable
from .approval import _BrowserFailure, _Recurring, _RecurringPost, _prefill_error


_STOP = "Could not verify the hosted application. Stop and review manually."
_TIMEOUT = 15000
_WORLD = "jobhawk-guest"
_ASSET = re.compile(r"/(?:assets|static|_next/static|build)/[A-Za-z0-9_/-]{0,300}[A-Za-z0-9_.-]+\.(?:m?js|css)")
_FIELDS = {
    "greenhouse": {},
    "ashby": {f"_systemfield_{key}": key for key in ("name", "email", "phone", "location", "resume")},
    "workable": {"firstname": "first_name", "lastname": "last_name"},
    "workday": {"firstName": "first_name", "lastName": "last_name", "emailAddress": "email",
                "phoneNumber": "phone"},
}
_BASIC = {"name", "first_name", "last_name", "email", "phone", "location", "resume"}
_LETTER_NAMES = {"ashby": "_systemfield_cover_letter", "workable": "coverletter", "workday": "coverLetter"}
_POST_HEADERS = {"accept", "content-type", "origin", "referer", "upgrade-insecure-requests", "user-agent",
                 "sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform"}


def _target(url, title):
    if (type(url) is not str or type(title) is not str or not 0 < len(title) <= 500
            or not title.strip() or not title.isprintable()):
        raise ValueError
    job = links.identify(url)
    provider, number, tenant = ledger.identity(url)
    if (job["url"] != url or job["kind"] != "job" or provider != job["provider"]
            or provider not in _FIELDS or not number or not tenant):
        raise ValueError
    if provider == "workable":
        if not workable.account(url):
            raise ValueError
        return provider, url.rstrip("/") + "/apply/", tenant
    if provider == "ashby":
        return provider, url + "/application", tenant
    # Do not normalize a Workday path or substitute a different title, locale,
    # location, site or subdomain that happens to share a ledger identity.
    if provider == "workday" and not re.fullmatch(r"[A-Za-z0-9/.,_()-]+", urlsplit(url).path.replace("%20", "-")):
        raise ValueError
    return provider, url, tenant


def _inputs(contacts, attachment):
    from .apply import _EMAIL, _PHONE, _TYPES

    if type(contacts) is not dict or type(attachment) is not dict or len(contacts) > 6 or len(attachment) != 3:
        raise ValueError
    values, file = contacts.copy(), attachment.copy()
    if (not {"name", "email"} <= values.keys() <= _BASIC - {"resume"}
            or file.keys() != {"name", "buffer", "mimeType"}
            or not all(type(k) is str for k in (*values, *file))
            or not all(type(s) is str and 0 < len(s) <= 255 and s.strip() and s.isprintable()
                       for s in (*values.values(), file["name"], file["mimeType"]))
            or not _EMAIL.fullmatch(values["email"])
            or ("phone" in values and not _PHONE.fullmatch(values["phone"]))
            or ("first_name" in values) != ("last_name" in values)
            or re.search(r'[/\\"<>:|?*]', file["name"])
            or _TYPES.get(PurePath(file["name"]).suffix.lower()) != file["mimeType"]
            or type(file["buffer"]) is not bytes or not 0 < len(file["buffer"]) <= resume._MAX_FILE):
        raise ValueError
    return values, file


def _field_map(provider, names, *, allow_letter=False):
    fields = {}
    for name in names:
        key = _FIELDS[provider].get(name, name)
        if allow_letter and (name == "cover_letter" or name == _LETTER_NAMES.get(provider)):
            key = "cover_letter"
        elif key not in _BASIC:
            raise ValueError
        if key in fields.values():
            raise ValueError
        fields[name] = key
    return fields


def _parts(provider, names, contacts, files):
    """Return only the fields actually present, in browser serialization order."""
    fields, parts = _field_map(provider, names, allow_letter="cover_letter" in files), []
    for name, key in fields.items():
        header = f'Content-Disposition: form-data; name="{name}"'
        if key in files:
            file = files[key]
            header += f'; filename="{file["name"]}"\r\nContent-Type: {file["mimeType"]}'
            value = file["buffer"]
        else:
            value = contacts.get(key, "").encode()
        parts.append(header.encode() + b"\r\n\r\n" + value)
    required = {"name"} if "name" in fields.values() else {"first_name", "last_name"}
    mandatory = required | {"email"} | files.keys()
    if not required <= contacts.keys() or not mandatory <= set(fields.values()) <= mandatory | {"phone", "location"}:
        raise ValueError
    return fields, parts


@contextmanager
def _browser(host, *, headless):
    from playwright.sync_api import sync_playwright

    args = ["--disable-extensions", "--disable-background-networking", "--dns-prefetch-disable",
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            f"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE {host}"]
    with sync_playwright() as driver:
        browser = driver.chromium.launch(headless=headless, args=args)
        try:
            with browser.new_context(accept_downloads=False, service_workers="block") as context:
                yield context
        finally:
            browser.close()


class _Gate:
    """Permit one public page, bounded static assets, then exactly one checked POST."""

    def __init__(self, page, target):
        self.page = page
        self.target = target
        self.origin = "https://" + urlsplit(target).netloc
        self.pending = target
        self.loading = True
        self.blocked_status = False
        self.assets = 0
        self.invalid = False
        self.ticket = None
        self.sent = None
        self.checked = False
        self.authorize = None
        self.parts = None
        self.upload_limit = resume._MAX_FILE + 16384
        self.session = page.context.new_cdp_session(page)
        self.session.send("Page.enable")
        self.session.send("Emulation.setDocumentCookieDisabled", {"disabled": True})
        # HTTP interception does not cover peer or WebTransport connections.
        page.context.add_init_script("""
          for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection', 'WebTransport'])
            Object.defineProperty(window, name, {value:undefined, writable:false, configurable:false})
        """)
        self.session.send("Page.addScriptToEvaluateOnNewDocument", {"worldName": _WORLD, "source": _GUARD})
        self.session.on("Fetch.requestPaused", self._response)
        self.session.send("Fetch.enable", {"patterns": [{"requestStage": "Response"}]})
        page.context.route("**/*", self._request)
        page.context.route_web_socket("**/*", self._socket)
        page.context.on("page", self._reject)
        page.on("frameattached", self._reject)
        page.on("worker", self._reject)
        page.on("dialog", self._dialog)
        page.on("framenavigated", self._navigated)

    def _reject(self, event):
        self.invalid = True

    def _socket(self, socket):
        self.invalid = True
        socket.close()

    def _dialog(self, dialog):
        self.invalid = True
        dialog.dismiss()

    def _navigated(self, frame):
        if frame != self.page.main_frame or frame.url != self.target:
            self.invalid = True

    def guard_shadows(self):
        # Closed author roots are absent from outerHTML and el.shadowRoot.
        # Ask for the bounded light tree without traversing the roots, then
        # keep watching those nodes for newly attached trees.
        self.session.send("DOM.enable")
        self.session.on("DOM.shadowRootPushed", self._reject)
        nodes = [self.session.send("DOM.getDocument", {"depth": -1})["root"]]
        while nodes:
            node = nodes.pop()
            if any(root["shadowRootType"] != "user-agent" for root in node.get("shadowRoots", [])):
                raise ValueError
            nodes.extend(node.get("children", []))

    def _response(self, event):
        # Playwright routes do not see the next hop of a redirect. Fail it at
        # the response stage, before Chromium could repeat even a same-site POST.
        args = {"requestId": event["requestId"]}
        status = event.get("responseStatusCode")
        try:
            if (self.invalid or status != 200
                    or any(h["name"].lower() in {"refresh", "location"} for h in event["responseHeaders"])):
                raise ValueError
            headers = [h for h in event["responseHeaders"] if h["name"].lower() not in {
                "link", "set-cookie", "report-to", "reporting-endpoints", "nel", "alt-svc"}]
            if event["resourceType"] == "Document":
                policy = ("sandbox allow-scripts allow-same-origin allow-forms; default-src 'none'; "
                          "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                          "connect-src 'self'; form-action 'self'; base-uri 'none'; worker-src 'none'")
                headers.append({"name": "Content-Security-Policy", "value": policy})
                headers.append({"name": "X-DNS-Prefetch-Control", "value": "off"})
            self.session.send("Fetch.continueResponse", {**args, "responseCode": status, "responseHeaders": headers})
        except Exception:
            self.invalid = True
            self.session.send("Fetch.failRequest", {**args, "errorReason": "BlockedByClient"})
            self.blocked_status = (event.get("resourceType") == "Document" and type(status) is int
                                   and 100 <= status <= 599 and status != 200)

    def _upload(self, request):
        if (request.headers.keys() - _POST_HEADERS or request.headers.get("origin") != self.origin
                or request.headers.get("referer") not in (None, self.origin + "/", self.target)):
            raise ValueError
        kind = request.headers.get("content-type", "")
        match = re.fullmatch(r"multipart/form-data; boundary=([A-Za-z0-9-]{1,70})", kind)
        data = request.post_data_buffer
        if not match or not data or len(data) > self.upload_limit:
            raise ValueError
        boundary = b"--" + match[1].encode()
        if any(boundary in part for part in self.parts):
            raise ValueError
        delimiter = b"\r\n" + boundary + b"\r\n"
        prefix = boundary + b"\r\n" + delimiter.join(self.parts) + delimiter
        # Only strip the one-use marker. Never fix or construct an upload from
        # a partial Chromium capture or accept site-supplied answers.
        ticket = b'Content-Disposition: form-data; name="jobhawk_ticket"\r\n\r\n' + self.ticket.encode()
        if data != prefix + ticket + b"\r\n" + boundary + b"--\r\n":
            raise ValueError
        return data[:len(prefix) - 2] + b"--\r\n"

    def _request(self, route):
        try:
            req = route.request
            if self.invalid or req.frame != self.page.main_frame or req.redirected_from:
                raise ValueError
            nav = req.is_navigation_request()
            if self.loading and req.method == "GET":
                if nav and self.pending and req.url == self.pending:
                    self.target = self.pending
                    self.pending = None
                    return route.fallback()
                if (not nav and not self.pending and self.assets < 32 and len(req.url) <= 1024
                        and req.resource_type in ("script", "stylesheet") and req.url.startswith(self.origin + "/")
                        and _ASSET.fullmatch(req.url[len(self.origin):])):
                    self.assets += 1
                    return route.fallback()
            if (not self.loading and self.ticket and not self.sent and req.method == "POST"
                    and req.url == self.target and (nav or req.resource_type in ("fetch", "xhr"))):
                upload = self._upload(req)
                self.ticket = None
                # Chromium suspends the old execution context for a document
                # POST. Its final synchronous click check must have completed.
                if (nav and not self.checked) or (not nav and self.run("check") is not True):
                    raise ValueError
                headers = {name: req.headers[name] for name in ("content-type", "origin")}
                if self.authorize() is True and not self.invalid:
                    self.sent = req
                    return route.fallback(headers=headers, post_data=upload)
        except Exception:
            self.invalid = True
        self.invalid = True
        route.abort()

    def world(self):
        frame = self.session.send("Page.getFrameTree")["frameTree"]["frame"]
        if frame["url"] != self.target or self.pending or self.invalid:
            raise ValueError
        self.world_id = self.session.send("Page.createIsolatedWorld", {
            "worldName": _WORLD, "frameId": frame["id"]})["executionContextId"]

    def run(self, method, args=None):
        if self.invalid or self.page.url != self.target:
            raise ValueError
        result = self.session.send("Runtime.evaluate", {
            "contextId": self.world_id, "returnByValue": True, "timeout": _TIMEOUT,
            "expression": f"globalThis.guest.{method}({json.dumps(args)})"})
        if method in ("init", "apply", "preflight"):
            if (type(result) is not dict or "exceptionDetails" in result
                    or type(result.get("result")) is not dict):
                raise _BrowserFailure(_STOP)
            reply = result["result"].get("value")
            if reply == ["unsupported"]:
                raise ValueError
            if type(reply) is not list or len(reply) != 2 or reply[0] != "ok":
                raise _BrowserFailure(_STOP)
            value = reply[1]
            if method == "init":
                if (type(value) is not list or not 3 <= len(value) <= 7
                        or not all(type(name) is str and name for name in value)):
                    raise _BrowserFailure(_STOP)
            elif value is not True:
                raise _BrowserFailure(_STOP)
            if self.invalid:
                raise ValueError
            return value
        if self.invalid or "exceptionDetails" in result:
            raise ValueError
        return result["result"].get("value")


# An isolated world shares the DOM with the site but has its own JS intrinsics,
# wrappers and closure state. Install listeners before the first site script.
_GUARD = r"""
(() => {
  if (window !== top) return
  const unsupported = Error('Unsupported guest form')
  const require = ok => { if (!ok) throw unsupported }
  function checked(fn) {
    return args => {
      try { return ['ok', fn(args)] }
      catch (error) {
        if (error !== unsupported) throw error
        return ['unsupported']
      }
    }
  }
  const all = selector => Array.from(document.querySelectorAll(selector))
  function one(selector) {
    const matches = all(selector)
    require(matches.length === 1)
    return matches[0]
  }
  const clean = text => text.trim().replace(/\s+/g, ' ')
  function visible(el) {
    const rect = el.getBoundingClientRect()
    return rect.width > 0 && rect.height > 0 && rect.right > 0 && rect.bottom > 0
      && el.checkVisibility({visibilityProperty:true, opacityProperty:true})
      && !el.closest('[hidden],[inert],[aria-hidden=true]')
  }
  function plain(el, listing) {
    require(!el.shadowRoot && !el.matches('[role],[contenteditable],[tabindex],[data-sitekey],'
      + '[form],[formaction],[formtarget],[formenctype],[formmethod],[formnovalidate],'
      + '[aria-labelledby],[aria-describedby],[aria-disabled=true],[aria-invalid=true]'))
    require(!/captcha|turnstile|challenge|sign[-_]?in|login|password|consent|mfa/i.test(el.id + ' ' + el.className))
    for (const pseudo of ['::before','::after'])
      require(['none','normal'].includes(getComputedStyle(el,pseudo).content))
    const style = getComputedStyle(el)
    require(style.backgroundImage === 'none' && style.listStyleImage === 'none')
    if (style.display === 'list-item') require(listing && el.matches('li')
      && ['disc','circle','square','decimal','none'].includes(style.listStyleType)
      && ['none','normal'].includes(getComputedStyle(el,'::marker').content))
  }
  let description, tenant, provider
  function brand(text) {
    const name = text.replace(/ Careers$/i, '')
    return /^[A-Za-z0-9 _.-]{1,120}$/.test(name) && name.toLowerCase().replace(/[ _.-]/g, '') === tenant
  }
  function pageTitle(text) {
    if (text === title) return true
    const prefix = 'Job Application for ' + title + ' at '
    if (text.startsWith(prefix)) return brand(text.slice(prefix.length))
    return [' at ', ' | ', ' - '].some(sep =>
      (text.startsWith(title + sep) && brand(text.slice(title.length + sep.length)))
      || (text.endsWith(sep + title) && brand(text.slice(0, -title.length - sep.length))))
  }
  function chromeText(el, text) {
    if (el.closest('form,label,button')) return false
    if (el.closest('header')) return brand(text)
    return el.closest('footer') && ((/^© \d{4} /.test(text) && brand(text.slice(7)))
      || text.toLowerCase() === 'powered by ' + provider)
  }
  function listingBlock(role) {
    const blocks = all('.job__description,.job-description,#job-description,[data-automation-id=jobPostingDescription]')
    if (!blocks.length) return null
    const block = blocks[0]
    require(blocks.length === 1 && description && block.matches('section,article,div')
      && !block.closest('form,label,button,header,footer') && !block.contains(role) && !role.contains(block)
      && visible(block) && clean(block.innerText) === description)
    return block
  }
  let target, title, posting, original, button, controls, html, styles, changed = false
  let expected, reviewed, active, opener, attempted = false
  const observer = new MutationObserver(() => { changed = true })
  addEventListener('securitypolicyviolation', () => { changed = true }, true)
  function heading() {
    const matches = all('h1,h2,[data-automation-id=jobPostingHeader]').filter(el =>
      clean(el.textContent) === title && visible(el) && clean(el.innerText) === title)
    require(matches.length === 1)
    return matches[0]
  }
  function styleState() {
    const rules = []
    let length = 0
    for (const sheet of document.styleSheets) {
      require(!sheet.disabled && rules.length + sheet.cssRules.length <= 2048)
      for (const rule of sheet.cssRules) {
        const text = rule.cssText
        length += text.length
        require(!(rule instanceof CSSImportRule) && length <= 500000)
        rules.push(text)
      }
    }
    return JSON.stringify(rules)
  }
  function structure(apply) {
    require(!changed && location.href === target && document.getElementsByTagName('*').length <= 1024
      && !document.adoptedStyleSheets.length && document.documentElement.outerHTML.length <= 2000000)
    const role = heading()
    const block = listingBlock(role)
    const footer = /^(application|apply for this job|personal information|contact information|my information|required fields?\s*\*?)$/i
    for (const el of all('*')) {
      const listing = block?.contains(el)
      plain(el, listing)
      if (listing) {
        require(el.matches('article,section,div,span,p,br,strong,b,em,i,h2,h3,h4,ul,ol,li')
          && !el.matches('[title],[aria-label],[aria-required],[data-required],[onclick]') && visible(el))
        continue
      }
      if (el.matches('head,html,body')) continue
      if (el.matches('style,script,title,meta,link')) {
        require(getComputedStyle(el).display === 'none' && !el.hasAttribute('http-equiv'))
        if (el.tagName === 'TITLE') require(pageTitle(clean(el.textContent)))
        if (el.tagName === 'LINK') require(el.rel === 'stylesheet'
          || (el.rel === 'canonical' && [target,posting].includes(el.href)))
        continue
      }
      require(el.matches('main,section,div,header,footer,span,p,br,strong,b,small,h1,h2,h3,label,input,button,form')
        || (apply && el.matches('a')))
      if (!el.matches('input,button,a')) require(!el.matches('[title],[aria-label],[aria-required],[data-required]'))
      if (el.closest('label,button,a') || role.contains(el)) continue
      for (const node of el.childNodes) if (node.nodeType === 3) {
        const text = clean(node.data)
        require(!text || footer.test(text) || chromeText(el, text))
      }
    }
    for (const node of document.body.childNodes)
      if (node.nodeType === 3) require(!node.data.trim())
  }
  const rules = {
    name: [/^(full )?name$/, ['text'], 'name'],
    first_name: [/^(first|given) name$/, ['text'], 'given-name'],
    last_name: [/^(last name|family name|surname)$/, ['text'], 'family-name'],
    email: [/^e-?mail( address)?$/, ['email','text'], 'email'],
    phone: [/^(mobile )?phone( number)?$/, ['tel','text'], 'tel'],
    location: [/^(current )?location$/, ['text'], 'address-level2'],
    resume: [/^(resume|résumé|cv|resume\s*\/\s*cv)$/, ['file'], 'off'],
    cover_letter: [/^cover letter$/, ['file'], 'off']
  }
  const labelText = text => clean(text).toLowerCase().replace(/\s*[*\u2731]$/, '')
  function inspect(allowLetter) {
    structure(false)
    const form = one('form')
    const submit = one('button')
    const inputs = all('input')
    require(inputs.length >= 3 && inputs.length <= (allowLetter ? 7 : 6) && form.elements.length === inputs.length + 1
      && visible(form) && form.action === target && !form.target && !form.noValidate
      && (!form.hasAttribute('method') || form.method === 'post')
      && (!form.hasAttribute('enctype') || form.enctype === 'multipart/form-data')
      && (!form.acceptCharset || form.acceptCharset.toLowerCase() === 'utf-8'))
    require(submit.form === form && form.contains(submit) && submit.type === 'submit' && visible(submit)
      && !submit.matches(':disabled,[name],[title],[aria-label]')
      && /^submit( application)?$/i.test(clean(submit.textContent))
      && clean(submit.innerText) === clean(submit.textContent))
    require(all('label').length === inputs.length)
    for (const el of inputs) {
      require(el.form === form && form.contains(el) && visible(el) && el.name && !el.value && !el.defaultValue
        && !el.matches(':disabled,[readonly],[multiple],[dirname],[list],[title],[webkitdirectory]')
        && el.labels?.length === 1 && visible(el.labels[0]) && !el.validity.customError)
    }
    original = form
    button = submit
    controls = inputs
    html = document.documentElement.outerHTML
    styles = styleState()
    observer.observe(document, {attributes:true,childList:true,characterData:true,subtree:true})
    return controls.map(el => el.name)
  }
  function unchanged() {
    require(!changed && !observer.takeRecords().length && original === one('form') && button === one('button')
      && controls.every(el => el.isConnected && el.form === original && visible(el))
      && document.documentElement.outerHTML === html && styles === styleState() && visible(button) && visible(original))
    structure(false)
  }
  function check() {
    unchanged()
    require(expected)
    for (let i = 0; i < controls.length; ++i) {
      const el = controls[i]
      require(el.validity.valid && !el.matches(':disabled'))
      if (el.type === 'file') require(el.files.length === 1 && el.files[0] === expected[i])
      else require(el.value === expected[i])
    }
    return true
  }
  function validate(el, key, files) {
    const [label, types, autocomplete] = rules[key]
    const caption = el.labels[0]
    require(!el.value && !el.defaultValue && types.includes(el.type) && label.test(labelText(caption.textContent))
      && clean(caption.innerText) === clean(caption.textContent)
      && (!el.hasAttribute('autocomplete') || [autocomplete,'off'].includes(el.getAttribute('autocomplete'))))
    for (const attr of ['aria-label','placeholder'])
      if (el.hasAttribute(attr)) require(label.test(labelText(el.getAttribute(attr))))
    if (el.type === 'file') {
      const file = files[key]
      const allowed = el.accept.toLowerCase().split(',').map(s => s.trim())
      require(file && !el.files.length && (!el.accept || allowed.includes(file.mimeType)
        || allowed.includes(file.suffix)))
    }
    return el.matches('[required],[aria-required]:not([aria-required=false]),'
      + '[data-required]:not([data-required=false])') || /[*\u2731]/.test(caption.textContent)
      || el.closest('[class*="required" i]') || caption.closest('[class*="required" i]')
      || caption.querySelector('[class*="required" i]')
  }
  function preflight({fields, files, optional}) {
    unchanged()
    for (const el of controls) {
      const key = fields[el.name]
      const required = validate(el, key, files)
      require(key !== 'cover_letter' || !optional || !required)
    }
    return true
  }
  function fill({fields, values, files}) {
    unchanged()
    require(!expected)
    expected = controls.map(el => {
      const key = fields[el.name]
      const required = validate(el, key, files)
      if (el.type === 'file') {
        const file = files[key]
        const bytes = Uint8Array.from(atob(file.data), c => c.charCodeAt(0))
        return new File([bytes], file.name, {type:file.mimeType})
      }
      const value = values[key] || ''
      require(value || !required)
      const probe = el.cloneNode(false)
      probe.value = value
      require(probe.value === value && probe.validity.valid && !el.validity.customError
        && (el.maxLength < 0 || value.length <= el.maxLength) && (!value || value.length >= el.minLength))
      return value
    })
    for (let i = 0; i < controls.length; ++i) {
      if (controls[i].type === 'file') {
        const transfer = new DataTransfer()
        transfer.items.add(expected[i])
        controls[i].files = transfer.files
      } else controls[i].value = expected[i]
    }
    check()
    for (const el of controls) {
      if (!el.value) continue
      for (const event of ['input','change']) {
        el.dispatchEvent(new Event(event,{bubbles:true}))
        check()
      }
    }
    return true
  }
  function stop(event) {
    event.preventDefault()
    event.stopImmediatePropagation()
  }
  addEventListener('click', event => {
    const control = event.target.closest?.('button,a,input[type=submit],input[type=image]')
    if (!control) return
    if (opener && control === opener) { opener = null; return }
    if (!active || control !== button || active.started) return stop(event)
    active.started = true
  },true)
  addEventListener('submit', event => {
    if (!active?.started || active.submitting || !event.isTrusted || event.target !== original
        || event.submitter !== button) return stop(event)
    try {
      check()
      active.submitting = true
    } catch { stop(event) }
  },true)
  addEventListener('formdata', event => {
    if (!active?.submitting || active.used || !event.isTrusted || event.target !== original) return
    active.used = true
    check()
    const entries = Array.from(event.formData)
    require(entries.length === controls.length && entries.every(([k,v],i) => k === controls[i].name
      && v === expected[i]))
    event.formData.append('jobhawk_ticket', active.ticket)
    active.stamped = true
  },true)
  function configure(args) {
    target = args.target
    title = clean(args.title)
    posting = args.posting
    description = args.description
    tenant = args.tenant
    provider = args.provider
  }
  function confirmation(root, live) {
    // Parse the server fragment in an inert template. Require the same explicit
    // acknowledgment in the rendered result, even for a client-side submit.
    const nodes = root.querySelectorAll('*')
    require(nodes.length <= 128)
    let success = ''
    for (const el of [root, ...nodes]) {
      if (el !== root) {
        require(el.matches('main,section,header,footer,div,span,small,strong,p,h1,h2,h3,h4,h5,h6,title,meta')
          && !/error|alert|fail|invalid|warning/i.test(el.className + ' ' + el.id)
          && el.getAttributeNames().every(k => ['id','class','lang','charset'].includes(k)))
        if (el.matches('title,meta')) {
          require(!live && (el.matches('meta[charset="utf-8" i]')
            || (el.matches('title') && /^(application (submitted|received)|thank you)[.!]?$/i.test(clean(el.textContent)))))
          continue
        }
        if (live) {
          plain(el, false)
          require(visible(el))
        }
      }
      for (const node of el.childNodes) if (node.nodeType === 3) {
        const text = clean(node.data)
        if (!text) continue
        require(el !== root)
        if (chromeText(el, text) || /^thank you( for applying)?[.!]?$/i.test(text)) continue
        require(!success && el.matches('h1,h2,h3,h4,h5,h6,p') && !el.closest('header,footer')
          && /^(?:(?:your )?application (?:has been )?(?:successfully )?(?:submitted|received)|we have received your application)[.!]?$/i.test(text)
          && (!live || clean(el.innerText) === text))
        success = text
      }
    }
    require(success)
    return success
  }
  globalThis.guest = {
    init: checked(args => {
      configure(args)
      return inspect(args.allowLetter)
    }),
    apply: checked(args => {
      configure(args)
      structure(true)
      require(!document.querySelector('input,label,form'))
      const link = one('button,a')
      require(visible(link) && link.matches('[data-automation-id=applyNowButton],[data-automation-id=applyButton]')
        && !link.matches(':disabled,[target],[download],[title],[aria-label]')
        && clean(link.textContent) === 'Apply' && clean(link.innerText) === 'Apply')
      if (link.tagName === 'A') require(link.href === args.next)
      opener = link
      try { link.click() } finally { opener = null }
      return true
    }),
    preflight: checked(preflight), fill, check,
    snapshot() {
      require(!attempted && check())
      reviewed = true
      return {fields:controls.map((el,i) => ({name:el.name,type:el.type,
        value:el.type === 'file' ? expected[i].name : expected[i]})),missing:[]}
    },
    click(ticket) {
      require(reviewed && !attempted && check())
      attempted = true
      active = {ticket}
      try {
        button.click()
        return !!active.stamped && check()
      } finally { active = null }
    },
    receipt(args) {
      tenant = args.tenant
      provider = args.provider
      // Template parsing drops document wrapper attributes. Check those
      // separately, including any state set on the live page by the client.
      require(!/<(?:html|head|body)\b(?!\s*(?:lang=["'][a-z-]+["']\s*)?>)/i.test(args.source))
      for (const el of [document.documentElement,document.body]) {
        plain(el, false)
        require(!/error|alert|fail|invalid|warning/i.test(el.className + ' ' + el.id))
      }
      const template = document.createElement('template')
      template.innerHTML = args.source
      return confirmation(template.content, false) === confirmation(document.body, true)
    }
  }
})()
"""


def _file_format(file):
    return {"mimeType": file["mimeType"], "suffix": PurePath(file["name"]).suffix.lower()}


class HostedForm:
    def __init__(self, gate, provider, names, tenant):
        self._gate = gate
        self._provider = provider
        self._tenant = tenant
        self._names = names
        self._reference = token_hex(24)
        self._review = None
        self._attempted = False
        self._uploads = None

    def _preflight(self, scope, fields):
        from .apply import _letter_directions

        directions = _letter_directions(scope.job)
        required = scope.letter_required or "required" in directions
        if ("resume" not in fields.values() or directions - {"optional", "required"} or len(directions) > 1
                or (required and "cover_letter" not in fields.values())):
            raise ValueError
        cv = scope.details[1]
        files = {"resume": _file_format(cv)}
        if "cover_letter" in fields.values():
            if not callable(scope.on_letter):
                raise ValueError
            files["cover_letter"] = _file_format(scope.letter)
            self._uploads = (cv.copy(), scope.letter.copy())
        args = {"fields": fields, "files": files, "optional": "optional" in directions}
        if self._gate.run("preflight", args) is not True:
            raise ValueError

    def fill(self, contacts: dict, attachment: dict):
        self._fill(contacts, attachment, None)

    def _fill(self, contacts, attachment, letter):
        gate = self._gate
        try:
            values, file = _inputs(contacts, attachment)
            files = {"resume": file}
            if letter is not None:
                _, cover = _inputs(values, letter)
                if self._uploads != (file, cover):
                    raise ValueError
                files["cover_letter"] = cover
                gate.upload_limit = resume._MAX_FILE + len(cover["buffer"]) + 16384
            fields, gate.parts = _parts(self._provider, self._names, values, files)
            payload = {key: dict(_file_format(doc), name=doc["name"], data=b64encode(doc["buffer"]).decode("ascii"))
                       for key, doc in files.items()}
            selected = {key: values[key] for key in fields.values() if key in values}
            if gate.run("fill", {"fields": fields, "values": selected, "files": payload}) is True:
                return
        except Exception:
            pass
        gate.invalid = True
        raise ValueError(_STOP) from None

    def fill_auto(self, contacts: dict, attachment: dict):
        """Only a preflighted recurring grant can supply a second file."""
        if self._uploads is None:
            return self.fill(contacts, attachment)
        self._fill(contacts, attachment, self._uploads[1])
        return True

    def snapshot(self) -> dict:
        try:
            state = self._gate.run("snapshot")
            state["review"] = self._reference
            if self._review is None:
                self._review = deepcopy(state)
            if state == self._review:
                return state
        except Exception:
            pass
        self._gate.invalid = True
        raise ValueError(_STOP) from None

    def submit(self, snapshot: dict, *, still_authorized=None) -> bool:
        gate = self._gate
        if self._attempted or gate.invalid:
            raise ValueError(_STOP)
        self._attempted = True
        try:
            if (not self._review or snapshot != self._review or gate.run("check") is not True
                    or not callable(still_authorized) or still_authorized() is not True):
                raise ValueError
        except Exception:
            gate.invalid = True
            raise ValueError(_STOP) from None
        gate.ticket = token_hex(24)
        try:
            # fallback() hands off to the next Playwright handler. Acquire at
            # the checked POST and retain the guard until Chromium finishes
            # the request or the bounded wait fails, including downstream hooks.
            with ExitStack() as release:
                def authorize():
                    if still_authorized() is not True:
                        return False
                    if (isinstance(still_authorized, _RecurringPost)
                            and release.enter_context(still_authorized.dispatch()) is not True):
                        release.close()
                        return False
                    return True

                gate.authorize = authorize
                with gate.page.expect_event("requestfinished", predicate=lambda req: req == gate.sent,
                                            timeout=_TIMEOUT) as completed:
                    if gate.run("click", gate.ticket) is not True:
                        raise ValueError
                    gate.checked = True
            response = completed.value.response()
            if (not response or response.status != 200 or response.url != gate.target or gate.invalid
                    or response.headers.get("content-type", "").split(";")[0] != "text/html"
                    or not 0 < int(response.headers["content-length"]) <= 65536
                    or len(body := response.body()) > 65536):
                return False
            gate.page.locator("form").wait_for(state="detached", timeout=_TIMEOUT)
            gate.world()
            return gate.run("receipt", {"source": body.decode("utf-8"), "tenant": self._tenant,
                                        "provider": self._provider}) is True
        except Exception:
            return False
        finally:
            gate.ticket = gate.authorize = None


def _one_visible(page, selector):
    matches = page.locator(selector)
    if matches.count() > 1:
        raise ValueError
    # Wait on the document so a page rendering multiple matches never picks one.
    page.locator(f":root:has(:is({selector}):visible)").wait_for(state="attached", timeout=_TIMEOUT)
    if matches.count() != 1:
        raise ValueError
    return matches


def _open(page, gate, provider, target, posting, title, tenant, description, *, allow_letter=False):
    response = page.goto(target, wait_until="load", timeout=_TIMEOUT)
    if not response or response.status != 200 or response.url != target:
        raise ValueError
    gate.world()
    details = {"title": title, "posting": posting, "description": description,
               "tenant": tenant, "provider": provider}
    if provider == "workday":
        # Never guess a guest link or navigate directly to a workflow. The
        # public Apply control must open in place or link to this job's /apply.
        opener = _one_visible(page, "button,a")
        next_url = target.rstrip("/") + "/apply"
        args = {**details, "target": target, "next": next_url}
        if opener.get_attribute("href", timeout=_TIMEOUT) is not None:
            gate.pending = next_url
            with page.expect_navigation(wait_until="load", timeout=_TIMEOUT) as nav:
                gate.run("apply", args)
            response = nav.value
            if not response or response.status != 200 or response.url != next_url:
                raise ValueError
            gate.world()
        else:
            gate.run("apply", args)
    _one_visible(page, "form")
    gate.loading = False
    names = gate.run("init", {**details, "target": gate.target, "allowLetter": allow_letter})
    gate.guard_shadows()
    return HostedForm(gate, provider, names, tenant)


@contextmanager
def open_form(url: str, title: str, *, headless=False, description="", required_fields=frozenset(),
              letter_scope=None):
    """Caller verifies the posting and reserves an attempt before filling."""
    stack = ExitStack()
    try:
        try:
            from .apply import _DECLARATION

            provider, target, tenant = _target(url, title)
            if type(description) is not str or len(description) > 100000:
                raise ValueError
            if letter_scope is not None and (
                    type(letter_scope) is not _Recurring or not letter_scope.guest or not headless
                    or letter_scope.letter is None
                    or (letter_scope.job.url, letter_scope.job.title, letter_scope.job.description)
                    != (url, title, description)):
                raise ValueError
            description = " ".join(description.split())
            if (_DECLARATION.search(description) or re.search(
                    r"\b(?:consent|captcha|sign in|log in|already applied|application (?:has been )?"
                    r"(?:successfully )?(?:submitted|received)|received your application)\b", description, re.I)):
                raise ValueError
        except Exception as exc:
            raise _prefill_error(exc, _STOP) from None
        try:
            context = stack.enter_context(_browser(urlsplit(target).hostname, headless=headless))
            page = context.new_page()
            gate = _Gate(page, target)
        except Exception:
            raise _BrowserFailure(_STOP) from None
        try:
            form = _open(page, gate, provider, target, url, title, tenant, description,
                         allow_letter=letter_scope is not None)
            # The caller reserves the attempt immediately after entering this context.
            if required_fields or letter_scope is not None:
                fields = _field_map(provider, form._names, allow_letter=letter_scope is not None)
                if not required_fields <= set(fields.values()):
                    raise ValueError
                if letter_scope is not None:
                    form._preflight(letter_scope, fields)
        except Exception as exc:
            raise _prefill_error(exc, _STOP, blocked_status=gate.blocked_status) from None
        yield form
    finally:
        try:
            stack.close()
        except Exception:
            raise _BrowserFailure(_STOP) from None
