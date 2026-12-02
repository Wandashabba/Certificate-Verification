"""XA Gig & Learner Tracker web app. Start it with `certver app`."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from certver.app import access, data, theme, upload
from certver.app import components as ui
from certver.settings import Settings
from certver.store import OUTCOME_KINDS, Store, open_store


def _secrets_to_env() -> None:
    """On Streamlit Community Cloud settings come as secrets, not a .env file. Top-level
    text values become environment variables (read by Settings), and the Google token
    (GOOGLE_TOKEN_JSON) is written to a private temp file, since the Google library reads a
    file."""
    try:
        values = {k: v for k, v in st.secrets.items() if isinstance(v, str)}
    except Exception:  # no secrets at all
        values = {}
    for key, value in values.items():
        if key != "GOOGLE_TOKEN_JSON":
            os.environ.setdefault(key, value)
    token = values.get("GOOGLE_TOKEN_JSON") or os.environ.get("GOOGLE_TOKEN_JSON")
    if token and not os.environ.get("GOOGLE_TOKEN_FILE"):
        folder = Path(tempfile.mkdtemp(prefix="certver-"))
        path = folder / "token.json"
        path.write_text(token, encoding="utf-8")
        path.chmod(0o600)
        os.environ["GOOGLE_TOKEN_FILE"] = str(path)


_secrets_to_env()

st.set_page_config(page_title="XA Tracker · Umuzi", page_icon=str(theme.MARK_DARK), layout="wide")
st.html(theme.CSS)
st.html(theme.SMOOTH_SCROLL, unsafe_allow_javascript=True)
st.logo(str(theme.MARK_DARK), size="large")

PCT = st.column_config.NumberColumn(format="percent")
BAR = st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)


# ---------------------------------------------------------------- shared state
@st.cache_resource
def settings() -> Settings:
    return Settings()


@st.cache_resource
def store() -> Store:
    return open_store(settings(), sheets_svc() if settings().app_store == "sheet" else None)


@st.cache_resource
def sheets_svc():
    from certver.workspace import auth, sheets

    return sheets.service(auth.load_credentials(settings()))


@st.cache_data(ttl=600, show_spinner="Reading the tracker…")
def load() -> data.Tracker:
    return data.load(sheets_svc(), settings().cohort_spreadsheet_id)


@st.cache_data(ttl=300, show_spinner=False)
def sheet_access() -> dict:
    """Who may use the app, from the hidden App · Access tab of the tracker sheet."""
    from certver.sheet.schema import a1
    from certver.workspace import sheets

    try:
        rows = sheets.read_values(
            sheets_svc(), settings().cohort_spreadsheet_id, a1(access.ACCESS_TAB, "A1:C500")
        )
    except Exception:  # tab missing or sheet unreadable: fall back to the other lists
        return {}
    return access.rules_from_rows(rows)


def sign_in_configured() -> bool:
    try:
        return "auth" in st.secrets
    except Exception:  # no secrets file: running on this computer
        return False


def runs_locally() -> bool:
    """Only this computer has the .env file (it is git-ignored), so a hosted copy never
    falls back to the no-sign-in coordinator mode."""
    return Path(".env").exists()


def current_user() -> access.User:
    if not sign_in_configured():
        if runs_locally():
            return access.local_user(settings().app_local_user)
        html(theme.header("XA Tracker", "Sign-in is not set up, so the app stays closed."))
        st.stop()
    if not st.user.is_logged_in:
        html(theme.header("XA Tracker", "Sign in with your Umuzi Google account."))
        if st.button("Sign in with Google"):
            st.login()
        st.stop()
    try:
        from_secrets = dict(st.secrets.get("access") or {})
    except Exception:
        from_secrets = {}
    rules = access.merge(from_secrets, access.read_access(), sheet_access())
    user = access.resolve(
        st.user.get("email", ""),
        st.user.get("name", ""),
        rules,
        settings().google_workspace_domain,
    )
    if user is None:
        html(theme.header("No access", "Ask the XA coordinator to add your account."))
        if st.button("Sign out"):
            st.logout()
        st.stop()
    return user


def tracker() -> data.Tracker:
    try:
        return data.only_cohorts(load(), USER.cohorts)
    except Exception as exc:  # shown to the user rather than a stack trace
        st.error(f"Could not read the tracker: {exc}")
        st.stop()


def html(body: str) -> None:
    st.markdown(body, unsafe_allow_html=True)


def page_top(url_path: str, title: str, sub: str = "") -> None:
    html(theme.active_nav(url_path) + theme.mobile_nav(url_path) + theme.header(title, sub))


def week_ago() -> dict[str, dict]:
    """Learner snapshot from about 7 days ago (the closest earlier day we have)."""
    days = [d for d in store().days() if d <= (date.today() - timedelta(days=7)).isoformat()]
    return store().learners_on(days[-1]) if days else {}


def refresh_button() -> None:
    if not USER.can_edit:
        return
    if st.button("Refresh from Classroom", help="Takes about a minute."):
        with st.spinner("Refreshing from Classroom…"):
            run = subprocess.run(
                [sys.executable, "-c", "from certver.cli import app; app()", "cohorts"],
                capture_output=True,
                text=True,
            )
        load.clear()
        if run.returncode:
            st.error("The refresh failed: " + (run.stderr or run.stdout)[-800:])
        else:
            st.rerun()


def chart(c: alt.Chart) -> alt.Chart:
    return (
        c.configure(font="Poppins", background="transparent")
        .configure_view(stroke=None)
        .configure_axis(labelColor=theme.SOFT_INK, titleColor=theme.MUTED, gridColor=theme.LINE)
    )


@st.dialog("Log a follow-up")
def log_dialog(key: str, name: str) -> None:
    st.markdown(f"**{name}**")
    with st.form("outcome", border=False):
        kind = st.segmented_control("What happened", OUTCOME_KINDS, default="Called")
        note = st.text_area("Note", placeholder="What was said or agreed")
        nxt = st.text_input("Next step", placeholder="Optional")
        if st.form_submit_button("Save"):
            store().add_outcome(key, USER.label, kind or "Other", note, nxt)
            st.rerun()


def download(label: str, frame: pd.DataFrame, name: str) -> None:
    st.download_button(
        label,
        frame.to_csv(index=False),
        name,
        on_click=lambda: store().log(USER.label, "export", name),
    )


# ---------------------------------------------------------------- Overview
def overview() -> None:
    t = tracker()
    page_top("", "XA Tracker", t.updated)
    k = t.kpis
    before = week_ago()
    change = ""
    if before:
        was = sum(
            1
            for r in before.values()
            if r["status"] == "Active"
            and r["risk"] == "At risk"
            and (USER.cohorts is None or r["cohort"] in USER.cohorts)
        )
        diff = int(k.get("At risk", 0) or 0) - was
        change = f"{diff:+d} since last week · " if diff else "Same as last week · "
    html(
        ui.bento(
            ui.tile(
                "Active learners",
                k.get("Active learners", ""),
                f"{t.active['Cohort'].nunique()} cohorts · {k.get('Gigs', '')} work items",
                "dark",
                2,
                ui.link("learners"),
            ),
            ui.tile(
                "At risk",
                k.get("At risk", ""),
                f"{change}<u>See who →</u>",
                "accent",
                href=ui.link("follow-ups"),
            ),
            ui.tile("Completion", k.get("Completion", ""), "Of due work", href=ui.link("cohorts")),
            ui.tile("Missing", k.get("Missing", ""), "Past due", href=ui.link("cohorts")),
            ui.tile("Late", k.get("Late", ""), "Turned in after due date"),
            ui.tile(
                "Watch",
                str((t.active["At-Risk Status"] == "Watch").sum()),
                "Learners",
                href=ui.link("follow-ups", risk="Watch"),
            ),
            ui.tile(
                "Left",
                str(t.learners["Status"].str.startswith("Left").sum()),
                "Learners",
            ),
        )
    )
    st.write("")
    left, right = st.columns(2, gap="medium")
    with left:
        items = []
        active = t.active.groupby("Cohort").size()
        for name, b in t.blocks.groupby("Cohort", sort=True):
            due, done = int(b["Due"].sum()), int(b["Turned In"].sum())
            latest = ui.short_block(b.sort_values("Block").iloc[-1]["Block"])
            items.append(
                (
                    name,
                    name.replace("XA ", ""),
                    done / due if due else None,
                    f"{latest} · {int(active.get(name, 0))} active",
                    f"{done:,} of {due:,} due pieces of work turned in".replace(",", " "),
                )
            )
        html(
            '<div class="uz-card uz-reveal"><div class="lab">Completion by cohort</div>'
            f"{ui.rings(items)}{ui.legend()}</div>"
        )
    with right:
        rows = [(r["Cohort"], ui.pct(r["Retention %"])) for _, r in t.retention.iterrows()]
        html(
            '<div class="uz-card marked uz-reveal"><div class="lab">Retention</div>'
            f"{ui.list_rows(rows)}</div>"
        )

    st.markdown("### Trend")
    hist = pd.DataFrame(store().cohort_history())
    if USER.cohorts is not None and not hist.empty:
        hist = hist[hist["cohort"].isin(USER.cohorts)]
    if hist.empty or hist["day"].nunique() < 2:
        html(
            '<p class="m">Each refresh saves the day\'s numbers. The trend shows here once there '
            "are two days.</p>"
        )
    else:
        hist["day"] = pd.to_datetime(hist["day"])
        line = (
            alt.Chart(hist)
            .mark_line(point=True, strokeWidth=2.5)
            .encode(
                x=alt.X("day:T", title=None),
                y=alt.Y("completion:Q", title="Completion", axis=alt.Axis(format="%")),
                color=alt.Color("cohort:N", title=None, legend=alt.Legend(orient="top")),
                tooltip=["cohort", "day:T", alt.Tooltip("completion:Q", format=".0%")],
            )
            .properties(height=260)
        )
        st.altair_chart(chart(line), use_container_width=True)
    refresh_button()
    html(ui.closing_band("Experience Lab", "XA Tracker · Umuzi"))


# ---------------------------------------------------------------- Follow-ups
def follow_ups() -> None:
    t = tracker()
    page_top("follow-ups", "Follow-ups", "Active learners at risk or on watch, most missing first.")
    q = st.query_params
    c1, c2, c3 = st.columns([2, 2, 1], vertical_alignment="bottom")
    options = ["At risk", "Watch", "Both"]
    level = c1.segmented_control(
        "Show",
        options,
        default=q.get("risk") if q.get("risk") in options else "At risk",
        label_visibility="collapsed",
    )
    cohorts = ["All cohorts", *sorted(t.active["Cohort"].unique())]
    cohort = c2.selectbox(
        "Cohort",
        cohorts,
        index=cohorts.index(q["cohort"]) if q.get("cohort") in cohorts else 0,
        label_visibility="collapsed",
    )
    outcomes = store().latest_outcomes()
    only_new = st.toggle("Only learners with no follow-up logged")
    levels = ["At risk", "Watch"] if level in (None, "Both") else [level]
    df = t.active[t.active["At-Risk Status"].isin(levels)]
    if cohort != "All cohorts":
        df = df[df["Cohort"] == cohort]
    if only_new:
        df = df[~df["Learner Key"].isin(outcomes)]
    df = df.sort_values(["Missing", "Completion %"], ascending=[False, True])
    with c3:
        download(
            "Download CSV",
            df[
                [
                    "Learner",
                    "Cohort",
                    "Current Block",
                    "At-Risk Status",
                    "Missing",
                    "Completion %",
                    "Last Turned In",
                    "Notes",
                ]
            ],
            "follow-ups.csv",
        )
    html(
        f'<p class="m">{len(df)} learners · {sum(k in outcomes for k in df["Learner Key"])} '
        "with a follow-up logged</p>"
    )
    if df.empty:
        html('<p class="m">Nobody here.</p>')
        return
    rows = list(df.iterrows())
    for start in range(0, len(rows), 3):
        cols = st.columns(3, gap="small")
        for col, (_, r) in zip(cols, rows[start : start + 3], strict=False):
            with col:
                html(ui.person_card(r, outcomes.get(r["Learner Key"])))
                if st.button(
                    "Log follow-up", key=f"log-{r['Learner Key']}", use_container_width=True
                ):
                    log_dialog(r["Learner Key"], r["Learner"])


# ---------------------------------------------------------------- Learners
def learner() -> None:
    t = tracker()
    gone = len(t.learners) - len(t.active)
    page_top("learners", "Learners", f"{len(t.active)} active, {gone} left or merged.")
    keys = sorted(t.learners["Learner Key"])
    wanted = st.query_params.get("key")
    key = st.selectbox(
        "Learner",
        keys,
        index=keys.index(wanted) if wanted in keys else None,
        placeholder="Search by name",
        label_visibility="collapsed",
    )
    if not key:
        return
    if st.query_params.get("key") != key:
        st.query_params["key"] = key
    if st.session_state.get("viewed") != key:
        store().log(USER.label, "viewed learner", key)
        st.session_state["viewed"] = key
    row = t.learners[t.learners["Learner Key"] == key].iloc[0]
    work = t.participants[t.participants["Learner Key"] == key]
    st.write("")
    html(ui.why(data.why(row, work)))
    left, right = st.columns([1, 2], gap="medium")
    with left:
        html(ui.profile(row))
        st.markdown("### Follow-ups")
        html(f'<div class="uz-card">{ui.outcomes_list(store().outcomes(key))}</div>')
        if st.button("Log follow-up", key="log-profile", use_container_width=True):
            log_dialog(key, row["Learner"])
        hist = pd.DataFrame(store().learner_history(key))
        if len(hist) >= 2:
            st.markdown("### Trend")
            hist["day"] = pd.to_datetime(hist["day"])
            spark = (
                alt.Chart(hist)
                .mark_area(line={"color": theme.INK}, color=theme.PAGE)
                .encode(
                    x=alt.X("day:T", title=None),
                    y=alt.Y("completion:Q", title=None, axis=alt.Axis(format="%")),
                )
                .properties(height=140)
            )
            st.altair_chart(chart(spark), use_container_width=True)
    with right:
        html(ui.timeline(work))
        extra = store().approved_rows_for(key)
        if extra:
            st.markdown("### From approved uploads")
            html(
                ui.note(
                    "Typed up outside Classroom and approved by a coordinator. Not in the "
                    "numbers above."
                )
            )
            st.dataframe(
                pd.DataFrame(
                    [
                        {**r["data"], "File": r["name"], "Approved by": r["reviewed_by"]}
                        for r in extra
                    ]
                ),
                hide_index=True,
                use_container_width=True,
            )


# ---------------------------------------------------------------- Cohorts
def cohorts_page() -> None:
    t = tracker()
    names = sorted(t.blocks["Cohort"].unique())
    page_top("cohorts", "Cohorts", f"{len(names)} cohorts.")
    retention = {r["Cohort"]: r for _, r in t.retention.iterrows()}
    risk = t.active.groupby("Cohort")["At-Risk Status"].value_counts().unstack(fill_value=0)
    hist = pd.DataFrame(store().cohort_history())
    target = (date.today() - timedelta(days=7)).isoformat()
    change: dict[str, float] = {}
    if not hist.empty:
        for name, h in hist.groupby("cohort"):
            old = h[h["day"] <= target]
            if len(old) and len(h):
                change[name] = h.iloc[-1]["completion"] - old.iloc[-1]["completion"]
    cards = "".join(
        ui.cohort_card(
            n,
            t.blocks[t.blocks["Cohort"] == n],
            dict(retention.get(n, {})),
            risk.loc[n].to_dict() if n in risk.index else {},
            change.get(n),
        )
        for n in names
    )
    html(f'<div class="uz-cohorts">{cards}</div>')
    st.markdown("### Details")
    wanted = st.query_params.get("cohort")
    cohort = st.selectbox(
        "Cohort",
        names,
        index=names.index(wanted) if wanted in names else 0,
        label_visibility="collapsed",
    )
    if st.query_params.get("cohort") != cohort:
        st.query_params["cohort"] = cohort
    html(
        f'<p class="m"><a href="{ui.link("follow-ups", cohort=cohort)}" target="_self">'
        f"Follow-ups for {ui.text(cohort)} →</a></p>"
    )
    b = t.blocks[t.blocks["Cohort"] == cohort]
    st.dataframe(
        b.drop(columns="Cohort"),
        hide_index=True,
        use_container_width=True,
        column_config={"Completion %": BAR, "Gig Completion %": PCT},
    )
    g = t.gigs[t.gigs["Cohort"] == cohort]
    st.dataframe(
        g[
            [
                "Unique Ref. No.",
                "Block",
                "Gig Name",
                "Type",
                "End Date",
                "Participants",
                "Turned In",
                "Missing",
                "Completion %",
                "Status",
                "Output Link Check",
            ]
        ],
        hide_index=True,
        use_container_width=True,
        column_config={
            "Completion %": BAR,
            "Output Link Check": st.column_config.LinkColumn("Classroom", display_text="Open"),
        },
    )


# ---------------------------------------------------------------- Payouts
def payouts_page() -> None:
    t = tracker()
    page_top("payouts", "Payouts", "Milestone payments learners are eligible for, by block.")
    due = data.payouts(t)
    paid = store().paid()
    due["Paid"] = [(k, b) in paid for k, b in zip(due["Learner Key"], due["Block"], strict=True)]
    cohorts = ["All cohorts", *sorted(due["Cohort"].unique())]
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    cohort = c1.selectbox("Cohort", cohorts, label_visibility="collapsed")
    show = due if cohort == "All cohorts" else due[due["Cohort"] == cohort]
    total = show["Amount (R)"].sum()
    done = show.loc[show["Paid"], "Amount (R)"].sum()
    html(
        ui.bento(
            ui.tile("Eligible", f"R{ui.num(total)}", f"{len(show)} payments", "dark", 2),
            ui.tile("Marked paid", f"R{ui.num(done)}", f"{int(show['Paid'].sum())} payments"),
            ui.tile(
                "Not yet paid",
                f"R{ui.num(total - done)}",
                f"{int((~show['Paid']).sum())} payments",
                "accent" if total - done else "",
            ),
        )
    )
    st.write("")
    with c2:
        download("Download CSV", show.drop(columns="Learner Key"), "payouts.csv")
    if show.empty:
        html('<p class="m">No eligible payments.</p>')
        return
    edited = st.data_editor(
        show.drop(columns="Learner Key"),
        hide_index=True,
        use_container_width=True,
        disabled=[c for c in show.columns if c != "Paid"] if USER.can_edit else True,
        column_config={"Amount (R)": st.column_config.NumberColumn(format="R%d")},
        key=f"payouts-{cohort}",
    )
    if USER.can_edit:
        for i, (_, r) in enumerate(show.iterrows()):
            now = bool(edited.iloc[i]["Paid"])
            if now != bool(r["Paid"]):
                store().set_paid(
                    r["Learner Key"], int(r["Block"]), r["Amount (R)"], now, USER.label
                )
        html(
            '<p class="m">Tick Paid once finance has paid. Payments come from the Milestones '
            "tab of the sheet.</p>"
        )


# ---------------------------------------------------------------- Data
def data_page() -> None:
    t = tracker()
    page_top("data", "Data", "Checks, uploads, the weekly digest and the activity log.")
    tabs = ["Checks", "Uploads", "Digest"] + (["Activity"] if USER.can_edit else [])
    parts = st.tabs(tabs)
    with parts[0]:
        checks_tab(t)
    with parts[1]:
        uploads_tab(t)
    with parts[2]:
        digest_tab(t)
    if USER.can_edit:
        with parts[3]:
            rows = pd.DataFrame(store().audit())
            if len(rows):
                rows["at"] = rows["at"].str.replace("T", " ").str[:16]
                rows = rows.rename(
                    columns={"at": "When", "who": "Who", "action": "What", "detail": "Detail"}
                ).drop(columns="id")
                st.dataframe(rows, hide_index=True, use_container_width=True)
            else:
                html('<p class="m">Nothing logged yet.</p>')


def checks_tab(t: data.Tracker) -> None:
    df = t.learners[t.learners["Check"].astype(str).str.strip() != ""]
    decided = store().decisions()
    open_ = [k for k in df["Learner Key"] if k not in decided]
    html(f'<p class="m">{len(open_)} to confirm, {len(df) - len(open_)} done.</p>')
    if df.empty:
        return
    for _, r in df.iterrows():
        html(ui.check_card(r, decided.get(r["Learner Key"])))
        if not USER.can_edit or r["Learner Key"] in decided:
            continue
        with st.expander(f"Fix {r['Learner Key']}"):
            fix_form(t, r)


def fix_form(t: data.Tracker, r: pd.Series) -> None:
    key = r["Learner Key"]
    check = str(r["Check"])
    if check.startswith("Same name as"):
        others = [k.strip() for k in check.removeprefix("Same name as").split(";")]
        st.write(
            "Merge this account into the other one? Its work then counts once, under "
            "the other account."
        )
        target = st.selectbox("Keep", others, key=f"keep-{key}")
        if st.button("Merge", key=f"merge-{key}"):
            if data.set_learner_cell(
                sheets_svc(), settings().cohort_spreadsheet_id, key, "Same As", target
            ):
                store().decide(key, f"Merged into {target}", USER.label)
                st.success("Saved in the sheet. Refresh from Classroom to see it in the numbers.")
            else:
                st.error("Could not find this learner on the Learners tab.")
    elif check.startswith("Same account also in"):
        other = check.removeprefix("Same account also in").strip()
        st.write("This person is enrolled in two cohorts. Which one is right?")
        right = st.radio(
            "Right cohort",
            [r["Cohort"], other.split(" · ")[-1]],
            key=f"right-{key}",
            horizontal=True,
        )
        if st.button("Save", key=f"save-{key}"):
            note = f"Belongs to {right} (checked by {USER.label}, {date.today():%d %b %Y})"
            data.set_learner_cell(
                sheets_svc(), settings().cohort_spreadsheet_id, key, "Notes", note
            )
            store().decide(key, f"Belongs to {right}", USER.label)
            store().decide(other, f"Belongs to {right}", USER.label)
            st.success("Saved as a note on the Learners tab.")
    else:
        if st.button("Mark as checked", key=f"ok-{key}"):
            store().decide(key, "Checked", USER.label)
            st.rerun()


def uploads_tab(t: data.Tracker) -> None:
    html(
        ui.note(
            "Uploads are saved as not verified. A coordinator approves or rejects each one. "
            "Approved rows show on the learner's page; they never change the numbers."
        )
    )
    saved = store().uploads()
    if saved:
        st.markdown("### Saved uploads")
        for u in saved:
            with st.expander(
                f"{u['name']} · {u['status']} · {u['row_count']} rows · {u['at'][:10]} by {u['by']}"
            ):
                rows = pd.DataFrame(store().upload_rows(u["id"]))
                if len(rows):
                    st.dataframe(
                        rows[["learner", "cohort", "match", "learner_key"]],
                        hide_index=True,
                        use_container_width=True,
                    )
                if USER.can_edit:
                    a, b, c = st.columns(3)
                    if u["status"] != "Approved" and a.button("Approve", key=f"ap-{u['id']}"):
                        store().review_upload(u["id"], "Approved", USER.label)
                        st.rerun()
                    if u["status"] != "Rejected" and b.button("Reject", key=f"rj-{u['id']}"):
                        store().review_upload(u["id"], "Rejected", USER.label)
                        st.rerun()
                    if c.button("Delete", key=f"del-{u['id']}"):
                        store().delete_upload(u["id"], USER.label)
                        st.rerun()

    st.markdown("### New upload")
    file = st.file_uploader(
        "Spreadsheet (.xlsx or .csv)", type=["xlsx", "csv"], label_visibility="collapsed"
    )
    if not file:
        return
    try:
        tables = upload.read(file, file.name)
    except Exception as exc:
        st.error(f"Could not read this file: {exc}")
        return
    if not tables:
        st.warning("No rows found in this file.")
        return
    tab = st.selectbox("Tab", list(tables)) if len(tables) > 1 else next(iter(tables))
    df = tables[tab]
    html(f'<p class="m">{len(df)} rows in {ui.text(tab)}. Check each column.</p>')
    suggested = upload.suggest_mapping(list(df.columns))
    options = [upload.NOT_MAPPED, *df.columns]
    mapping = {}
    cols = st.columns(4)
    for i, field in enumerate(upload.FIELDS):
        choice = cols[i % 4].selectbox(
            field,
            options,
            index=options.index(suggested[field]) if field in suggested else 0,
            key=f"map-{tab}-{field}",
        )
        if choice != upload.NOT_MAPPED:
            mapping[field] = choice
    if "Learner" not in mapping:
        st.info("Pick the column that holds learner names.")
        return
    names = df[mapping["Learner"]].astype(str).tolist()
    cohort = df[mapping["Cohort"]].astype(str).tolist() if "Cohort" in mapping else None
    known = t.learners[t.learners["Status"] != "Merged"]
    unique = pd.DataFrame({"Learner": names, "Cohort": cohort or [""] * len(names)})
    unique = unique.drop_duplicates().reset_index(drop=True)
    matched = upload.match_learners(
        unique["Learner"].tolist(), known, unique["Cohort"].tolist() if cohort else None
    )
    result = pd.concat([unique, matched], axis=1)
    counts = result["Match"].value_counts()
    not_found = int(counts.get("Not found", 0))
    html(
        ui.bento(
            ui.tile("Names in file", str(len(result)), kind="dark"),
            ui.tile("Found", str(counts.get("Found", 0)), "In Classroom"),
            ui.tile("Possible match", str(counts.get("Possibly", 0)), "Check by hand"),
            ui.tile("Not found", str(not_found), "Not in Classroom", "accent" if not_found else ""),
        )
    )
    st.write("")
    html(ui.matches(result))
    if st.button("Save as not verified"):
        found = {(r["Learner"], r["Cohort"]): r for _, r in result.iterrows()}
        rows = []
        for _, raw in df.iterrows():
            name = str(raw[mapping["Learner"]])
            coh = str(raw[mapping["Cohort"]]) if "Cohort" in mapping else ""
            m = found.get((name, coh), {})
            rows.append(
                {
                    "Learner": name,
                    "Cohort": coh,
                    "Match": m.get("Match", ""),
                    "Learner Key": m.get("Learner Key", ""),
                    "data": {f: str(raw[c]) for f, c in mapping.items()},
                }
            )
        store().save_upload(file.name, USER.label, mapping, rows)
        st.success("Saved. A coordinator can approve it above.")
        st.rerun()


def digest_tab(t: data.Tracker) -> None:
    items = data.digest(t, week_ago(), store().latest_outcomes(), 7)
    text = data.digest_text(items, t.updated)
    if not week_ago():
        html(ui.note("The comparison with last week starts once there are 7 days of history."))
    st.code(text, language=None)
    download("Download digest", pd.DataFrame({"Digest": text.splitlines()}), "digest.csv")
    html('<p class="m">Sending by email or WhatsApp is not set up yet.</p>')


USER = current_user()
pages = [
    st.Page(overview, title="Overview", default=True),
    st.Page(follow_ups, title="Follow-ups", url_path="follow-ups"),
    st.Page(learner, title="Learners", url_path="learners"),
    st.Page(cohorts_page, title="Cohorts", url_path="cohorts"),
    st.Page(payouts_page, title="Payouts", url_path="payouts"),
    st.Page(data_page, title="Data", url_path="data"),
]
st.navigation(pages, position="top").run()
