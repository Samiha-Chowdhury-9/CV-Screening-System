"""Streamlit review screen for the Data Analyst CV demo."""

from pathlib import Path, PurePosixPath
from html import escape
from zipfile import BadZipFile, ZipFile

import streamlit as st
import csv
import io
import os
import requests

from comparison import compare_rankings, comparison_csv
from scoring import MAX_FILE_MB, import_cvs, load_rubric, rank_cvs, results_csv, spreadsheet_text
from outlook import Mailbox, ConnectionProblem, begin_login, finish_login, collect


RUBRIC = load_rubric()
CRITERIA = RUBRIC["criteria"]
TEST_CVS = Path(__file__).resolve().parents[1] / "Test CVs"
SAMPLE_ARCHIVE = Path(__file__).with_name("data-analyst-demo-cvs.zip")
if not SAMPLE_ARCHIVE.is_file():
    SAMPLE_ARCHIVE = SAMPLE_ARCHIVE.parent.parent / SAMPLE_ARCHIVE.name


def load_sample_cvs():
    if TEST_CVS.is_dir():
        files = [TEST_CVS / f"R2-{n:03d}.pdf" for n in range(1, 25)]
        return [(file.name, file.read_bytes()) for file in files]
    with ZipFile(SAMPLE_ARCHIVE) as archive:
        return [
            (PurePosixPath(name).name, archive.read(name))
            for name in sorted(archive.namelist())
            if name.startswith("cvs/") and name.endswith(".pdf")
        ]


def clear_results():
    for key in ("shortlist_size", "mail_sources", "batch_label", "dataset", "source_archive"):
        st.session_state.pop(key, None)
    st.session_state.pop("processed", None)
    st.session_state.pop("hybrid_evidence", None)
    st.session_state.pop("candidate", None)
    st.session_state.pop("last_selection", None)


def reset_rubric():
    for criterion in CRITERIA:
        st.session_state[criterion["id"]] = criterion["weight"]
    st.session_state["minimum_years"] = 0


@st.cache_resource
def get_hybrid_model():
    from semantic import SemanticScorer

    return SemanticScorer()


