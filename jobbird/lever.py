"""One visible Lever form. All approvals and browser state are memory-only."""

from base64 import b64encode
from contextlib import contextmanager, ExitStack
import re
from secrets import token_hex

from . import links


_STOP = "Could not verify the Lever form. Stop and review manually."
_TIMEOUT = 15000


@contextmanager
def _browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        browser = driver.chromium.launch(headless=False, args=["--disable-extensions"])
        try:
            context = browser.new_context(accept_downloads=False, service_workers="block")
            try:
                yield context
            finally:
                context.close()
        finally:
            browser.close()


class _Gate:
    """A queued POST to the public URL never gains permission retroactively."""

    def __init__(self, page, target):
        self.page = page
        self.target = target
        self.initial = True
        self.loading = True
        self.ticket = None
        self.attachment = None
        self.sent = None
        self.invalid = False

    def _upload(self, request):
        # Remove just the final, private part. Reject truncated captures (some
        # Chromium versions omit file bytes) instead of rebuilding the upload.
        kind = request.headers.get("content-type", "")
        match = re.fullmatch(r"multipart/form-data; boundary=([A-Za-z0-9-]{1,70})", kind)
        data = request.post_data_buffer
        if not match or not data or not self.attachment or len(data) > 16 * 1024 * 1024:
            return None
        boundary = b"\r\n--" + match[1].encode()
        end = boundary + b"--\r\n"
        marker = (boundary + b'\r\nContent-Disposition: form-data; name="jobbird_ticket"\r\n\r\n'
                  + self.ticket.encode() + end)
        if (data.endswith(marker) and data.count(self.ticket.encode()) == 1
                and b"\r\n\r\n" + self.attachment + boundary in data):
            return data[:-len(marker)] + end

    def __call__(self, route):
        try:
            request = route.request
            if request.frame == self.page.main_frame and request.is_navigation_request():
                if self.initial and request.method == "GET" and request.url == self.target:
                    self.initial = False
                    return route.fallback()
                if (not self.invalid and self.ticket and request.url == self.target
                        and self.sent is None and request.method == "POST"
                        and (upload := self._upload(request))):
                    self.sent = request
                    self.ticket = None
                    return route.fallback(post_data=upload)
                self.invalid = True
            elif (self.loading and request.method == "GET"
                  and request.resource_type in ("script", "stylesheet", "font", "image")
                  and request.url.startswith(("https://jobs.lever.co/", "https://assets.lever.co/"))):
                return route.fallback()
        except Exception:
            self.invalid = True
        try:
            route.abort()
        except Exception:
            self.invalid = True

    def navigated(self, frame):
        if frame == self.page.main_frame and frame.url != self.target:
            self.invalid = True

    def block_redirects(self, session):
        # Playwright routes only see the first request of a redirect chain.
        # Stop redirects before Chromium can repeat a POST, even to the same URL.
        def response(event):
            args = {"requestId": event["requestId"]}
            try:
                if 300 <= event.get("responseStatusCode", 0) < 400:
                    self.invalid = True
                    session.send("Fetch.failRequest", {**args, "errorReason": "BlockedByClient"})
                else:
                    session.send("Fetch.continueResponse", args)
            except Exception:
                self.invalid = True

        session.on("Fetch.requestPaused", response)
        session.send("Fetch.enable", {"patterns": [{"requestStage": "Response"}]})


