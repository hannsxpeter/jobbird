"""One employer-authorized API form. The caller owns approval and public job checks."""

from base64 import b64encode
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import http.client
import json
from pathlib import PurePath
import re
from secrets import token_hex
import ssl
from threading import Lock
from time import monotonic
from types import MappingProxyType

from . import boards, links, resume, workable


_STOP = "Could not verify this employer application form."
_LIMIT = 1024 * 1024
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
_LABELS = {
    "name": ("name", "full name"), "first_name": ("first name",), "last_name": ("last name",),
    "email": ("email", "email address"), "phone": ("phone", "phone number"),
    "resume": ("resume", "résumé", "resume/cv", "resume / cv", "cv"),
    "cover_letter": ("cover letter",), "address": ("address",),
    "headline": ("headline",), "summary": ("summary",),
}


def _require(ok):
    if not ok:
        raise ValueError(_STOP)


def _text(value, limit=254):
    return type(value) is str and 0 < len(value) <= limit and value.isprintable() and value == value.strip()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _base64(data):
    return b64encode(data).decode("ascii")


@dataclass(frozen=True, slots=True, repr=False)
class _Target:
    kind: str
    url: str
    title: str
    public_description: str
    board: str
    number: str
    host: str
    read_path: str
    submit_path: str
    auth: str