def screen_source():
    local_source = "Personal Outlook via Thunderbird"
    choices = ["Test CVs", "Outlook recruiting folder", "Saved CV attachments"]
    if st.get_option("server.address") in {"127.0.0.1", "localhost", "::1"}:
        choices.insert(1,local_source)
    source_col, size_col = st.columns([2, 1])
    source = source_col.selectbox("Application source", choices)
    count = size_col.radio("Shortlist size", [5, 10], horizontal=True)
    is_mail = source.startswith("Outlook")
    login = st.session_state.get("mail_login")
    saved_files = None
    local_folder, expected = None, None
    if source == local_source:
        from thunderbird import outlook_folders
        folders = outlook_folders()
        if folders:
            local_folder = st.selectbox("Synced mail folder", list(folders), index=None, placeholder="Choose the folder for this vacancy")
            expected = st.number_input("Total messages shown for this folder in Outlook", min_value=1, step=1, value=None,
                                       help="Use the total message count, including read messages. This checks for an incomplete sync.")
        else:
            st.info("No synced Outlook folders found. Follow OUTLOOK-SETUP.md in the kit, then click Refresh folders.")
        if folders and (not local_folder or not expected):
            st.caption("Choose a folder and enter its total email count to enable screening.")
    if source == "Test CVs":
        st.info("24 sample PDFs are included. Screen them together to see the top matches.")
    if source == "Saved CV attachments":
        saved_files = st.file_uploader("Choose the CV attachments saved from your emails",
                                       type=["pdf","txt"], accept_multiple_files=True,
                                       max_upload_size=MAX_FILE_MB, key="attachment_files")
    if is_mail:
        st.caption("Choose a folder for one Data Analyst vacancy. Each application should come directly from the applicant.")
        folder = st.text_input("Folder path as displayed in Outlook", placeholder="Inbox/Data Analyst")
        keep_files = st.checkbox("Include retrieved CVs in a downloadable ZIP")
        if login:
            st.caption("Connected to " + (login["shared"] or "your signed-in mailbox"))
            if st.button("Disconnect Outlook"):
                st.session_state.pop("mail_login", None)
                clear_results()
                st.rerun()
        else:
            personal = st.radio("Mailbox type", ["Work or school", "Personal Outlook.com"], horizontal=True) == "Personal Outlook.com"
            shared = "" if personal else st.text_input("Shared mailbox address (optional)").strip()
            with st.expander("Microsoft app registration", expanded=True):
                tenant = "consumers" if personal else st.text_input("Directory (tenant) ID",value=os.getenv("CV_OUTLOOK_TENANT_ID",""))
                client = st.text_input("Application (client) ID", key="personal_client" if personal else "work_client",
                                       value=os.getenv("CV_OUTLOOK_PERSONAL_CLIENT_ID" if personal else "CV_OUTLOOK_CLIENT_ID",""))
                if personal:
                    st.caption("For this direct connection, use a registration that accepts personal accounts with public client flows and delegated Mail.Read. The laptop kit also supports synced Thunderbird folders.")
                else:
                    st.caption("Use a public-client Entra registration with delegated Mail.Read, or Mail.Read.Shared for a shared mailbox.")
    actions = st.container(horizontal=True, vertical_alignment="center")
    run = actions.button("Connect and screen" if is_mail and not login else "Screen applications", type="primary",
                     disabled=(source == local_source and (not local_folder or not expected)) or
                              (source == "Saved CV attachments" and not saved_files) or
                              (is_mail and (not folder.strip() or (not login and not (tenant.strip() and client.strip())))))
    if source == local_source:
        actions.button("Refresh folders")
    if not run:
        return
    clear_results()
    notice = st.empty()
    archive_data = None
    try:
        if is_mail:
            if not login:
                device = begin_login(tenant, client, shared)
                with notice.container():
                    st.write("Enter this code on the Microsoft sign-in page. Screening starts after sign-in.")
                    st.code(device["user_code"])
                    st.link_button("Open Microsoft sign-in",device["uri"])
                login = {"token":finish_login(device),"shared":shared}
                st.session_state["mail_login"] = login
            notice.info("Reading the selected Outlook folder…")
            mailbox = Mailbox(login["token"], login["shared"])
            def update_count(n):
                if n==1 or n%10==0:
                    notice.info(f"Reading application message {n}…")
            if keep_files:
                archive_data = io.BytesIO()
                with ZipFile(archive_data,"w") as originals:
                    docs, issues, sources = collect(mailbox,folder,update_count,originals)
            else:
                docs, issues, sources = collect(mailbox,folder,update_count)
            batch_label, dataset = folder, "outlook_folder"
        elif source == local_source:
            from thunderbird import collect_folder
            notice.info("Reading the selected Thunderbird folder…")
            docs, issues, sources = collect_folder(folders[local_folder], expected, lambda _: None)
            batch_label, dataset = local_folder, "outlook_thunderbird"
        elif source == "Saved CV attachments":
            docs, issues = import_cvs((file.name, file.getvalue()) for file in saved_files)
            sources, batch_label, dataset = [], "Saved CV attachments", "uploaded_cvs"
        else:
            docs, issues = import_cvs(load_sample_cvs())
            sources, batch_label, dataset = [], "Test CVs", "published_sample_demo"
        from hybrid import assess_hybrid
        evidence = {}
        if docs:
            model = get_hybrid_model()
            for start in range(0,len(docs),24):
                end = min(start+24,len(docs))
                notice.info(f"Screening CVs {start+1}–{end} of {len(docs)}…")
                evidence.update(assess_hybrid(model,docs[start:end],CRITERIA))
    except ConnectionProblem as error:
        st.error(str(error))
        return
    except requests.RequestException:
        st.error("The Microsoft connection was interrupted. Check the connection and retry the folder.")
        return
    except Exception as error:
        st.error(f"Screening did not complete ({type(error).__name__}). You can retry without creating duplicate results.")
        return
    finally:
        notice.empty()
    st.session_state.update(processed=(docs,issues),hybrid_evidence=evidence,shortlist_size=count,
        mail_sources=sources,batch_label=batch_label,dataset=dataset,
        batch_number=st.session_state.get("batch_number",0)+1)
    if archive_data is not None:
        st.session_state["source_archive"] = archive_data.getvalue()
    st.rerun()


