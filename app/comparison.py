"""Compare rankings scored on the same batch and rubric."""

import csv
import io

from scoring import spreadsheet_text


def compare_rankings(rankings):
    by_method = {
        method: {item.document.candidate_id: (rank, item) for rank, item in enumerate(ranking, 1)}
        for method, ranking in rankings.items()
    }
    primary = "Hybrid" if "Hybrid" in rankings else "AI"
    rows = []
    for item in rankings[primary]:
        candidate = item.document.candidate_id
        row = {"Candidate": candidate}
        row.update({f"{method} rank": entries[candidate][0] for method, entries in by_method.items()})
        row["Moved up"] = row["Rules rank"] - row[f"{primary} rank"]
        row.update({f"{method} coverage": entries[candidate][1].score
                    for method, entries in by_method.items()})
        rows.append(row)
    return rows


def comparison_csv(rows, rankings, criteria):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    columns = [f"{criterion['id']}_{method}_{field}" for criterion in criteria
               for method in (label.lower() for label in rankings)
               for field in ("status", "source", "excerpt", "basis")]
    writer.writerow(list(rows[0]) + columns)
    by_method = [
        {item.document.candidate_id: item for item in ranking} for ranking in rankings.values()
    ]
    for row in rows:
        fields = [spreadsheet_text(value) if isinstance(value, str) else value
                  for value in row.values()]
        for criterion in criteria:
            for results in by_method:
                result = results[row["Candidate"]]
                item = result.evidence[criterion["id"]]
                fields.extend((item.status, item.source, spreadsheet_text(item.excerpt), item.basis))
        writer.writerow(fields)
    return stream.getvalue().encode("utf-8-sig")
