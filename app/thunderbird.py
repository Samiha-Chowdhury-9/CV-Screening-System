"""Import a selected, offline-synced Outlook.com folder from Thunderbird on Windows."""
import configparser
import hashlib
import json
import os
import re
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from pathlib import Path

from outlook import ConnectionProblem, LIMIT, collect_applications, cv_attachment


def outlook_folders():
    root = Path(os.environ.get("APPDATA", "")) / "Thunderbird"
    profiles = configparser.ConfigParser(interpolation=None)
    profiles.read(root / "profiles.ini", encoding="utf-8-sig")
    folders = {}
    for section in profiles.sections():
        if not section.startswith("Profile") or not profiles.has_option(section, "Path"):
            continue
        profile = root / profiles[section]["Path"]
        prefs = profile / "prefs.js"
        if not prefs.is_file():
            continue
        servers = {}
        for line in prefs.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.fullmatch(r'user_pref\("mail\.server\.(server\d+)\.(hostname|userName|directory-rel|directory|type)", (".*")\);', line)
            if match:
                servers.setdefault(match[1], {})[match[2]] = json.loads(match[3])
        for server in servers.values():
            host = server.get("hostname", "").lower()
            if server.get("type") != "imap" or host not in {"outlook.office365.com","imap-mail.outlook.com","imap.outlook.com"}:
                continue
            relative = server.get("directory-rel", "")
            if relative.startswith("[ProfD]"):
                store = profile / relative[7:].lstrip("/\\")
            elif server.get("directory"):
                store = Path(server["directory"])
            else:
                store = profile / "ImapMail" / host
            for index in store.rglob("*.msf"):
                folder = index.with_suffix("")
                if folder.is_file():
                    names = [p.removesuffix(".sbd") for p in folder.relative_to(store).parts]
                    label = " / ".join([profile.name, server.get("userName", host), *names])
                    folders[label] = folder
    return dict(sorted(folders.items()))


def mbox_records(stream):
    # Thunderbird stores one message after each unescaped "From " envelope line.
    # Retain headers for manual review even when a message is too large to parse.
    buffer = None
    oversized = False
    for line in stream:
        if line.startswith(b"From "):
            if buffer is not None:
                yield bytes(buffer), oversized
            buffer, oversized = bytearray(), False
        elif buffer is None:
            raise ConnectionProblem("This folder is not a Thunderbird mbox. Check the account's message store type.")
        elif not oversized:
            if len(buffer) + len(line) > 4 * LIMIT:
                del buffer[65536:]
                oversized = True
            else:
                if re.match(br"^>+From ", line):
                    line = line[1:]
                buffer.extend(line)
    if buffer is not None:
        yield bytes(buffer), oversized


def cv_parts(message):
    # Do not descend into forwarded applications or attached messages.
    for part in message.iter_parts() if message.is_multipart() else (message,):
        kind = part.get_content_disposition()
        if kind == "inline":
            continue
        if kind == "attachment" or part.get_filename() or part.get_content_type() == "message/rfc822":
            yield part
        elif part.is_multipart():
            yield from cv_parts(part)


def collect_folder(path, expected, progress):
    def applications(stream):
        seen = {}
        for raw, oversized in mbox_records(stream):
            msg = BytesParser(policy=policy.default).parsebytes(raw)
            flags = int(msg.get("X-Mozilla-Status", "0"), 16) | int(msg.get("X-Mozilla-Status2", "0"), 16)
            if flags & (0x8 | 0x200000):
                continue
            sender = parseaddr(str(msg.get("From", "")))[1].strip().casefold()
            mid = str(msg.get("Message-ID", "")) or hashlib.sha256(raw).hexdigest()
            # Distinct records may share a Message-ID after copying or forwarding.
            occurrence = seen.get(mid, 0) + 1
            seen[mid] = occurrence
            key = mid if occurrence == 1 else f"{mid}/{occurrence}"
            name, data, reason = "", None, ""
            if oversized:
                reason = "Message exceeds the 40 MB import limit."
            elif flags & 0x400:
                reason = "Only part of the message is stored locally. Sync it in Thunderbird."
            else:
                options = [{"name": p.get_filename() or "", "part": p,
                            "@odata.type": "#microsoft.graph.fileAttachment" if not p.is_multipart() else ""}
                           for p in cv_parts(msg)]
                chosen, reason = cv_attachment(options)
                if chosen:
                    name = chosen["name"]
                    data = chosen["part"].get_payload(decode=True)
                    if not data or chosen["part"].defects:
                        reason = "Attachment is incomplete or unreadable. Check the original message."
                    elif len(data) > LIMIT:
                        reason = "Attachment exceeds 10 MB."
            yield key, sender, str(msg.get("Subject", "")), mid, name, data, reason

    try:
        before = path.stat()
        with path.open("rb") as stream:
            docs, issues, sources = collect_applications(applications(stream), progress)
        after = path.stat()
    except (OSError, ValueError) as error:
        if isinstance(error, ConnectionProblem):
            raise
        raise ConnectionProblem("Could not read this Thunderbird folder. Finish syncing it and try again.") from error
    if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
        raise ConnectionProblem("Thunderbird changed this folder during screening. Wait for sync to finish and retry.")
    if len(sources) != expected:
        raise ConnectionProblem(f"Found {len(sources)} locally stored messages, but you entered {expected}. "
                                "Check the folder's total message count and sync all messages before retrying.")
    return docs, issues, sources