def show_shortlist(results, weights):
    selected = results[:st.session_state["shortlist_size"]]
    st.subheader(f"Hybrid shortlist · {len(selected)} selected")
    st.caption(f"{st.session_state['batch_label']} · Top {st.session_state['shortlist_size']} by documented rubric coverage")
    sources = {r["Application"]:r for r in st.session_state["mail_sources"]}
    rows = []
    for i, result in enumerate(selected, 1):
        cid = result.document.candidate_id
        row = {"Rank":i, "Candidate":cid, "Score":result.score}
        if cid in sources:
            row.update(Sender=sources[cid]["Sender"],File=sources[cid]["Original file"])
        rows.append(row)
    if rows:
        st.dataframe(rows, hide_index=True, column_config={
            "Score": st.column_config.ProgressColumn("Rubric coverage", min_value=0, max_value=100, format="%.1f%%")
        })
        data = results_csv(selected,[],CRITERIA,weights,st.session_state["dataset"])
        if sources:
            content = io.StringIO(newline="")
            writer = csv.writer(content)
            reader = csv.reader(io.StringIO(data.decode("utf-8-sig"),newline=""))
            writer.writerow(next(reader)+["sender","original_file","outlook_message"])
            for result, cells in zip(selected, reader):
                src = sources[result.document.candidate_id]
                writer.writerow(cells+[spreadsheet_text(src[key]) for key in ("Sender","Original file","Outlook message")])
            data = content.getvalue().encode("utf-8-sig")
        st.download_button("Download shortlist with evidence",data,"hybrid-shortlist.csv","text/csv",type="primary")
    else:
        st.info("No readable CVs qualified for scoring. Check the source folder and import issues.")
    if sources:
        stream = io.StringIO(newline="")
        fields = list(next(iter(sources.values())))
        writer = csv.writer(stream)
        writer.writerow(fields)
        for source in sources.values():
            writer.writerow([spreadsheet_text(source[k]) for k in fields])
        st.download_button("Download application lookup",stream.getvalue().encode("utf-8-sig"),"applications.csv","text/csv")
    if "source_archive" in st.session_state:
        st.download_button("Download retrieved CVs",st.session_state["source_archive"],"retrieved-cvs.zip","application/zip")


def show_comparison(rankings):
    st.subheader("Ranking comparison")
    rows = compare_rankings(rankings)
    k = min(5, len(rows))
    overlap = sum(row["Rules rank"] <= k for row in rows[:k])
    st.caption(f"Hybrid and rules share {overlap} of the top {k}. Positive movement means a higher hybrid rank.")
    st.dataframe(rows, hide_index=True, height=275, column_config={
        f"{name} coverage": st.column_config.NumberColumn(format="%.1f%%") for name in rankings
    })
    st.download_button("Download comparison CSV", comparison_csv(rows, rankings, CRITERIA),
                       "cv-ranking-comparison.csv", "text/csv")


def show_results(documents, issues, weights, minimum_years):
    rules = rank_cvs(documents, CRITERIA, weights, minimum_years)
    duplicates = sum(issue.status == "Duplicate" for issue in issues)

    stats = st.columns(3)
    for column, label, value in zip(stats, ("CVs ranked", "Duplicates", "For manual review"),
                                     (len(rules), duplicates, len(issues) - duplicates)):
        column.metric(label, value, border=True)
    if rules and "hybrid_evidence" not in st.session_state:
        if st.button("Run hybrid comparison", type="primary"):
            from hybrid import assess_hybrid

            progress = st.progress(0.0, text="Preparing hybrid review…")
            try:
                hybrid = assess_hybrid(
                    get_hybrid_model(), documents, CRITERIA,
                    lambda done, total: progress.progress(
                        done / total, text=f"Checking hybrid evidence · {done:,} / {total:,}"
                    ),
                )
            except Exception as error:
                st.error(f"Hybrid scoring could not run. You can still review the rules ranking. {error}")
            else:
                st.session_state["hybrid_evidence"] = hybrid
            finally:
                progress.empty()
            if "hybrid_evidence" in st.session_state:
                st.rerun()

    rankings = {"Rules": rules}
    if not rules and "shortlist_size" in st.session_state:
        show_shortlist([],weights)
    if rules and "hybrid_evidence" in st.session_state:
        rankings["Hybrid"] = rank_cvs(
            documents, CRITERIA, weights, minimum_years,
            assessed_evidence=st.session_state["hybrid_evidence"],
        )
        if "shortlist_size" in st.session_state:
            show_shortlist(rankings["Hybrid"],weights)
        review, comparison = st.tabs(["Review CVs", "Compare rankings"])
        with comparison:
            show_comparison(rankings)
    else:
        review = st.container()
    with review:
        show_review(rankings, weights, issues)
    if issues:
        with st.expander(f"Import issues ({len(issues)})", expanded=True):
            st.dataframe(
                [{"File": issue.filename, "Status": issue.status, "Reason": issue.reason}
                 for issue in issues],
                hide_index=True,
            )