# Installed before site scripts. Only the handle held by this browser session can
# arm a click. Only a synchronous, unchanged submission from that click gets
# the one-use marker, after the page's submit handlers have run.
_INIT = r"""
(key => {
  if (window !== top) return
  const require = ok => { if (!ok) throw Error('Unsupported form') }
  const all = selector => Array.from(document.querySelectorAll(selector))
  function one(selector) {
    const nodes = all(selector)
    require(nodes.length === 1)
    return nodes[0]
  }
  const visible = el => el.checkVisibility({visibilityProperty:true, opacityProperty:true})
                         && el.getClientRects().length > 0
  const identities = new WeakMap()
  let next = 0
  function id(item) {
    if (!identities.has(item)) identities.set(item, ++next)
    return identities.get(item)
  }
  let target, title, original, resume, reviewed, reviewedEntries, active, clicked = false
  const normalize = s => s.trim().replace(/\s+/g, ' ')
  function verify() {
    const heading = one('h2')
    require(location.href === target && visible(heading) && normalize(heading.innerText) === normalize(title))
    const form = one('form'), button = one('#btn-submit')
    require(form === one('#application-form') && (!original || form === original)
      && form.action === target && form.method === 'post' && form.enctype === 'multipart/form-data'
      && !form.target && !form.noValidate && form.elements.length <= 500
      && !document.querySelector('base, [formaction], [formtarget], [formmethod], [formenctype], [formnovalidate]'))
    require(button === one('[data-qa=btn-submit]') && button.matches('button[type=button]')
      && button.form === form && visible(button) && !button.matches(':disabled,[aria-disabled=true]'))
    const controls = all('input,textarea,select,button')
    require(controls.length <= 500 && controls.every(el => el.form === form && form.contains(el)))
    for (const el of controls) {
      if (el.type === 'submit' || el.type === 'image') {
        require(el === one('#hcaptchaSubmitBtn') && el.matches('button[type=submit]') && !visible(el))
      }
    }
    const inputs = {}
    for (const [name, type, qa] of [
      ['name','text','name-input'], ['email','email','email-input'],
      ['phone','text','phone-input'], ['location','text','location-input'], ['resume','file','input-resume']
    ]) {
      const selector = '[name="' + name + '"], [data-qa="' + qa + '"]'
      if (['phone','location'].includes(name) && !document.querySelector(selector)) continue
      const el = one(selector)
      require(el.matches('input[type="' + type + '"]') && el.dataset.qa === qa && el.name === name
        && !el.matches(':disabled,[readonly],[multiple],[aria-disabled=true]'))
      if (name === 'resume') require(el === one('#resume-upload-input'))
      else require(visible(el))
      inputs[name] = el
    }
    require(!resume || inputs.resume.files[0] === resume)
    return {form, button, controls, inputs}
  }

  function snapshot({form, button, controls, inputs} = verify(), entries) {
    const html = document.documentElement.outerHTML
    require(html.length <= 2000000 && !document.querySelector(
      'object, iframe, [contenteditable], .h-captcha, .g-recaptcha, [data-sitekey]'))
    const missing = new Set()
    const fields = []
    const required = new Set(['name','email','resume','location'])
    const markers = '[required], [aria-required]:not([aria-required=false]), ' +
                    '[data-required]:not([data-required=false]), .required, .application-question-required'
    const questions = controls.filter(el => el.tagName !== 'BUTTON')
    const marked = new Set()
    const marks = form.querySelectorAll(markers)
    require(marks.length <= 1000)
    for (const mark of marks) {
      if (questions.includes(mark)) {
        marked.add(mark)
        continue
      }
      const label = mark.closest('label')
      const group = mark.closest('.application-question, fieldset')
      const matches = questions.filter(el => el.type !== 'hidden'
        && (label ? label.control === el : mark.contains(el) || group?.contains(el)))
      require(matches.length > 0)
      for (const el of matches) marked.add(el)
    }
    for (const el of questions) {
      const {name, type, value} = el
      require(el === inputs.resume || ['text','email','tel','url','hidden','number','date',
        'radio','checkbox','textarea','select-one','select-multiple','search'].includes(type))
      const labels = Array.from(el.labels || [], label => label.textContent)
      // Associated labels already belong to their control through el.labels.
      const prompt = el.closest('.application-question')?.querySelector('.application-label')
      if (prompt && !prompt.closest('label')?.control) labels.push(prompt.textContent)
      const mandatory = required.has(name) || marked.has(el)
        || labels.some(s => /[*\u2731]|\brequired\b/i.test(s))
      const disabled = el.matches(':disabled')
      const files = Array.from(el.files || [], f => [id(f), f.name, f.size, f.type, f.lastModified])
      require(!files.length || (el === inputs.resume && files.length === 1))
      const selected = Array.from(el.options || [], option => option.selected)
      const checked = !!el.checked
      let filled = !!value.trim()
      if (type === 'radio') filled = questions.some(r => r.type === type && r.name === name
        && !r.matches(':disabled') && r.checked)
      if (type === 'checkbox') filled = checked && !el.indeterminate
      if (type === 'file') filled = files.length > 0 && files.every(f => f[2] > 0)
      if (el.options) filled = Array.from(el.selectedOptions).some(o => !o.matches(':disabled') && o.value.trim())
      if ((mandatory && (!name || disabled || !filled)) || !el.validity.valid
          || el.getAttribute('aria-invalid') === 'true') missing.add(name || 'required')
      fields.push({id:id(el), name, type, value, checked, selected, disabled, mandatory, files,
                   indeterminate:!!el.indeterminate})
      // Preserve successful controls in document order without firing formdata during review.
      if (!entries || !name || disabled || el.closest('datalist')) continue
      if (el.options) {
        for (const option of el.selectedOptions)
          if (!option.matches(':disabled')) entries.push([name, option.value])
      } else if (checked || !['radio','checkbox'].includes(type)) {
        entries.push([name, type === 'file' ? el.files[0] : value])
      }
    }
    return {fields, missing:[...missing], html, button:id(button)}
  }

  function fill({contacts, file}) {
    const verified = verify()
    snapshot(verified)
    const {inputs} = verified
    require(!resume && !inputs.resume.files.length && !document.querySelector('[name=resumeStorageId]')?.value)
    for (const [name, value] of Object.entries(contacts))
      require(inputs[name] && (!inputs[name].value || inputs[name].value === value))
    const transfer = new DataTransfer()
    resume = new File([Uint8Array.from(atob(file.data), c => c.charCodeAt(0))],
                      file.name, {type:file.mimeType})
    transfer.items.add(resume)
    inputs.resume.files = transfer.files
    for (const [name, value] of Object.entries(contacts)) inputs[name].value = value
    for (const name of [...Object.keys(contacts), 'resume']) {
      for (const event of ['input','change']) inputs[name].dispatchEvent(new Event(event, {bubbles:true}))
    }
    verify()
    for (const [name, value] of Object.entries(contacts)) require(inputs[name].value === value)
  }

  function stop(e) {
    e.preventDefault()
    e.stopImmediatePropagation()
  }
  addEventListener('click', e => {
    const button = e.target.closest?.('#btn-submit,button,input[type=submit],input[type=image]')
    if (!button) return
    if (active && button === active.button && !active.started) active.started = true
    else if (button.id === 'btn-submit' || ['submit','image'].includes(button.type)) stop(e)
  }, true)
  function begin(form) {
    if (!active?.started || form !== original || active.submitting) return false
    try {
      if (JSON.stringify(snapshot()) !== reviewed) return false
    } catch { return false }
    active.submitting = true
    return true
  }
  addEventListener('submit', e => { if (!e.isTrusted || !begin(e.target)) stop(e) }, true)
  const nativeSubmit = HTMLFormElement.prototype.submit
  HTMLFormElement.prototype.submit = function() {
    if (begin(this)) nativeSubmit.call(this)
  }
  function matchesReview(data) {
    const entries = Array.from(data)
    return entries.length === reviewedEntries.length && entries.every(([k,v], i) =>
      k === reviewedEntries[i][0] && v === reviewedEntries[i][1])
  }
  addEventListener('formdata', e => {
    if (!active?.submitting || e.target !== original || active.used || !e.isTrusted) return
    active.used = true
    if (!matchesReview(e.formData)) return
    addEventListener('formdata', last => {
      if (last !== e || !active) return
      if (!matchesReview(e.formData)) return
      if (JSON.stringify(snapshot()) !== reviewed) return
      e.stopImmediatePropagation()
      e.formData.append('jobbird_ticket', active.ticket)
      active.stamped = true
    }, {once:true})
  }, true)

  Object.defineProperty(window, '__jobbird', {value: secret => {
    require(secret === key)
    return {
      init(args) {
        target = args.target
        title = args.title
        original = verify().form
      },
      fill,
      snapshot() {
        require(resume && !clicked)
        const entries = []
        const state = snapshot(verify(), entries)
        reviewed = JSON.stringify(state)
        reviewedEntries = entries
        return state
      },
      submit({state, ticket}) {
        require(!clicked && reviewed && reviewed === JSON.stringify(state))
        const current = snapshot()
        require(!current.missing.length && reviewed === JSON.stringify(current))
        clicked = true
        active = {button:one('#btn-submit'), ticket}
        try {
          active.button.click()
          return !!active.stamped
        } finally {
          active = null
        }
      }
    }
  }})
})
"""


