"""Extract CV text, attach source passages, and calculate evidence coverage."""

import csv
import hashlib
import io
import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_FILE_MB = 10
MAX_PAGES = 30
SUPPORTED = "Supported"
PARTIAL = "Partial"
MENTION = "Mention only"
CONTRADICTED = "Non-use stated"
CONFLICT = "Needs verification"
UNKNOWN = "Unresolved"

HEADING = re.compile(
    r"(?i)^\s*(?:(work|professional|relevant|employment)\s+experience|experience|"
    r"(technical\s+|core\s+)?skills(?:\s*(?:&|and)\s*tools)?|tools|"
    r"education|certifications?|training|projects?|(?:personal|academic|selected)\s+projects?|"
    r"contact|summary|professional summary|career objective|profile|hobbies|interests"
    r")\s*:?\s*$"
)
PAST_TENSE = re.compile(
    r"^(?:(?:[A-Z][a-z]{2,}ed|[A-Z][a-z]+ly\s+[a-z]{2,}ed)|"
    r"Built|Wrote|Led|Ran|Made|Oversaw|Set up|Kept)\b"
)
PARAGRAPH_BOUNDARY = re.compile(
    r"\n[ \t]*\n|\n[ \t]*(?=[•●▪◦·]|\s*[-–]\s+)|"
    r"(?<=[.!?])[ \t]+(?=[A-Z])|[ \t]+(?=[•●▪◦])"
)
PASSIVE_MENTION = re.compile(
    r"(?i)\b(?:familiar(?:ity)? with|knowledge of|awareness of|exposure to|"
    r"learning|interested in|aspiring|proficient in|proficiency in|"
    r"certified in|certification in|coursework|currently studying)\b"
)
TRAINING = re.compile(r"\b(?:course|training|workshop|bootcamp|certification|tutorial)\b")
TEAM_ONLY = re.compile(r"\b(?:assisted|helped|supported|contributed|collaborated|partnered)\b")
EXPERIENCE_HINT = re.compile(
    r"\b(?:\d+(?:\.\d+)?\+?\s*(?:years?|yrs?)\b|\d{4}\s*(?:[-–—]|to)\s*(?:\d{4}|present|current))"
)


@dataclass(frozen=True)
class Document:
    candidate_id: str
    filename: str
    pages: tuple[str, ...]
    pdf: bool


@dataclass(frozen=True)
class ImportIssue:
    filename: str
    status: str
    reason: str


@dataclass(frozen=True)
class Evidence:
    status: str
    value: float = 0
    excerpt: str = ""
    source: str = ""
    basis: str = ""


@dataclass(frozen=True)
class Result:
    document: Document
    score: float
    evidence: dict[str, Evidence]
    verification: str


def load_rubric():
    return json.loads(Path(__file__).with_name("rubric.json").read_text(encoding="utf-8"))


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def read_document(filename, content):
    suffix = Path(filename).suffix.lower()
    if len(content) > MAX_FILE_MB * 1024 * 1024:
        raise ValueError(f"File exceeds {MAX_FILE_MB} MB.")
    if suffix == ".txt":
        pages = (content.decode("utf-8-sig"),)
    elif suffix == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise ValueError("File does not have a PDF header.")
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("Password-protected PDF.")
        if len(reader.pages) > MAX_PAGES:
            raise ValueError(f"PDF exceeds {MAX_PAGES} pages.")
        pages = tuple(page.extract_text() or "" for page in reader.pages)
    else:
        raise ValueError("Upload a PDF or a UTF-8 text file.")

    if not pages or not any(text.strip() for text in pages):
        raise ValueError("No selectable text. Review the source, or supply an OCR copy.")
    for index, text in enumerate(pages, 1):
        letters = sum(character.isalpha() for character in text)
        visible = len("".join(text.split()))
        if letters < 40 or letters < visible * 0.35 or "\ufffd" in text:
            source = f"Page {index}" if suffix == ".pdf" else "Text file"
            raise ValueError(f"{source} has too little reliable text. Review the original.")
    return pages, suffix == ".pdf"


def import_cvs(files):
    documents, issues = [], []
    digests, ids = {}, set()
    for filename, content in files:
        filename = Path(filename).name
        candidate_id = Path(filename).stem
        digest = hashlib.sha256(content).digest()
        if digest in digests:
            issues.append(ImportIssue(filename, "Duplicate", f"Same file content as {digests[digest]}."))
            continue
        if candidate_id.casefold() in ids:
            issues.append(ImportIssue(filename, "Duplicate", "Candidate ID already used in this batch."))
            continue
        digests[digest] = filename
        try:
            pages, pdf = read_document(filename, content)
        except UnicodeDecodeError:
            issues.append(ImportIssue(filename, "Manual review", "Text file must use UTF-8."))
        except (PdfReadError, OSError, KeyError, NotImplementedError, TypeError, AttributeError, OverflowError):
            issues.append(ImportIssue(filename, "Manual review", "The PDF could not be read."))
        except ValueError as error:
            issues.append(ImportIssue(filename, "Manual review", str(error)))
        else:
            ids.add(candidate_id.casefold())
            documents.append(Document(candidate_id, filename, pages, pdf))
    return documents, issues


def passages(document):
    section = ""
    for number, text in enumerate(document.pages, 1):
        source = f"Page {number}" if document.pdf else "Text file"
        start = None
        for match in re.finditer(r"[^\n]+", text):
            line = match.group().strip()
            if not line:
                continue
            bullet = line.lstrip("•●▪◦·-– \t")
            if HEADING.fullmatch(bullet):
                if start is not None:
                    yield from split_passage(text[start:match.start()], source, section)
                section = normalize(bullet).rstrip(":")
                start = None
                continue
            if start is not None and (PAST_TENSE.match(bullet) or line != bullet):
                yield from split_passage(text[start:match.start()], source, section)
                start = None
            if start is None:
                start = match.start()
        if start is not None:
            yield from split_passage(text[start:], source, section)


