"""Combine criterion-specific evidence checks with local passage inference."""

import re

from scoring import CONFLICT, CONTRADICTED, Evidence, MENTION, PARTIAL, SUPPORTED, UNKNOWN
from scoring import PASSIVE_MENTION, TEAM_ONLY, matchers, normalize
from semantic import BATCH_SIZE, CLAIMS, TECHNOLOGY, semantic_passages


def words(pattern):
    return re.compile(rf"\b(?:{pattern})\b")


DATA = r"data(?:sets?)?|records?|entries|totals?|extracts?|figures|transactions?|metrics?|inputs?|feeds?"
ANALYSIS = r"analys[ei]s|analy[sz](?:e|ed|ing)|trends?|metrics?|insights|findings|variances?|anomal(?:y|ies)"
CHART = r"dashboards?|scorecards?|visual reports?|visuali[sz]ations?|charts?|plots?|performance views"
BI_TOOL = r"power bi|tableau|looker(?: studio)?|qlik(?:view)?|plotly|metabase|sisense|cognos|domo|microstrategy|quicksight|businessobjects"
QUALITY = r"data (?:quality|cleaning|validation)|(?:duplicate|incorrect|outdated|missing|invalid) (?:data|records|entries)|discrepancies|inconsistencies|accuracy|errors?|tie-outs?"
AUDIENCE = r"stakeholders?|leaders?|leadership|managers?|management|executives?|teams?|clients?|partners?|board|class|audience"
TRAINING_ONLY = words(r"(?:completed|attended|took|enrolled in) (?:a |an )?(?:\w+ ){0,4}(?:course|workshop|training|bootcamp|tutorial)")
NO_ACTION = words(r"(?:without|never|did not) (?:using|writing|building|analyzing|querying|creating)")
ACTIVITY = words(
    r"built|wrote|led|ran|recast|rewrote|\w{3,}ed|made|used"
)
INTRO = words(r"equipped to|seeking to|looking to|eager to|objective|interested in|aspiring")
INLINE_SECTION = re.compile(r"\s+(?=(?:Technical Skills|Skills|Education|Certifications?)\s+[A-Z])")
DELIVERY = words(r"present(?:ed|ing|ation)|explain(?:ed|ing)|brief(?:ed|ing)|shared|communicat(?:ed|ing)|summari[sz]ed|translated|deliver(?:ed|ing)|report(?:ed|ing)|framed|distilled|consolidated|escalat(?:ed|ing)")
QUALITY_TERMS = words(QUALITY)
AUDIENCE_CONTEXT = words(rf"{AUDIENCE}|executive-ready|sponsor-facing|leadership-ready|client-facing")

