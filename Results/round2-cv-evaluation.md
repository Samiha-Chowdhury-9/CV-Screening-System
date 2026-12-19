# Revised hybrid on 24 fresh CVs

The revision recovered some evidence on a fresh batch and lowered its average score error from 17.5 to 16.0 points. It also overcredited two more criteria and produced the same top five as the prior hybrid. The original rules had the lowest average score error. The previous AI put all three reference-priority CVs in its top five, despite more criterion errors overall.

## Results

| Metric | Rules | AI | Prior hybrid | Revised hybrid |
| --- | ---: | ---: | ---: | ---: |
| Reference-priority CVs in the top five, out of 3 | 1 | 3 | 2 | 2 |
| Exact credit, out of 120 criterion decisions | 85 | 74 | 84 | 85 |
| Overcredited decisions | 4 | 4 | 4 | 6 |
| Of those, awarded credit where the reference gave zero | 1 | 1 | 1 | 2 |
| Undercredited decisions | 31 | 42 | 32 | 29 |
| Mean absolute score error, out of 100 points | 13.4 | 23.2 | 17.5 | 16.0 |

The reference-priority CVs were R2-001, R2-008 and R2-012. The revised and prior hybrids both ranked R2-001 fourth and R2-008 fifth. The revision ranked R2-012 14th, the prior hybrid 12th, rules seventh and AI fourth.

| Rank | Rules | AI | Prior and revised hybrid |
| ---: | --- | --- | --- |
| 1 | R2-004 | R2-008 | R2-014 |
| 2 | R2-001 | R2-001 | R2-005 |
| 3 | R2-014 | R2-016 | R2-004 |
| 4 | R2-003 | R2-012 | R2-001 |
| 5 | R2-005 | R2-006 | R2-008 |

## What the revision changed

- Dashboard credit now requires a visual-reporting artifact. Data feeds, dashboard latency and downstream reporting mentions alone no longer qualify. Direct evidence wins a tie with an equally scored AI inference.
- SQL recognition includes more query engines and explicit query wording. Validation scripts without reporting or analysis earn partial SQL credit. The quality rules recognize more ways of describing cleansing and checking records.
- Communications checks look for analytical content and an audience. Excel report automation is eligible for partial credit.

On the previous batch, regression checks confirmed that dashboard credit for KPI-report inputs was removed, the missed Snowflake validation evidence was recovered, and both the RSQLite and Presto work received SQL credit. On the new batch the credit changed on six criteria compared with the prior hybrid. Three changes moved toward the reference, two added overcredit, and one added undercredit.

## What each method got wrong

Credits are fractions of the individual criterion’s weight. All quoted snippets are from page 1. The audit CSV has each complete selected excerpt, its source page, and the reference evidence fragment where available.

| Method | CV and criterion | Reference → method | What happened |
| --- | --- | ---: | --- |
| Rules | R2-003, SQL | 0.5 → 1 | “Implemented advanced data modeling techniques with Snowﬂake” shows warehouse work. The review found insufficient detail for full credit for applied SQL reporting. |
| AI | R2-018, communicating findings | 0 → 1 | The excerpt covers scheduling and relaying clinical test results to patients. The reference criterion calls for communicating analysis. Rules gave partial credit for the same excerpt and both hybrids gave zero. |
| Revised hybrid | R2-023, data cleaning and validation | 0 → 1 | “Collected, tracked, and reported standardized performance metrics” describes tracking. The revised rule treated “standardized” as an action and awarded credit for cleaning. The prior hybrid gave zero. |
| Revised hybrid | R2-022, dashboard reporting | 1 → 0 | It missed “Utilized Tableau to create visual reports on record retrieval efficiency.” This customer-service CV documents relevant visual reporting. Rules and AI both gave full credit. |

The revision recovered full credit for R2-006’s QlikView findings about underperforming regions that the marketing team used. It also recovered partial credit for R2-002’s work optimizing a Redshift warehouse. In R2-008, the dashboard quote was present and relevant, but both hybrids classified it as a mention only. Exact text and page checks verify provenance. They leave the relevance of each quote open to review.

## Test protocol

I revised the hybrid using the previous audit, then froze it before finding and reviewing the new PDFs. I verified that the original rules, AI scorer, rubric, model and tokenizer match the previous delivery. The prior hybrid was loaded from the previously delivered ZIP.

The new test included eight BI examples, eight adjacent analyst examples and eight office or customer-service examples. I screened for duplicate files and overlapping text or contact identifiers against both earlier batches and within the new batch. The archive includes the publisher URL and SHA-256 for each file. [BI examples](https://www.beamjobs.com/resumes/business-intelligence-analyst-resume-examples) · [Financial analyst examples](https://www.beamjobs.com/resumes/financial-analyst-resume-examples) · [Office assistant examples](https://www.beamjobs.com/resumes/office-assistant-resume-examples) · [Customer service examples](https://www.beamjobs.com/resumes/customer-service-resume-examples)

I recorded 120 single-reviewer rubric judgments before scoring. The existing weights were 30, 25, 20, 15 and 10. As in the prior evaluation, reference coverage of 70 or more counted as priority. All four methods received the same extracted text, and every exported excerpt was checked against the cited page. The comparison measures agreement with this review on published samples from one publisher.

## Files

- [Fresh PDF pack and source manifest](round2-24-cv-pdfs.zip)
- [Rankings and evidence by CV](round2-cv-ranking-comparison.csv)
- [Criterion decisions and reference evidence](round2-cv-evidence-audit.csv)

In the Streamlit demo, upload the PDFs from the archive’s cvs folder, click **Rank uploaded CVs**, then click **Run hybrid comparison**. The app compares rules, AI and the revised hybrid. The CSV in this evaluation includes the prior hybrid as well.