def split_passage(text, source, section):
    for piece in PARAGRAPH_BOUNDARY.split(text):
        excerpt = piece.strip()
        searchable = normalize(excerpt)
        if len(searchable) > 2 and not re.search(r"\S+@\S+\.\S+|https?://", searchable):
            if len(searchable) <= 800:
                yield excerpt, searchable, source, section
            else:
                for line in excerpt.splitlines():
                    if 2 < len(normalize(line)) <= 800:
                        yield line.strip(), normalize(line), source, section


@lru_cache
def matchers(aliases, action, task):
    alternatives = "|".join(re.escape(alias) for alias in sorted(aliases, key=len, reverse=True))
    alias = rf"(?<!\w)(?:{alternatives})(?!\w)"
    negative = (
        rf"\b(?:without|never|did not|didn['’]t|do not|do not have|no experience (?:in|with)|"
        rf"no familiarity with|not (?:used|using|worked with|familiar with|proficient in))"
        rf"(?:\s+\w+){{0,4}}\s+{alias}|{alias}\s+(?:(?:was|were)\s+)?not used\b"
    )
    return (
        re.compile(alias),
        re.compile(rf"\b(?:{action})\b"),
        re.compile(rf"\b(?:{task})\b"),
        re.compile(negative),
    )


def score_criterion(candidates, criterion, keyword_only=False):
    alias, action, task, negative = matchers(
        tuple(criterion["aliases"]), criterion["action"], criterion["task"]
    )
    best = Evidence(UNKNOWN)
    best_quality = (0, False)
    non_use = None
    for excerpt, text, source, section in candidates:
        if not alias.search(text):
            continue
        if keyword_only:
            return Evidence(SUPPORTED, 1, excerpt, source)
        if negative.search(text):
            non_use = Evidence(CONTRADICTED, 0, excerpt, source)
            continue
        if not best.excerpt:
            best = Evidence(MENTION, 0, excerpt, source)
        if (section.startswith(("skills", "technical skills", "core skills", "tools",
                                "education", "certification", "training", "hobbies", "interests"))
                or len(text.split()) < 5 or PASSIVE_MENTION.search(text)
                or (TRAINING.search(text) and not re.search(r"\b(?:project|built|created|developed)\b", text))):
            continue
        action_match, task_match = action.search(text), task.search(text)
        if action_match and task_match:
            value = 0.5 if TEAM_ONLY.match(text.lstrip("•●▪◦·-– ")) or section in (
                "summary", "professional summary", "career objective", "profile"
            ) else 1
        elif action_match and len(text.split()) >= 7:
            value = 0.5
        else:
            continue
        quality = (value, bool(PAST_TENSE.match(excerpt.lstrip("•●▪◦·-– "))))
        if quality > best_quality:
            best = Evidence(SUPPORTED if value == 1 else PARTIAL, value, excerpt, source)
            best_quality = quality

    if non_use and best.value:
        # The passages may refer to different roles. Keep that uncertainty visible.
        return Evidence(CONFLICT, 0, non_use.excerpt, non_use.source)
    return non_use or best


def rank_cvs(documents, criteria, weights, minimum_years=0, *, keyword_only=False,
             assessed_evidence=None):
    if len(criteria) != len(weights) or any(weight <= 0 for weight in weights):
        raise ValueError("Every criterion needs a positive weight.")
    total = sum(weights)
    results = []
    for document in documents:
        if assessed_evidence is None:
            candidates = list(passages(document))
            evidence = {item["id"]: score_criterion(candidates, item, keyword_only) for item in criteria}
        else:
            evidence = assessed_evidence[document.candidate_id]
        score = 100 * sum(weight * evidence[item["id"]].value
                          for item, weight in zip(criteria, weights)) / total
        verification = ""
        if minimum_years:
            found = any(EXPERIENCE_HINT.search(normalize(page)) for page in document.pages)
            verification = (f"Verify {minimum_years}+ years of relevant experience. "
                            + ("Dates or durations found." if found else "Clear dates or durations were not found."))
        results.append(Result(document, score, evidence, verification))
    return sorted(results, key=lambda result: (-result.score, result.document.candidate_id.casefold()))


def spreadsheet_text(value):
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def results_csv(results, issues, criteria, weights, dataset="published_sample_demo"):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    leading = ["rank", "candidate_id", "filename", "result", "evidence_coverage_percent",
               "experience_verification", "import_issue", "demo_dataset"]
    columns = [f"{item['id']}_{field}" for item in criteria
               for field in ("weight", "status", "source", "excerpt", "basis")]
    writer.writerow(leading + columns)
    for rank, result in enumerate(results, 1):
        row = [rank, spreadsheet_text(result.document.candidate_id),
               spreadsheet_text(result.document.filename), "Ranked", f"{result.score:.2f}",
               result.verification, "", dataset]
        for item, weight in zip(criteria, weights):
            evidence = result.evidence[item["id"]]
            row.extend([weight, evidence.status, evidence.source, spreadsheet_text(evidence.excerpt),
                        evidence.basis])
        writer.writerow(row)
    for issue in issues:
        writer.writerow(["", "", spreadsheet_text(issue.filename), issue.status, "", "",
                         spreadsheet_text(issue.reason), dataset] + [""] * len(columns))
    return stream.getvalue().encode("utf-8-sig")