def show_review(rankings, weights, issues):
    st.subheader("Ranked CVs")
    method = (st.radio("Scoring method", ("Hybrid", "Rules"), horizontal=True,
                       key=f"method_{st.session_state['batch_number']}")
              if "Hybrid" in rankings else "Rules")
    results = rankings[method]
    csv_bytes = results_csv(results, issues, CRITERIA, weights, st.session_state.get("dataset","uploaded_cvs"))
    if not results:
        st.warning("There are no readable CVs in this batch. See import issues below.")
        st.download_button("Download CSV", csv_bytes, "cv-shortlisting-results.csv", "text/csv")
    else:
        toolbar = st.columns([3, 1], vertical_alignment="bottom")
        view = toolbar[0].radio("Ranked list view", ("All CVs", "Top 5", "Top 10"), horizontal=True,
                                label_visibility="collapsed")
        filename = f"cv-shortlisting-{method.lower()}-results.csv"
        toolbar[1].download_button("Download CSV", csv_bytes, filename, "text/csv", width="stretch")
        ranks = list(enumerate(results, 1))
        visible = ranks if view == "All CVs" else ranks[:int(view.split()[1])]
        rows = [
            {
                "Rank": rank,
                "Candidate": result.document.candidate_id,
                "Evidence coverage": result.score,
                "Supported": sum(item.value == 1 for item in result.evidence.values()),
                "Partial": sum(item.value == 0.5 for item in result.evidence.values()),
                "Open criteria": sum(item.value == 0 for item in result.evidence.values()),
            }
            for rank, result in visible
        ]
        selection = st.dataframe(
            rows,
            key=f"ranking_{st.session_state['batch_number']}_{method}_{view}_{tuple(weights)}",
            hide_index=True,
            height=250,
            column_config={
                "Evidence coverage": st.column_config.ProgressColumn(
                    "Evidence coverage", min_value=0, max_value=100, format="%.1f%%"
                ),
            },
            on_select="rerun",
            selection_mode="single-row",
        )
        st.subheader("Candidate evidence")
        options = {result.document.candidate_id: (rank, result) for rank, result in ranks}
        if selection.selection.rows and selection.selection.rows[0] < len(visible):
            index = selection.selection.rows[0]
            selected = visible[index][1].document.candidate_id
            last_selection = (view, index, selected)
            if st.session_state.get("last_selection") != last_selection:
                st.session_state["candidate"] = selected
            st.session_state["last_selection"] = last_selection
        else:
            st.session_state.pop("last_selection", None)

        candidate = st.selectbox("Candidate", options, key="candidate",
                                 format_func=lambda name: f"{options[name][0]}. {name}")
        _, result = options[candidate]
        st.caption(f"{result.document.filename}  ·  {result.score:.1f}% documented evidence coverage")
        if result.verification:
            st.warning(result.verification)
        other = {
            name: next(row for row in ranking if row.document.candidate_id == candidate)
            for name, ranking in rankings.items() if name != method
        }
        total = sum(weights)
        for criterion, weight in zip(CRITERIA, weights):
            evidence = result.evidence[criterion["id"]]
            points = 100 * weight * evidence.value / total
            with st.expander(f"{criterion['label']} · {evidence.status} · {points:g} pts",
                             expanded=evidence.value > 0):
                st.caption(
                    f"{criterion['description']} · Weight {weight} · Max {100 * weight / total:.1f} points"
                )
                methods = [(method, evidence)]
                methods.extend((name, item.evidence[criterion["id"]]) for name, item in other.items())
                columns = st.columns(len(methods))
                for column, (label, entry) in zip(columns, methods):
                    if other:
                        column.markdown(f"**{label} · {entry.status}**")
                    if entry.basis:
                        column.caption(entry.basis)
                    if entry.excerpt:
                        column.caption(f"Source · {entry.source}")
                        column.text(entry.excerpt)
                    else:
                        column.write("No matching evidence found in the extracted text.")