class LeverForm:
    def __init__(self, page, gate, handle):
        self._page = page
        self._gate = gate
        self._handle = handle

    def _run(self, method, args=None):
        try:
            if not self._gate.invalid:
                return self._handle.evaluate("(form, a) => form[a.method](a.args)",
                                             {"method": method, "args": args})
        except Exception:
            pass
        raise ValueError(_STOP) from None

    def fill(self, contacts: dict, attachment: dict):
        try:
            if (not {"name", "email"} <= contacts.keys() <= {"name", "email", "phone"}
                    or not all(isinstance(value, str) and value.strip() for value in contacts.values())
                    or not isinstance(attachment["buffer"], bytes)
                    or not 0 < len(attachment["buffer"]) <= 10 * 1024 * 1024
                    or not re.fullmatch(r"[^/\\\x00-\x1f]{1,255}", attachment["name"])):
                raise ValueError
            file = {"name": attachment["name"], "mimeType": attachment["mimeType"],
                    "data": b64encode(attachment["buffer"]).decode("ascii")}
            self._run("fill", {"contacts": contacts, "file": file})
            self._gate.attachment = attachment["buffer"]
        except Exception:
            raise ValueError(_STOP) from None

    def snapshot(self) -> dict:
        return self._run("snapshot")

    def submit(self, snapshot: dict) -> bool:
        gate = self._gate
        if gate.sent or gate.invalid:
            raise ValueError(_STOP)
        gate.ticket = token_hex(24)
        try:
            with self._page.expect_navigation(wait_until="domcontentloaded", timeout=_TIMEOUT) as nav:
                if not self._run("submit", {"state": snapshot, "ticket": gate.ticket}):
                    raise RuntimeError
            response = nav.value
            return bool(not gate.invalid and gate.sent and response and response.request == gate.sent
                        and response.status == 200 and self._page.evaluate(r"""target => {
              const headings = document.querySelectorAll('h1,h2,h3,h4,h5,h6,[role~="heading" i]')
              const headers = Array.from(headings).filter(h =>
                h.checkVisibility({visibilityProperty:true, opacityProperty:true}))
              return location.href === target && !document.querySelector('form') && headers.length > 0
                && headers.every(h => /^application submitted[.!]?$/i.test(h.innerText.trim()))
            }""", gate.target))
        except ValueError:
            raise ValueError(_STOP) from None
        except Exception:
            return False
        finally:
            gate.ticket = None


@contextmanager
def open_form(url: str, title: str):
    stack = ExitStack()
    try:
        try:
            job = links.identify(url)
            if job["provider"] != "lever" or job["url"] != url or not title.strip():
                raise ValueError
            context = stack.enter_context(_browser())
            key = token_hex(24)
            context.add_init_script(_INIT + "('" + key + "')")
            context.route_web_socket("**/*", lambda socket: socket.close())
            page = context.new_page()
            gate = _Gate(page, url + "/apply")
            page.on("framenavigated", gate.navigated)
            context.route("**/*", gate)
            gate.block_redirects(context.new_cdp_session(page))
            response = page.goto(gate.target, wait_until="load", timeout=_TIMEOUT)
            gate.loading = False
            if not response or response.status != 200 or gate.invalid or gate.initial:
                raise ValueError
            handle = page.evaluate_handle("key => window.__jobbird(key)", key)
            form = LeverForm(page, gate, handle)
            form._run("init", {"target": gate.target, "title": title})
        except Exception:
            raise ValueError(_STOP) from None
        yield form
    finally:
        try:
            stack.close()
        except Exception:
            raise ValueError(_STOP) from None
