"""Local natural language inference over the original extracted CV passages."""

import json
import os
import re
from pathlib import Path
from unicodedata import normalize

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from scoring import Evidence, PARTIAL, SUPPORTED, UNKNOWN, passages

MODEL_DIR = Path(__file__).with_name("model")
MODEL_FILE = "model_quint8_avx2.onnx"
MODEL_NAME = "DeBERTa v3 xsmall NLI"
FULL_THRESHOLD = 0.80
PARTIAL_THRESHOLD = 0.80
BATCH_SIZE = 24

# Specific claims separate applied work from a tool mention or related activity.
CLAIMS = {
    "sql_reporting": (
        "The candidate queried data from a relational database.",
        "The candidate used a relational database in a work task or project.",
    ),
    "excel_analysis": (
        "The candidate analyzed data in Excel.",
        "The candidate used Excel to work with data.",
    ),
    "dashboard_reporting": (
        "The candidate built or maintained a dashboard.",
        "The candidate contributed to a dashboard or visual report.",
    ),
    "data_validation": (
        "The candidate cleaned data or checked data for errors.",
        "The candidate helped with data quality checks.",
    ),
    "communicating_findings": (
        "The candidate explained findings to other people.",
        "The candidate prepared a summary of findings for other people.",
    ),
}
# Keep technology-specific claims grounded in the CV. The model judges the activity.
TECHNOLOGY = {
    "sql_reporting": re.compile(r"\b(?:sql|t-sql|mysql|postgres(?:ql)?|bigquery|snowflake|"
                                r"sqlite|ssms|relational database|oracle database)\b", re.I),
    "excel_analysis": re.compile(r"\b(?:excel|power query|vlookup|xlookup|pivot tables?)\b", re.I),
}
METADATA_SECTION = ("skills", "technical skills", "core skills", "tools", "education",
                    "certification", "training", "contact", "hobbies", "interests")
CLAUSE_START = re.compile(
    r"\n(?=\s*(?:[•●▪◦·]\s*|[A-Z][\w]+(?:ed|ﬁed)\b|Built\b|Wrote\b|Led\b|Ran\b|Oversaw\b))"
)


def semantic_passages(document):
    for excerpt, _, source, section in passages(document):
        if section.startswith(METADATA_SECTION):
            continue
        # NFKC is for the tokenizer only. Preserve the original PDF substring for display.
        for part in CLAUSE_START.split(excerpt):
            part = part.strip()
            if len(part.split()) >= 5:
                yield part, source


class SemanticScorer:
    def __init__(self, model_dir=MODEL_DIR):
        config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        self.entailment = next(int(i) for i, value in config["id2label"].items()
                               if value.casefold() == "entailment")
        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256, strategy="only_first")
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("[PAD]"))
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(model_dir / MODEL_FILE), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.input_names = {item.name for item in self.session.get_inputs()}

    def probabilities(self, pairs):
        encoded = self.tokenizer.encode_batch(pairs)
        inputs = {
            "input_ids": np.asarray([item.ids for item in encoded], dtype=np.int64),
            "attention_mask": np.asarray([item.attention_mask for item in encoded], dtype=np.int64),
            "token_type_ids": np.asarray([item.type_ids for item in encoded], dtype=np.int64),
        }
        logits = self.session.run(None, {name: inputs[name] for name in self.input_names})[0]
        probabilities = np.exp(logits - logits.max(axis=1, keepdims=True))
        return probabilities[:, self.entailment] / probabilities.sum(axis=1)

    def assess(self, documents, criteria, progress=None):
        passages_by_doc = {doc.candidate_id: list(semantic_passages(doc)) for doc in documents}
        tasks = [
            (candidate, criterion["id"], level, excerpt, source, claim)
            for candidate, items in passages_by_doc.items()
            for excerpt, source in items
            for criterion in criteria
            if criterion["id"] not in TECHNOLOGY
            or TECHNOLOGY[criterion["id"]].search(normalize("NFKC", excerpt))
            for level, claim in enumerate(CLAIMS[criterion["id"]])
        ]
        best = {}
        for start in range(0, len(tasks), BATCH_SIZE):
            batch = tasks[start:start + BATCH_SIZE]
            pairs = [(" ".join(normalize("NFKC", task[3]).split()), task[5]) for task in batch]
            for task, probability in zip(batch, self.probabilities(pairs)):
                candidate, criterion, level, excerpt, source, _ = task
                key = candidate, criterion, level
                if key not in best or probability > best[key][0]:
                    best[key] = float(probability), excerpt, source
            if progress:
                progress(min(start + len(batch), len(tasks)), len(tasks))

        evidence = {}
        for candidate in passages_by_doc:
            candidate_evidence = {}
            for criterion in criteria:
                cid = criterion["id"]
                full = best.get((candidate, cid, 0), (0, "", ""))
                partial = best.get((candidate, cid, 1), (0, "", ""))
                if full[0] >= FULL_THRESHOLD:
                    candidate_evidence[cid] = Evidence(SUPPORTED, 1, full[1], full[2])
                elif partial[0] >= PARTIAL_THRESHOLD:
                    candidate_evidence[cid] = Evidence(PARTIAL, 0.5, partial[1], partial[2])
                else:
                    candidate_evidence[cid] = Evidence(UNKNOWN)
            evidence[candidate] = candidate_evidence
        return evidence