# Each entry describes the evidence needed to consider a passage and a narrower
# action pattern that can establish direct credit even when the model abstains.
CONTEXT = {
    "sql_reporting": (
        words(rf"{DATA}|quer(?:y|ies|ied|ying)|reports?|reporting|joins?|ctes?"),
        words(r"quer(?:y|ies|ied|ying)|wrote|joined|extract(?:ed|ing)|pulled|aggregated|analy[sz]ed|analy[sz]ing|conducted (?:\w+ ){0,2}analysis"),
    ),
    "excel_analysis": (
        words(rf"{DATA}|{ANALYSIS}|reconcil\w*|pivot tables?|vlookup|xlookup|forecasts?|workbooks?|report(?:s|ing)?|inventory"),
        words(rf"{ANALYSIS}|reconcil\w*|forecast\w*|pivot tables?|vlookup|xlookup"),
    ),
    "dashboard_reporting": (
        words(rf"{CHART}|(?:{BI_TOOL})(?:\W+\w+){{0,9}}\W+(?:reports?|reporting|views?)|(?:reports?|reporting|views?)(?:\W+\w+){{0,9}}\W+(?:{BI_TOOL})"),
        words(r"built|creat(?:ed|ing)|develop(?:ed|ing)|deploy(?:ed|ing)|design(?:ed|ing)|maintain(?:ed|ing)|publish(?:ed|ing)|engineered|established|launched|consolidated|distilled|produced|automated"),
    ),
    "data_validation": (
        words(rf"{DATA}|{QUALITY}|duplicates?|validation gates?|qa checks?|redundancies|purchase orders?"),
        words(r"clean(?:ed|ing|s)|cleans(?:e|ed|ing)|validat(?:e|ed|ing)|reconcil(?:e|ed|ing)|correct(?:ed|ing)|deduplicat(?:ed|ing)|audited|verif(?:ied|ying)|check(?:ed|ing)|resolved|standardi[sz]ed|fortified|cross-verified"),
    ),
    "communicating_findings": (
        words(rf"{ANALYSIS}|recommendations?|performance (?:reports?|summaries)|results|readouts?|scenarios|mismatches"),
        DELIVERY,
    ),
}
SQL_OPERATIONS_ONLY = words(r"migrat\w*|index\w*|backup\w*|restor\w*")
SQL_QUERY = words(r"quer(?:y|ies|ied|ying)|joined|ctes?|select statements?")
SQL_EXTRA_TECH = words(r"presto|trino|rsqlite|redshift|tsql")
SQL_ANALYSIS = words(rf"{ANALYSIS}|report(?:s|ing)?|extract(?:ed|s|ing)?|cohorts?|segmentation")
VALIDATION = words(r"validat\w*|cleans\w*|data quality|qa checks?|control totals")
EXCEL_RECORD_WORK = words(r"enter(?:ed|ing)|updat(?:ed|ing)|organiz(?:ed|ing)|maintain(?:ed|ing)")
EXCEL_REPORTING = words(r"(?:streamlin(?:ed|ing)|automat(?:ed|ing)|compil(?:ed|ing)|computeri[sz]ed) .{0,55}\breport(?:s|ing)?")
VISUAL_WORK = words(rf"{CHART}|{BI_TOOL}")
DOWNSTREAM_VISUAL = words(r"dashboard lag|dashboard load time|dashboard acceptance|downstream dashboards?")
VISUAL_BENEFIT = words(r"for (?:a |the |weekly |existing |downstream )?dashboards?|power(?:ed|ing) (?:the |downstream )?dashboards?")
DASHBOARD_INPUT = words(r"quer(?:y|ies|ied|ying)|pipelines?|data models?|data sources?|datasets?|data infrastructure")
DASHBOARD_TEST = words(r"validat\w*|tested|qa")
ANALYTIC_COMMUNICATION = words(r"analysis|analy[sz]\w*|findings|insights|trends?|readouts?|scenarios|discrepancies|mismatches|recommendations?|performance reports?")
EXPERIMENT_SETUP = words(r"(?:test|testing|experiment\w*) (?:\w+ ){0,3}(?:recommendations?|recommendation (?:and |or )?personalization|ideas)")
BOUNDARY = re.compile(r"\n(?=\s*(?:[•●▪◦·]\s*|(?:[A-Z][\w]+(?:ed|ﬁed)|Built|Wrote|Led|Ran|Oversaw|Made|Set up)\b))")
WRAPPED_LINE = re.compile(r"(?<=[A-Za-z])-\s*\n\s*(?=[a-z])")