def _target(url, title, board, key, public_description):
    _require(type(url) is str and _text(title, 500) and _text(board, 100) and _text(key, 4096)
             and key.isascii() and ":" not in key and " " not in key and type(public_description) is str)
    description = boards._text(public_description)
    info = links.identify(url)
    kind, number = info["provider"], info["id"]
    _require(info["kind"] == "job" and url == info["url"])
    if kind == "workable":
        _require(workable.account(url) == board and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", board)
                 and re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", key))
        number = url.rstrip("/").rsplit("/", 1)[1]
        path = f"/spi/v3/jobs/{number}/"
        return _Target(kind, url, title, description, board, number, board + ".workable.com",
                       path + "application_form", path + "candidates", "Bearer " + key)
    _require(kind in ("greenhouse", "ashby") and info["slug"] == board)
    auth = "Basic " + _base64((key + ":").encode())
    if kind == "greenhouse":
        path = f"/v1/boards/{board}/jobs/{number}"
        return _Target(kind, url, title, description, board, number, "boards-api.greenhouse.io",
                       path + "?questions=true", path, auth)
    return _Target(kind, url, title, description, board, number, "api.ashbyhq.com",
                   "/jobPosting.info", "/applicationForm.submit", auth)


def _request(job, *, submit=False, body=None, mime="application/json", before_send=None):
    headers = {"Accept": "application/json"}
    if submit or job.kind != "greenhouse":
        headers["Authorization"] = job.auth
    if body is not None:
        headers["Content-Type"] = mime
    path = job.submit_path if submit else job.read_path
    method = "GET" if body is None else "POST"
    status = 201 if submit and job.kind == "workable" else 200
    # Direct verified TLS, including when the process has proxy or TLS logging settings.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    deadline = monotonic() + 15
    connection = http.client.HTTPSConnection(job.host, timeout=8, context=context)
    try:
        connection.set_debuglevel(0)
        if submit:
            # Authorize once on an established TLS connection, with no implicit reconnect.
            connection.auto_open = False
            connection.connect()
            _require(monotonic() < deadline)
            _require(before_send() is True)
        connection.request(method, path, body=body, headers=headers)
        with connection.getresponse() as response:
            _require(response.status == status and not response.getheader("Content-Encoding")
                     and response.getheader("Content-Type", "").split(";")[0].strip().lower() == "application/json")
            size = response.length
            _require(size is None or 0 < size <= _LIMIT)
            data = bytearray()
            while True:
                chunk = response.read1(min(65536, _LIMIT + 1 - len(data)))
                _require(monotonic() <= deadline and len(data) + len(chunk) <= _LIMIT)
                if not chunk:
                    break
                data.extend(chunk)
            _require(size is None or len(data) == size)
    finally:
        connection.close()
    result = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
    _require(type(result) is dict)
    return result


def _check_description(job, row, field):
    value = row.get(field)
    if value in (None, ""):
        return
    _require(type(value) is str)
    if field != "descriptionPlain":
        # Never let a matching plain description mask different HTML.
        value = boards._description(row, None, field, encoded=field == "content")
    _require(boards._text(value) == job.public_description)


def _greenhouse(job, data):
    _require(data.keys() <= set("""
        id title absolute_url questions location_questions data_compliance compliance demographic_questions
        internal_job_id requisition_id updated_at first_published location language metadata company_name
        content departments offices pay_input_ranges
    """.split()))
    _require(str(data["id"]) == job.number and data["title"] == job.title and data["absolute_url"] == job.url
             and data.get("demographic_questions") is None
             and all(data.get(k, []) == [] for k in ("location_questions", "compliance", "data_compliance")))
    _check_description(job, data, "content")
    rows = data["questions"]
    _require(type(rows) is list and len(rows) <= 6)
    for row in rows:
        _require(row.keys() <= {"label", "required", "fields", "description"} and row.get("description") in (None, ""))
        fields = row["fields"]
        name = fields[0]["name"]
        if name in ("resume", "cover_letter"):
            upload = {"name": name, "type": "input_file"}
            _require(fields in ([upload], [upload, {"name": name + "_text", "type": "textarea"}]))
        else:
            _require(name in ("first_name", "last_name", "email", "phone")
                     and fields == [{"name": name, "type": "input_text"}])
        yield name, row["label"], row["required"]


def _ashby(job, data):
    _require(data.keys() == {"success", "results"} and data["success"] is True)
    row = data["results"]
    _require(row.keys() <= set("""
        id title status descriptionPlain descriptionHtml descriptionSocial descriptionParts departmentName
        teamName teamNameHierarchy jobId locationName locationAddress locationIds linkedData publishedDate
        applicationDeadline address isRemote workplaceType employmentType applicationFormDefinition
        applicationFormDefinitionId surveyFormDefinitions isListed jobBoardAssociations suppressDescriptionOpening
        suppressDescriptionClosing externalLink applyLink compensation updatedAt applicationLimitCalloutHtml
        applicationConfirmationEmailTemplateId
    """.split()))
    _require(row["id"] == job.number and row["title"] == job.title and row["externalLink"] == job.url
             and row["isListed"] is True and row.get("status", "Published") == "Published"
             and row.get("applyLink", job.url) in (job.url, job.url + "/application")
             and row["surveyFormDefinitions"] == [] and row.get("applicationDeadline") is None
             and row.get("applicationLimitCalloutHtml") is None and row.get("descriptionSocial") in (None, "")
             and all(row.get(k) in (None, "", [], {}) for k in ("descriptionParts", "linkedData")))
    _check_description(job, row, "descriptionPlain")
    _check_description(job, row, "descriptionHtml")
    definition = row["applicationFormDefinition"]
    sections = definition["sections"]
    _require(definition.keys() == {"sections"} and type(sections) is list and 1 <= len(sections) <= 4)
    types = {"name": "String", "email": "Email", "phone": "Phone", "resume": "File"}
    ids = set()
    for section in sections:
        _require(section.keys() <= {"fields", "title", "descriptionHtml", "descriptionPlain"}
                 and section.get("title") in (None, "", "Application", "Personal Information", "Contact Information")
                 and type(section["fields"]) is list and 1 <= len(section["fields"]) <= 4)
        for entry in section["fields"]:
            _require(entry.keys() <= {"isRequired", "field", "descriptionHtml", "descriptionPlain"}
                     and all(obj.get(k) in (None, "") for obj in (section, entry)
                             for k in ("descriptionPlain", "descriptionHtml")))
            field = entry["field"]
            _require(field.keys() <= {"id", "type", "path", "humanReadablePath", "title", "isNullable",
                                      "selectableValues"} and field.get("selectableValues") in (None, []))
            name = field["path"].removeprefix("_systemfield_")
            _require(field["path"] == "_systemfield_" + name and field["type"] == types[name]
                     and field["humanReadablePath"].lower() in _LABELS[name] and type(field["isNullable"]) is bool
                     and _text(field["id"]) and field["id"] not in ids)
            ids.add(field["id"])
            yield name, field["title"], entry["isRequired"]


def _workable(data, file):
    _require(data.keys() == {"questions", "form_fields"} and data["questions"] == [])
    rows = data["form_fields"]
    _require(type(rows) is list and len(rows) <= 8)
    types = {"name": "string", "email": "string", "phone": "string", "resume": "file",
             "address": "string", "headline": "string", "summary": "free_text", "cover_letter": "free_text"}
    for row in rows:
        name = row["key"]
        keys = {"key", "type", "label", "required"}
        if name == "resume":
            keys.update(("supported_file_types", "max_file_size"))
            extensions = row["supported_file_types"]
            _require(type(row["max_file_size"]) is int and row["max_file_size"] >= len(file["buffer"])
                     and type(extensions) is list and len(extensions) <= 32
                     and all(_text(ext, 16) for ext in extensions)
                     and file["name"].rsplit(".", 1)[1].lower() in extensions)
        _require(row.keys() == keys and row["type"] == types[name])
        yield name, row["label"], row["required"]


def _definition(job, contacts, file):
    query = _json({"jobPostingId": job.number}) if job.kind == "ashby" else None
    data = _request(job, body=query)
    supplied = set(contacts) | {"resume"}
    if job.kind == "greenhouse":
        supplied.remove("name")
        questions = _greenhouse(job, data)
    elif job.kind == "ashby":
        questions = _ashby(job, data)
    else:
        questions = _workable(data, file)
    seen = set()
    for name, label, required in questions:
        _require(name not in seen and label.lower() in _LABELS[name] and type(required) is bool
                 and (not required or name in supplied))
        seen.add(name)
    if job.kind == "workable":
        seen.update(("name", "email"))  # Standard candidate attributes outside form_fields.
    _require(supplied <= seen)
    return sha256(_json(data)).hexdigest()


def _inputs(job, contacts, attachment):
    from .apply import _EMAIL, _PHONE, _TYPES

    _require(type(contacts) is dict and type(attachment) is dict and len(contacts) <= 5 and len(attachment) == 3)
    values, file = contacts.copy(), attachment.copy()
    required = {"name", "email"}
    if job.kind == "greenhouse":
        required.update(("first_name", "last_name"))
    _require(all(type(k) is str for k in (*values, *file)) and required <= values.keys() <= required | {"phone"}
             and all(_text(value) for value in values.values()) and _EMAIL.fullmatch(values["email"])
             and ("phone" not in values or _PHONE.fullmatch(values["phone"])))
    _require(file.keys() == {"name", "mimeType", "buffer"} and _text(file["name"], 255)
             and not re.search(r'[/\\"<>:|?*]', file["name"]) and _text(file["mimeType"])
             and _TYPES.get(PurePath(file["name"]).suffix.lower()) == file["mimeType"]
             and type(file["buffer"]) is bytes and 0 < len(file["buffer"]) <= resume._MAX_FILE)
    return MappingProxyType(values), MappingProxyType(file)


def _multipart(job, values, file):
    boundary = token_hex(24)
    fields = [{"path": "_systemfield_" + name, "value": values[name]}
              for name in ("name", "email", "phone") if name in values]
    fields.append({"path": "_systemfield_resume", "value": "resume_1"})
    parts = [("jobPostingId", job.number.encode()), ("allowSubmissionForUnpublishedJobPosting", b"false"),
             ("applicationForm", _json({"fieldSubmissions": fields})), ("resume_1", file["buffer"])]
    body = bytearray()
    for name, data in parts:
        _require(boundary.encode() not in data)
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'.encode())
        if name == "resume_1":
            body.extend(f'; filename="{file["name"]}"\r\nContent-Type: {file["mimeType"]}'.encode())
        body.extend(b"\r\n\r\n" + data + b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())
    return bytes(body), "multipart/form-data; boundary=" + boundary


def _application(job, values, file):
    if job.kind == "ashby":
        return _multipart(job, values, file)
    if job.kind == "greenhouse":
        body = {k: v for k, v in values.items() if k != "name"}
        body.update(resume_content=_base64(file["buffer"]), resume_content_filename=file["name"])
    else:
        upload = {"name": file["name"], "data": _base64(file["buffer"])}
        body = {"sourced": False, "candidate": {**values, "resume": upload}}
    return _json(body), "application/json"


def _confirmed(job, response):
    if job.kind == "greenhouse":
        return response == {"message": "Thank you for applying."}
    if job.kind == "ashby":
        result = response["results"]
        messages = result["formMessages"]
        return (response.keys() == {"success", "results"} and response["success"] is True
                and result.keys() == {"submittedFormInstance", "formMessages"}
                and _UUID.fullmatch(result["submittedFormInstance"]["id"]) is not None
                and messages.keys() <= {"blocked", "blockMessageForCandidateHtml"}
                and messages["blocked"] is False and messages.get("blockMessageForCandidateHtml") is None)
    candidate = response["candidate"]
    return (response.keys() == {"status", "candidate"} and response["status"] == "created"
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", candidate["id"]) is not None
            and candidate["sourced"] is False
            and candidate["account"]["subdomain"] == job.board and candidate["job"]["shortcode"] == job.number
            and candidate["job"].get("title", job.title) == job.title)


class _Form:
    __slots__ = ("_lock", "_job", "_values", "_file", "_token", "_reviewed")

    def __init__(self, job):
        self._lock = Lock()
        self._job = job
        self._values = self._file = self._reviewed = None
        self._token = token_hex(16)

    def __copy__(self):
        raise TypeError("An employer API form is single-use.")

    def fill(self, contacts, attachment):
        with self._lock:
            _require(self._job and self._values is None)
            self._values, self._file = _inputs(self._job, contacts, attachment)

    def _state(self, job):
        file = self._file
        definition = _definition(job, self._values, file)
        upload = dict(name=file["name"], mimeType=file["mimeType"], sha256=sha256(file["buffer"]).hexdigest())
        return dict(url=job.url, title=job.title, session=self._token, definition=definition,
                    missing=[], fields={**self._values, "resume": upload})

    def snapshot(self) -> dict:
        with self._lock:
            _require(self._job and self._values is not None)
            try:
                state = self._state(self._job)
                current = _json(state)
                if self._reviewed is None:
                    self._reviewed = current
                elif current != self._reviewed:
                    self._job = None
                return state
            except Exception:
                self._job = None
            raise ValueError(_STOP)

    def submit(self, state, *, before_send) -> bool:
        if not self._lock.acquire(blocking=False):
            return False
        try:
            # Consume the only attempt before any I/O, even on an ambiguous failure.
            job, self._job = self._job, None
            if (not job or not self._reviewed or not callable(before_send) or type(state) is not dict
                    or type(state.get("missing")) is not list or _json(state) != self._reviewed):
                return False
            body, mime = _application(job, self._values, self._file)
            if _json(self._state(job)) != self._reviewed:
                return False
            return _confirmed(job, _request(job, submit=True, body=body, mime=mime, before_send=before_send))
        except Exception:
            return False
        finally:
            self._lock.release()

    def _close(self):
        with self._lock:
            self._job = self._values = self._file = self._reviewed = None


@contextmanager
def open_form(url, title, *, key, board, public_description):
    """Bind one exact job and operator-supplied employer key for the lifetime of this form."""
    form = _Form(_target(url, title, board, key, public_description))
    try:
        yield form
    finally:
        form._close()
