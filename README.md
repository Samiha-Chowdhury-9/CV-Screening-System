# How the CV screening system works

The system reads each CV, looks for proof of five job skills, scores each skill, and ranks the candidates. It does this in five steps.

## 1. Get the CVs in

You start it with `Start Demo.cmd`. That runs the bundled Python, which opens a Streamlit web page on your own computer. CVs can come from four places:

- **Test CVs:** the 24 sample PDFs in the folder.
- **Upload:** you choose PDF or TXT files yourself.
- **Outlook:** you sign in to Microsoft and pick a mail folder. The app downloads the CV attached to each email.
- **Thunderbird:** the app reads an Outlook folder that Thunderbird has already synced to your computer.

## 2. Turn each CV into text (`scoring.py`)

- `pypdf` pulls the text out of each PDF, page by page, so the app always knows which page a passage came from.
- Files are set aside for manual review if they're too big, password-protected, scanned images with no selectable text, or have a page with too little readable text.
- Exact duplicate files are detected, and so are files with the same name.

## 3. Split the text into passages

The text is cut into short pieces, roughly one bullet point or sentence each. Each piece is tagged with the CV section it sits under, such as Experience, Skills or Education, because the section affects how much it counts.

## 4. Score each passage against five criteria (`rubric.json`)

| Criterion | Weight |
|---|---|
| SQL for reporting | 30 |
| Excel analysis | 25 |
| Dashboard reporting | 20 |
| Data cleaning and validation | 15 |
| Communicating findings | 10 |

Each criterion gets one of these results:

- **Supported:** full points. The CV shows the candidate actually did the work, e.g. "Wrote SQL queries to build weekly sales reports."
- **Partial:** half points. The evidence is weaker, e.g. "Assisted with…" or a claim made only in the summary.
- **Mention only, unresolved, or contradicted:** 0 points. Contradicted means the CV says the opposite, e.g. "no experience with SQL." Listing "SQL" in a Skills section counts as a mention only.

There are two ways to decide that result.

**Rules method (`scoring.py`).** The app searches each passage for three things:

1. The tool's name, e.g. *SQL* or *Excel*.
2. An action word, e.g. *wrote*, *built* or *analyzed*.
3. A task word, e.g. *report*, *data* or *dashboard*.

Tool + action + task in the work-experience part of the CV earns full credit. Fewer signals earn partial credit or none. Words like "familiar with" or "learning", or a negation like "never used", lower or cancel the credit.

**Hybrid method (`hybrid.py` + `semantic.py`).** This uses stricter rules for each criterion first:

- When the rules can clearly decide, they decide.
- When a passage mentions the right tool but the wording is unclear, the app asks a small AI model running on your computer (DeBERTa). The model checks whether the passage supports a statement such as *"The candidate analyzed data in Excel."*
  - If it is at least 85% confident, the criterion gets full credit.
  - If it is at least 80% confident in a weaker version of the statement, it gets partial credit.

For each criterion, the strongest passage in the CV is kept as the evidence.

## 5. Calculate the score and rank

The score is the share of the 100 available points the CV earned:

> score = sum of (weight × credit) ÷ total weight × 100

where credit is 1 (supported), 0.5 (partial) or 0.

For example, R2-014 earned full credit for Excel, dashboards and cleaning: 25 + 20 + 15 = **60%**.

CVs are sorted by score. Equal scores are ordered by candidate ID. The top 5 or 10 form the shortlist.

## What you see in the app

- **Shortlist:** the top candidates with their scores, downloadable as a CSV.
- **Candidate evidence:** for each criterion, the status, the points, and the exact quoted passage with its page number.
- **Compare rankings:** where Rules and Hybrid disagree.
- **Rubric settings:** change the weights and the ranking updates immediately.

The system doesn't decide who is a good candidate. It finds sentences that prove each skill, counts points, and shows its evidence so a person can check it.
