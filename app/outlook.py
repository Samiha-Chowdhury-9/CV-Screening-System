"""Read CV attachments from one explicitly chosen recruiting folder."""
import hashlib
import re
import time
from pathlib import PureWindowsPath
from urllib.parse import quote, urlsplit
from uuid import UUID

import requests

from scoring import ImportIssue, MAX_FILE_MB, import_cvs

GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN = "https://login.microsoftonline.com"
LIMIT = MAX_FILE_MB * 1024 * 1024


class ConnectionProblem(ValueError):
    pass


def begin_login(tenant, client, shared):
    try:
        client = str(UUID(client.strip()))
    except ValueError:
        raise ConnectionProblem("Enter the Application (client) ID from your Microsoft app registration.") from None
    if tenant == "consumers":
        if shared:
            raise ConnectionProblem("Personal sign-in can read only the signed-in mailbox.")
    else:
        try:
            tenant = str(UUID(tenant.strip()))
        except ValueError:
            raise ConnectionProblem("Enter your organization's Directory (tenant) ID.") from None
    base = f"{LOGIN}/{tenant}/oauth2/v2.0"
    scope = "Mail.Read.Shared" if shared else "Mail.Read"
    r = requests.post(base + "/devicecode", data={"client_id":client, "scope":f"https://graph.microsoft.com/{scope}"},
                      timeout=20, allow_redirects=False)
    if r.status_code != 200:
        raise ConnectionProblem("Microsoft could not start sign-in. Check the app IDs, delegated permissions and public client setting.")
    data = r.json()
    return dict(base=base, client=client, code=data["device_code"], user_code=data["user_code"],
                uri=data["verification_uri"], expires=time.monotonic()+data["expires_in"],
                interval=data.get("interval",5))


def finish_login(login):
    while time.monotonic() < login["expires"]:
        time.sleep(login["interval"])
        r = requests.post(login["base"]+"/token", data={
            "grant_type":"urn:ietf:params:oauth:grant-type:device_code",
            "client_id":login["client"],"device_code":login["code"],
        }, timeout=20, allow_redirects=False)
        data = r.json()
        if r.status_code == 200:
            return data["access_token"]
        if data.get("error") == "slow_down":
            login["interval"] += 5
        elif data.get("error") != "authorization_pending":
            raise ConnectionProblem("Microsoft did not complete sign-in. Start a new sign-in and check your organization's access settings.")
    raise ConnectionProblem("The sign-in code expired. Start a new sign-in.")


class Mailbox:
    def __init__(self, token, shared=""):
        self.token = token
        self.base = GRAPH + ("/users/"+quote(shared, safe="") if shared else "/me")

    def get(self, url, raw=False):
        if not url.startswith(GRAPH+"/") or urlsplit(url).netloc != "graph.microsoft.com":
            raise ConnectionProblem("Microsoft returned an unexpected page address.")
        for attempt in range(4):
            with requests.get(url, headers={"Authorization":"Bearer "+self.token},
                              timeout=(10,45), stream=raw, allow_redirects=False) as r:
                if r.status_code in (429,502,503,504) and attempt < 3:
                    delay = r.headers.get("Retry-After", "")
                    seconds = int(delay) if delay.isdigit() else 2**attempt
                    if seconds > 60:
                        raise ConnectionProblem(f"Microsoft requested a pause of {seconds} seconds. Retry after that interval.")
                    time.sleep(seconds)
                    continue
                if r.status_code != 200:
                    raise ConnectionProblem(f"Microsoft returned HTTP {r.status_code}. Check mailbox access or sign in again, then retry.")
                if not raw:
                    return r.json()
                data = bytearray()
                for chunk in r.iter_content(65536):
                    data.extend(chunk)
                    if len(data) > LIMIT:
                        raise OverflowError("Attachment exceeds the import limit.")
                return bytes(data)

    def items(self, url):
        seen = set()
        while url:
            if url in seen:
                raise ConnectionProblem("Microsoft repeated a page of results. Retry the import.")
            seen.add(url)
            page = self.get(url)
            yield from page["value"]
            url = page.get("@odata.nextLink")

    def folder(self, folder_path):
        parts = [p.strip() for p in folder_path.split("/") if p.strip()]
        if not parts:
            raise ConnectionProblem("Enter the path to a recruiting folder.")
        collection = self.base + "/mailFolders"
        for part in parts:
            matches = [r for r in self.items(collection+"?$select=id,displayName")
                       if r["displayName"].casefold() == part.casefold()]
            if len(matches) != 1:
                raise ConnectionProblem(f"Could not uniquely locate the folder '{part}'. Use its displayed Outlook folder path.")
            url = self.base+"/mailFolders/"+quote(matches[0]["id"],safe="")
            collection = url+"/childFolders"
        return url