def rubric_settings():
    with st.popover("Rubric settings"):
        st.markdown("**Criterion weights**")
        weights = [
            st.number_input(criterion["label"], min_value=1, max_value=100, step=5,
                            value=criterion["weight"], key=criterion["id"],
                            help=criterion["description"])
            for criterion in CRITERIA
        ]
        minimum_years = st.number_input(
            "Relevant years to verify", min_value=0, max_value=30, value=0, step=1,
            key="minimum_years", help="Set a minimum to show a separate manual verification note."
        )
        st.button("Reset rubric", on_click=reset_rubric)
        with st.expander("How scoring works"):
            st.write("Applied evidence earns full credit. Partial evidence earns half credit. "
                     "A mention, non-use statement, or unresolved criterion earns zero. "
                     "Coverage is the weighted share of available points. Reviewer judgment is required.")
            st.write("Hybrid uses job-specific checks for direct evidence and asks local DeBERTa "
                     "to assess ambiguous passages with a relevant anchor. All methods use the same "
                     "weights and display evidence copied from the CV.")

    return weights, minimum_years


def batch_controls():
    automated, manual = st.tabs(["Automated screening", "Upload CVs"])
    with automated:
        screen_source()
    with manual:
        st.caption("Upload PDF or TXT files to review the rules ranking first.")
        uploads = st.file_uploader(
            "Upload CVs", type=["pdf", "txt"], accept_multiple_files=True,
            max_upload_size=MAX_FILE_MB, label_visibility="collapsed", on_change=clear_results, key="cv_files",
        )
        actions = st.container(horizontal=True)
        use_uploads = actions.button("Rank uploaded CVs", type="primary", disabled=not uploads)
        use_samples = actions.button(
            "Load 24 test CVs" if TEST_CVS.is_dir() else "Load 24 sample CVs",
            disabled=not (TEST_CVS.is_dir() or SAMPLE_ARCHIVE.is_file()),
        )
        if use_uploads or use_samples:
            clear_results()
            try:
                batch = (
                    [(file.name, file.getvalue()) for file in uploads]
                    if use_uploads else load_sample_cvs()
                )
            except (BadZipFile, OSError, RuntimeError):
                st.error("The sample files could not be opened. You can upload the PDFs directly.")
            else:
                with st.spinner("Reading CVs…"):
                    st.session_state["processed"] = import_cvs(batch)
                    st.session_state["dataset"] = "published_sample_demo" if use_samples else "uploaded_cvs"
                    st.session_state["batch_number"] = st.session_state.get("batch_number", 0) + 1
                st.rerun()

def main():
    st.set_page_config(page_title="CV Screening System", layout="wide")
    st.html(Path(__file__).with_name("workspace.css"))
    st.html("""
        <section class="role-banner">
          <div><h1>CV Screening System</h1>
          <p>Rank applications and review the CV passages behind each score.</p></div>
          <div class="paper-art" aria-hidden="true"><i></i><i></i><i><b></b><b></b><b></b><b></b></i></div>
        </section>""")
    loaded = "processed" in st.session_state
    if loaded:
        intake, controls = st.columns([4, 1], vertical_alignment="center")
        with controls:
            weights, minimum_years = rubric_settings()
        with intake.expander("Change CV batch"):
            batch_controls()
        with st.container(border=True, key="results_panel"):
            show_results(*st.session_state["processed"], weights, minimum_years)
    else:
        intake, criteria = st.columns([1.7, 1], gap="medium")
        with intake.container(border=True, key="intake_panel"):
            st.subheader("Screen applications")
            batch_controls()
        with criteria.container(border=True, key="rubric_panel"):
            st.subheader("Scoring rubric")
            st.caption("Share of the total score")
            chart = st.empty()
            weights, _ = rubric_settings()
            total = sum(weights)
            rows = []
            for criterion, weight in zip(CRITERIA, weights):
                share = 100 * weight / total
                label = escape(criterion["label"])
                rows.append(f'<div class="weight-row"><span>{label}</span><strong>{share:.1f}%</strong>'
                            f'<div class="track"><i style="width:{share:.4f}%"></i></div></div>')
            chart.html('<div class="weights">' + ''.join(rows) + '</div>')


if __name__ == "__main__":
    main()