def evaluate_context(text, criterion):
    cid = criterion["id"]
    anchor, direct = CONTEXT[cid]
    technology = TECHNOLOGY.get(cid)
    if technology and not technology.search(text) and not (
        cid == "sql_reporting" and SQL_EXTRA_TECH.search(text)
    ):
        return None
    if not anchor.search(text):
        return None
    alias, _, _, negative = matchers(tuple(criterion["aliases"]), criterion["action"], criterion["task"])
    if negative.search(text) or (NO_ACTION.search(text) and alias.search(text)):
        return CONTRADICTED
    if PASSIVE_MENTION.search(text) or INTRO.search(text) or TRAINING_ONLY.search(text) or not ACTIVITY.search(text):
        return MENTION if alias.search(text) else None
    if cid == "sql_reporting":
        query = SQL_QUERY.search(text)
        if SQL_OPERATIONS_ONLY.search(text) and not query:
            return MENTION
        if VALIDATION.search(text) and not SQL_ANALYSIS.search(text):
            return PARTIAL
    if cid == "data_validation" and not (QUALITY_TERMS.search(text) or direct.search(text)):
        return None
    if cid == "communicating_findings" and (
        not (DELIVERY.search(text) and AUDIENCE_CONTEXT.search(text) and ANALYTIC_COMMUNICATION.search(text))
        or EXPERIMENT_SETUP.search(text)
    ):
        return None
    if cid == "dashboard_reporting":
        if not VISUAL_WORK.search(text) or DOWNSTREAM_VISUAL.search(text):
            return None
        if VISUAL_BENEFIT.search(text) and DASHBOARD_INPUT.search(text):
            return None
        if DASHBOARD_TEST.search(text) and not direct.search(text):
            return PARTIAL

    assisted = TEAM_ONLY.match(text.lstrip("•●▪◦·-– "))
    if direct.search(text) and not assisted:
        return SUPPORTED
    if (cid == "excel_analysis" and (EXCEL_RECORD_WORK.search(text) or EXCEL_REPORTING.search(text))) or assisted:
        return PARTIAL
    return UNKNOWN


def assess_hybrid(scorer, documents, criteria, progress=None):
    by_candidate = {document.candidate_id: {item["id"]: Evidence(UNKNOWN) for item in criteria}
                    for document in documents}
    choices = {}
    negatives = {}
    tasks = []
    priority = {UNKNOWN: 0, MENTION: 1, PARTIAL: 2, SUPPORTED: 3}

    def keep(key, status, excerpt, source, confidence=0):
        quality = (priority[status], confidence == 0, confidence, -len(excerpt))
        if quality > choices.get(key, (0, False, 0, 0)):
            choices[key] = quality
            candidate, cid = key
            points = {SUPPORTED: 1, PARTIAL: 0.5}.get(status, 0)
            basis = "AI assessed an anchored passage" if confidence else "Criterion-specific rule"
            by_candidate[candidate][cid] = Evidence(status, points, excerpt, source, basis)

    for document in documents:
        passages = (
            (part.strip(), source)
            for excerpt, source in semantic_passages(document)
            for part in BOUNDARY.split(INLINE_SECTION.split(excerpt, maxsplit=1)[0])
            if part.strip()
        )
        for excerpt, source in passages:
            text = normalize(WRAPPED_LINE.sub("", excerpt))
            for criterion in criteria:
                cid = criterion["id"]
                key = document.candidate_id, cid
                status = evaluate_context(text, criterion)
                if status == CONTRADICTED:
                    negatives.setdefault(key, Evidence(CONTRADICTED, 0, excerpt, source))
                elif status in (MENTION, PARTIAL, SUPPORTED):
                    # Supporting-role evidence stays partial even if the model scores it highly.
                    keep(key, status, excerpt, source)
                elif status == UNKNOWN:
                    tasks.append((key, excerpt, source, text))

    for start in range(0, len(tasks), BATCH_SIZE):
        batch = tasks[start:start + BATCH_SIZE]
        pairs = [(text, claim) for (_, cid), _, _, text in batch for claim in CLAIMS[cid]]
        probabilities = scorer.probabilities(pairs)
        for (key, excerpt, source, _), (full, partial) in zip(batch, probabilities.reshape(-1, 2)):
            if full >= 0.85:
                keep(key, SUPPORTED, excerpt, source, float(full))
            elif partial >= 0.80:
                keep(key, PARTIAL, excerpt, source, float(partial))
        if progress:
            progress(start + len(batch), len(tasks))

    for (candidate, cid), negative in negatives.items():
        evidence = by_candidate[candidate][cid]
        if evidence.value:
            by_candidate[candidate][cid] = Evidence(CONFLICT, 0, negative.excerpt, negative.source)
        else:
            by_candidate[candidate][cid] = negative
    return by_candidate