def cv_attachment(attachments):
    files = [a for a in attachments if not a.get("isInline")]
    if len(files) > 1:
        named = [a for a in files if re.search(r"(?:\bcv\b|resume|résumé|curriculum|[_-]cv(?:[_.-]|$))",
                                              a.get("name",""), re.I)]
        if len(named) == 1:
            files = named
    if len(files) != 1:
        return None, "No unambiguous CV attachment. Check the original message."
    file = files[0]
    if file.get("@odata.type") != "#microsoft.graph.fileAttachment" or not file.get("name","").lower().endswith((".pdf",".txt")):
        return None, "Needs a PDF or text CV attachment. Check the original message."
    if re.search(r"cover[ _-]*letter|certificate|portfolio",file["name"],re.I):
        return None, "Attachment appears to be a supporting document."
    if file.get("size",0) > LIMIT:
        return None, f"Attachment exceeds {MAX_FILE_MB} MB."
    return file, ""


def collect(mail, path, progress, archive=None):
    folder = mail.folder(path)
    query = "?$select=id,from,subject,webLink,hasAttachments&$top=100"

    def applications():
        seen_messages = set()
        for msg in mail.items(folder+"/messages"+query):
            mid = msg["id"]
            if mid in seen_messages:
                continue
            seen_messages.add(mid)
            sender = (msg.get("from") or {}).get("emailAddress",{}).get("address","").strip().casefold()
            base = mail.base + "/messages/" + quote(mid,safe="") + "/attachments"
            attachments = mail.items(base+"?$select=id,name,size,isInline") if msg.get("hasAttachments") else []
            attachment,reason = cv_attachment(attachments)
            data = None
            if attachment and sender:
                try:
                    data = mail.get(base+"/"+quote(attachment["id"],safe="")+"/$value",raw=True)
                except OverflowError as error:
                    reason = str(error)
            yield mid, sender, msg.get("subject",""), msg.get("webLink",""), (attachment or {}).get("name",""), data, reason

    return collect_applications(applications(), progress, archive)


def collect_applications(applications, progress, archive=None):
    issues, sources, senders = [], [], {}

    def files():
        for mid, sender, subject, link, name, data, reason in applications:
            label = "APP-" + hashlib.sha256(mid.encode()).hexdigest()[:16]
            name = PureWindowsPath(name).name
            sources.append({"Application":label,"Sender":sender,"Subject":subject,
                            "Original file":name,"Outlook message":link})
            progress(len(sources))
            if reason or not sender:
                issues.append(ImportIssue(label,"Manual review",reason or "Missing sender address."))
                continue
            senders[label] = sender
            local_name = label+PureWindowsPath(name).suffix.lower()
            if archive is not None:
                archive.writestr(local_name,data)
            yield local_name, data

    docs, parsing = import_cvs(files())
    # Different readable CVs from one sender may be revisions or forwarded applications.
    # Keep them out of the automatic shortlist until someone resolves the identity.
    from collections import Counter
    counts = Counter(senders[d.candidate_id] for d in docs)
    ranked = []
    for doc in docs:
        if counts[senders[doc.candidate_id]] > 1:
            issues.append(ImportIssue(doc.filename,"Manual review","Multiple distinct CVs from this sender. Verify candidate identity."))
        else:
            ranked.append(doc)
    return ranked, issues + parsing, sources
