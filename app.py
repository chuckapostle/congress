# Congress PAC & Positions Dashboard
import streamlit as st
import requests
import pandas as pd
import plotly.express as px
import os
import time
from dotenv import load_dotenv
from typing import Dict, Optional

load_dotenv()

API_KEY       = os.getenv('CONGRESS_API_KEY', 'DEMO_KEY')
FEC_API_KEY   = os.getenv('FEC_API_KEY', '')
BASE_URL      = 'https://api.congress.gov/v3'
FEC_BASE      = 'https://api.open.fec.gov/v1'
CURRENT_CONGRESS = 119

ISSUES: Dict[str, Dict] = {
    'Israel':        {'label': 'Support Israel war effort',
                      'kw': ['israel security', 'iron dome', 'idf', 'military aid israel',
                             'israel defense', 'israel assistance']},
    'Gaza':          {'label': 'Peaceful end to war / Palestinian rights',
                      'kw': ['ceasefire', 'palestinian', 'humanitarian aid', 'two-state',
                             'gaza civilian', 'humanitarian corridor']},
    'Healthcare':    {'label': 'Expand US healthcare access',
                      'kw': ['medicaid expansion', 'medicare for all', 'public option',
                             'affordable care', 'health coverage', 'universal health']},
    'Oil':           {'label': 'Support oil & gas industry',
                      'kw': ['oil', 'pipeline', 'lng', 'fossil fuel', 'drilling',
                             'natural gas', 'offshore', 'energy production',
                             'petroleum', 'refinery', 'keystone']},
    'Iran':          {'label': 'Support war / tough stance on Iran',
                      'kw': ['iran sanctions', 'iran nuclear', 'iranian', 'prevent iran',
                             'counter iran', 'maximum pressure', 'islamic republic']},
    'China':         {'label': 'Support tough stance on China',
                      'kw': ['china', 'taiwan', 'uyghur', 'countering china',
                             'decoupling', 'ccp', 'chinese communist', 'falun gong',
                             'tiktok', 'confucius']},
    'Epstein':       {'label': 'Epstein file release & accountability',
                      'kw': ['epstein', 'jeffrey epstein', 'epstein files']},
    'ICJ':           {'label': 'Support ICJ pursuit of international criminals',
                      'kw': ['international court of justice', 'icj', 'war crimes',
                             'international criminal court', 'icc accountability']},
    'Education':     {'label': 'Student loan relief & education access',
                      'kw': ['student loan', 'student debt', 'pell grant',
                             'free tuition', 'loan forgiveness', 'higher education access']},
    'Voting Rights': {'label': 'Increase voter access',
                      'kw': ['voting rights', 'voter access', 'vote by mail',
                             'election access', 'voter registration', 'vra']},
    'Civil Rights':  {'label': 'Protect against ICE & government overreach',
                      'kw': ['ice enforcement', 'due process', 'civil liberties',
                             'civil rights', 'fourth amendment', 'immigration detention',
                             'government surveillance']},
}

# Pre-built lookup used wherever issue key → human label is needed
ISSUE_LABELS = {k: v['label'] for k, v in ISSUES.items()}

DATA_FILE   = 'congress_data.csv'
AIPAC_NAMES = {'aipac', 'american israel public affairs',
               'united democracy project', 'aipac pac'}
# Fundraising conduits that aggregate individual small-dollar donations — not
# special-interest PACs and should not appear in the named-donor breakdown.
_BUNDLER_NAMES = {'winred', 'actblue', 'actblue inc', 'winred inc'}

STATE_ABBREVS = {
    'Alabama':'AL','Alaska':'AK','Arizona':'AZ','Arkansas':'AR','California':'CA',
    'Colorado':'CO','Connecticut':'CT','Delaware':'DE','Florida':'FL','Georgia':'GA',
    'Hawaii':'HI','Idaho':'ID','Illinois':'IL','Indiana':'IN','Iowa':'IA',
    'Kansas':'KS','Kentucky':'KY','Louisiana':'LA','Maine':'ME','Maryland':'MD',
    'Massachusetts':'MA','Michigan':'MI','Minnesota':'MN','Mississippi':'MS','Missouri':'MO',
    'Montana':'MT','Nebraska':'NE','Nevada':'NV','New Hampshire':'NH','New Jersey':'NJ',
    'New Mexico':'NM','New York':'NY','North Carolina':'NC','North Dakota':'ND','Ohio':'OH',
    'Oklahoma':'OK','Oregon':'OR','Pennsylvania':'PA','Rhode Island':'RI','South Carolina':'SC',
    'South Dakota':'SD','Tennessee':'TN','Texas':'TX','Utah':'UT','Vermont':'VT',
    'Virginia':'VA','Washington':'WA','West Virginia':'WV','Wisconsin':'WI','Wyoming':'WY',
}

# Position value → CSS style — single source of truth used by all tables
POS_COLORS = {
    'sponsored':   'background-color:#155724;color:#ffffff',
    'cosponsored': 'background-color:#d4edda;color:#155724',
    'voted_yes':   'background-color:#cce5ff;color:#004085',
    'voted_no':    'background-color:#f8d7da;color:#721c24',
    'neutral':     'background-color:#f8f9fa;color:#6c757d',
}

def _color_position(val: str) -> str:
    return POS_COLORS.get(str(val), '')

# ── helpers ───────────────────────────────────────────────────────────────────

def _get(url: str, timeout: int = 15, headers: dict = None) -> Optional[requests.Response]:
    try:
        return requests.get(url, timeout=timeout, headers=headers or {})
    except requests.RequestException:
        return None

def _fec_get(path: str) -> tuple:
    """
    GET a FEC endpoint with API key always appended.
    Returns (response_or_None, status_note): 'ok' | 'rate_limited' |
    'no_key_rate_limited' | 'http_{code}' | 'network_error'
    """
    key_param = f"api_key={FEC_API_KEY}" if FEC_API_KEY else "api_key=DEMO_KEY"
    sep = '&' if '?' in path else '?'
    r = _get(f"{FEC_BASE}{path}{sep}{key_param}", timeout=15)
    if r is None:
        return None, 'network_error'
    if r.status_code == 429:
        return r, 'no_key_rate_limited' if not FEC_API_KEY else 'rate_limited'
    if r.status_code != 200:
        return r, f'http_{r.status_code}'
    return r, 'ok'

@st.cache_data(ttl=300)
def load_data() -> Optional[pd.DataFrame]:
    try:
        return pd.read_csv(DATA_FILE, index_col=0)
    except Exception:
        return None

def save_data(df: pd.DataFrame):
    df.to_csv(DATA_FILE)

# ── Congress API ──────────────────────────────────────────────────────────────

def fetch_senators(flash) -> pd.DataFrame:
    """Fetch current senators; chamber is nested in terms.item[].chamber."""
    url = (f"{BASE_URL}/member?api_key={API_KEY}"
           f"&congress={CURRENT_CONGRESS}&limit=250&format=json")
    flash("Fetching member list from Congress.gov…")
    r = _get(url)
    if r is None or r.status_code != 200:
        flash(f"❌ Congress API failed — HTTP {r.status_code if r else 'no response'}")
        return pd.DataFrame()
    members = r.json().get('members', [])
    senators = [
        {'bioguide_id': m['bioguideId'], 'name': m['name'],
         'party': m.get('partyName', 'Unknown'), 'state': m.get('state', '')}
        for m in members
        if any(t.get('chamber') == 'Senate'
               for t in m.get('terms', {}).get('item', []))
    ]
    flash(f"Found {len(senators)} senators in the {CURRENT_CONGRESS}th Congress")
    return pd.DataFrame(senators)

def _match_bills(bills: list, kw: list) -> list:
    return [b for b in bills if any(k in b.get('title', '').lower() for k in kw)]

def _paginate_legislation(bioguide_id: str, kind: str, target: int = 200) -> list:
    """
    Paginate /member/{id}/sponsored-legislation or cosponsored-legislation.
    Filters to items that have a title (bills only; amendments have no title).
    The congress filter on this endpoint is unreliable — we collect broadly.
    """
    key = 'sponsoredLegislation' if kind == 'sponsored' else 'cosponsoredLegislation'
    bills, offset = [], 0
    while len(bills) < target:
        r = _get(f"{BASE_URL}/member/{bioguide_id}/{kind}-legislation"
                 f"?api_key={API_KEY}&limit=50&offset={offset}&format=json", timeout=10)
        if not r or r.status_code != 200:
            break
        items = r.json().get(key, [])
        if not items:
            break
        bills.extend(b for b in items if b.get('title', '').strip())
        if len(items) < 50:
            break
        offset += 50
    return bills

def fetch_member_legislation(bioguide_id: str) -> Dict:
    """
    Fetch sponsored and cosponsored bills ONCE per senator.
    Callers apply issue keyword filters locally — avoids the N+1 pattern
    (11 issues × 2 endpoints) that the old per-issue approach produced.
    """
    return {
        'sponsored':   _paginate_legislation(bioguide_id, 'sponsored',   target=200),
        'cosponsored': _paginate_legislation(bioguide_id, 'cosponsored', target=200),
    }

def match_issue(legislation: Dict, issue_key: str) -> Dict:
    """Apply one issue's keywords to pre-fetched legislation data."""
    kw = ISSUES[issue_key]['kw']
    signals = []

    sponsored = _match_bills(legislation['sponsored'], kw)
    if sponsored:
        signals.append(('sponsored', len(sponsored),
                        '; '.join(b.get('title', '')[:60] for b in sponsored[:2])))

    cosponsored = _match_bills(legislation['cosponsored'], kw)
    if cosponsored:
        signals.append(('cosponsored', len(cosponsored),
                        '; '.join(b.get('title', '')[:60] for b in cosponsored[:2])))

    if not signals:
        return {'position': 'neutral', 'summary': 'No sponsorship or votes found', 'count': 0}

    priority = ['sponsored', 'cosponsored']
    signals.sort(key=lambda s: priority.index(s[0]) if s[0] in priority else 99)
    top = signals[0]
    return {'position': top[0],
            'summary': ' | '.join(f"{s[0]}: {s[2]}" for s in signals),
            'count': top[1]}

# ── FEC API ───────────────────────────────────────────────────────────────────

def name_to_fec(name: str, state: str) -> Optional[str]:
    """
    Find Senate FEC candidate ID by last name + state abbreviation.
    The FEC bioguide_id filter parameter returns garbage (not a real filter);
    name+office+state search is the only reliable approach.
    """
    last    = name.split(',')[0].strip()
    abbrev  = STATE_ABBREVS.get(state, '')
    r, note = _fec_get(f"/candidates/search/?q={last}&office=S&state={abbrev}&per_page=5")
    if note != 'ok':
        return None
    results = r.json().get('results', [])
    return results[0]['candidate_id'] if results else None

def get_pac_donors(fec_id: Optional[str]) -> Dict:
    """
    Returns pac_total (all cycles), top 2 named PAC donors, AIPAC total,
    and fec_note explaining the outcome ('ok', 'rate_limited', 'no_fec_id', …).
    Named donor breakdown requires FEC_API_KEY; aggregate total does not.
    """
    empty = {'pac_total': 0, 'pac_donor_1': '', 'pac_donor_1_amt': 0,
             'pac_donor_2': '', 'pac_donor_2_amt': 0, 'aipac_total': 0}

    if not fec_id:
        return {**empty, 'fec_note': 'no_fec_id'}

    # Aggregate totals across all election cycles (election_full avoids per-2yr zeroes)
    r, note = _fec_get(f"/candidate/{fec_id}/totals/?election_full=true")
    if note != 'ok':
        return {**empty, 'fec_note': note}
    pac_total = sum(
        (t.get('other_political_committee_contributions') or 0)
        for t in r.json().get('results', [])
    )

    if not FEC_API_KEY:
        return {**empty, 'pac_total': pac_total, 'fec_note': 'no_key_totals_only'}

    # Principal campaign committee
    r2, note2 = _fec_get(f"/candidate/{fec_id}/committees/?designation=P")
    if note2 != 'ok' or not r2.json().get('results'):
        return {**empty, 'pac_total': pac_total, 'fec_note': f'committee_{note2}'}
    committee_id = r2.json()['results'][0]['committee_id']

    # Itemized PAC contributions to that committee
    r3, note3 = _fec_get(
        f"/schedules/schedule_a/?committee_id={committee_id}"
        f"&contributor_type=committee&sort=-contribution_receipt_amount&per_page=100"
    )
    if note3 != 'ok':
        return {**empty, 'pac_total': pac_total, 'fec_note': f'schedule_a_{note3}'}

    pac_agg: Dict[str, float] = {}
    aipac_total = 0.0
    for item in r3.json().get('results', []):
        if item.get('entity_type') == 'IND':
            continue
        cname  = (item.get('donor_committee_name') or item.get('contributor_name') or '').strip()
        amount = item.get('contribution_receipt_amount', 0) or 0
        if not cname or amount <= 0:
            continue
        if any(b in cname.lower() for b in _BUNDLER_NAMES):
            continue  # skip pass-through fundraising platforms
        pac_agg[cname] = pac_agg.get(cname, 0) + amount
        if any(a in cname.lower() for a in AIPAC_NAMES):
            aipac_total += amount

    # Also check schedule E (independent expenditures) for AIPAC/UDP support
    r4, note4 = _fec_get(
        f"/schedules/schedule_e/?candidate_id={fec_id}"
        f"&sort=-expenditure_amount&per_page=100"
    )
    if note4 == 'ok':
        for item in r4.json().get('results', []):
            cname = (item.get('committee', {}) or {}).get('name', '') or ''
            if not any(a in cname.lower() for a in AIPAC_NAMES):
                continue
            amount = item.get('expenditure_amount', 0) or 0
            support = item.get('support_oppose_indicator', '') == 'S'
            aipac_total += amount if support else 0

    sorted_pacs = sorted(pac_agg.items(), key=lambda x: x[1], reverse=True)
    d1_name, d1_amt = sorted_pacs[0] if sorted_pacs else ('', 0)
    d2_name, d2_amt = sorted_pacs[1] if len(sorted_pacs) > 1 else ('', 0)

    return {'pac_total': pac_total, 'pac_donor_1': d1_name, 'pac_donor_1_amt': d1_amt,
            'pac_donor_2': d2_name, 'pac_donor_2_amt': d2_amt,
            'aipac_total': aipac_total, 'fec_note': 'ok'}

# ── fetch pipeline ────────────────────────────────────────────────────────────

def fetch_batch(batch_size: int, flash, progress_bar):
    df_sen = fetch_senators(flash)
    if df_sen.empty:
        flash("❌ No senators returned — check CONGRESS_API_KEY.")
        return

    existing = load_data()
    if existing is not None and 'bioguide_id' in existing.columns:
        done = set(existing['bioguide_id'])
        df_sen = df_sen[~df_sen['bioguide_id'].isin(done)]
        flash(f"{len(done)} senators already cached — {len(df_sen)} remaining")

    batch = df_sen.head(batch_size)
    if batch.empty:
        flash("✅ All senators already fetched.")
        return

    new_rows = []
    total = len(batch)

    for i, (_, row) in enumerate(batch.iterrows()):
        name = row['name']
        bio  = row['bioguide_id']

        flash(f"[{i+1}/{total}] {name} — FEC lookup…")
        fec_id = name_to_fec(name, row['state'])

        flash(f"[{i+1}/{total}] {name} — PAC donors…")
        pac = get_pac_donors(fec_id)

        # Fetch legislation ONCE, then match all 11 issues locally (2 calls, not 22)
        flash(f"[{i+1}/{total}] {name} — sponsored/cosponsored bills…")
        legislation = fetch_member_legislation(bio)

        issue_results = {issue: match_issue(legislation, issue) for issue in ISSUES}

        progress_bar.progress((i + 1) / total, text=f"{i+1} / {total} senators")

        new_rows.append({
            'bioguide_id':     bio,
            'fec_id':          fec_id,
            'name':            name,
            'party':           row['party'],
            'state':           row['state'],
            'pac_total':       pac['pac_total'],
            'pac_donor_1':     pac['pac_donor_1'],
            'pac_donor_1_amt': pac['pac_donor_1_amt'],
            'pac_donor_2':     pac['pac_donor_2'],
            'pac_donor_2_amt': pac['pac_donor_2_amt'],
            'aipac_total':     pac['aipac_total'],
            'fec_note':        pac.get('fec_note', ''),
            **{f"{k}_pos":     v['position'] for k, v in issue_results.items()},
            **{f"{k}_summary": v['summary']  for k, v in issue_results.items()},
        })
        time.sleep(0.3)

    if new_rows:
        new_df  = pd.DataFrame(new_rows)
        full_df = pd.concat([existing, new_df], ignore_index=True) \
                  if existing is not None else new_df
        save_data(full_df)
        st.cache_data.clear()
        flash(f"✅ Saved {len(new_rows)} senators to {DATA_FILE}")

# ── page config ───────────────────────────────────────────────────────────────

st.set_page_config(page_title="Congress Dashboard", layout="wide")
st.title("🏛️ Congress PAC & Positions Dashboard")

# ── sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.header("Controls")
    st.markdown(f"**Congress.gov:** {'🟢 key set' if API_KEY != 'DEMO_KEY' else '🟡 DEMO_KEY (rate-limited)'}")
    st.markdown(f"**FEC:** {'🟢 key set' if FEC_API_KEY else '🟡 not set — aggregate PAC only, no donor names'}")
    st.divider()

    if st.button("🔌 Test API Connection"):
        with st.status("Testing…", expanded=True) as s:
            r1 = _get(f"{BASE_URL}/member?api_key={API_KEY}&congress={CURRENT_CONGRESS}&limit=1&format=json")
            if r1 and r1.status_code == 200:
                st.write(f"✅ Congress.gov OK — {r1.json().get('pagination', {}).get('count', '?')} members indexed")
            else:
                st.write(f"❌ Congress.gov — HTTP {r1.status_code if r1 else 'no response'}")

            r2, note2 = _fec_get("/candidates/search/?per_page=1")
            if note2 == 'ok':
                st.write("✅ FEC API OK")
            else:
                st.write(f"⚠️ FEC API — {note2} {'(get a free key at api.data.gov)' if 'rate' in note2 else ''}")

            s.update(label="Done", state="complete")

    st.divider()
    batch_size = st.slider("Senators per fetch", 1, 20, 5)
    fetch_btn  = st.button("🔄 Fetch Senators", type="primary", use_container_width=True)
    st.divider()

    if st.button("🗑️ Clear saved data"):
        if os.path.exists(DATA_FILE):
            os.remove(DATA_FILE)
            st.cache_data.clear()
            st.success("Cleared.")
        else:
            st.info("No data file found.")

# ── fetch ─────────────────────────────────────────────────────────────────────
if fetch_btn:
    progress_bar = st.progress(0, text="Starting…")
    status_box   = st.empty()

    def flash(msg: str):
        status_box.info(f"⏳  {msg}")

    fetch_batch(batch_size, flash, progress_bar)
    progress_bar.empty()
    status_box.success("✅ Fetch complete — scroll down to see results.")

# ── dashboard ─────────────────────────────────────────────────────────────────
st.divider()
df = load_data()

if df is None or df.empty:
    st.info("No data yet. Use **Fetch Senators** in the sidebar to start building the dataset.")
    st.stop()

# Filters
with st.expander("🔍 Filters", expanded=False):
    fc1, fc2 = st.columns(2)
    sel_party = fc1.selectbox("Party", ['All'] + sorted(df['party'].dropna().unique().tolist()))
    sel_state = fc2.selectbox("State", ['All'] + sorted(df['state'].dropna().unique().tolist()))

view = df
if sel_party != 'All':
    view = view[view['party'] == sel_party]
if sel_state != 'All':
    view = view[view['state'] == sel_state]

# PAC note warnings
if 'fec_note' in view.columns:
    rate_limited = view['fec_note'].str.contains('rate_limit', na=False).sum()
    no_key       = (view['fec_note'] == 'no_key_totals_only').sum()
    if rate_limited:
        st.warning(f"⚠️ {rate_limited} senator(s) hit the FEC rate limit — get a free key at api.data.gov to fix this.")
    elif no_key:
        st.info(f"ℹ️ PAC total shown for {no_key} senator(s) but donor names need FEC_API_KEY in .env.")

# Summary metrics
st.subheader(f"Overview — {len(view)} senators")
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Senators",     len(view))
m2.metric("Democrats",    int((view['party'] == 'Democratic').sum()))
m3.metric("Republicans",  int((view['party'] == 'Republican').sum()))
m4.metric("Avg PAC $",    f"${view['pac_total'].mean():,.0f}"   if 'pac_total'   in view.columns else "N/A")
m5.metric("AIPAC-linked", int((view['aipac_total'] > 0).sum()) if 'aipac_total' in view.columns else "N/A")

st.divider()

# ── PAC donors table ──────────────────────────────────────────────────────────
st.subheader("💰 Top PAC Donors by Senator")
pac_cols = ['name', 'party', 'state', 'pac_total',
            'pac_donor_1', 'pac_donor_1_amt',
            'pac_donor_2', 'pac_donor_2_amt', 'aipac_total']
present = [c for c in pac_cols if c in view.columns]

if present:
    pac_view = view[present]
    if 'aipac_total' in pac_view.columns:
        pac_view = pac_view.sort_values('aipac_total', ascending=False)

    def _highlight_aipac(row):
        color = 'background-color:#fff3cd' if row.get('aipac_total', 0) > 0 else ''
        return [color] * len(row)

    st.dataframe(
        pac_view.style.apply(_highlight_aipac, axis=1),
        use_container_width=True, hide_index=True,
        column_config={
            'pac_total':       st.column_config.NumberColumn('Total PAC $',  format='$%.0f'),
            'pac_donor_1_amt': st.column_config.NumberColumn('Donor 1 $',    format='$%.0f'),
            'pac_donor_2_amt': st.column_config.NumberColumn('Donor 2 $',    format='$%.0f'),
            'aipac_total':     st.column_config.NumberColumn('AIPAC $',      format='$%.0f'),
        }
    )

if 'aipac_total' in view.columns and view['aipac_total'].sum() > 0:
    aipac_df = view[view['aipac_total'] > 0].sort_values('aipac_total', ascending=False)
    fig_aipac = px.bar(
        aipac_df, x='name', y='aipac_total', color='party',
        color_discrete_map={'Democratic': '#1f77b4', 'Republican': '#d62728', 'Independent': '#2ca02c'},
        labels={'name': 'Senator', 'aipac_total': 'AIPAC Contributions ($)'},
        title="AIPAC Contributions by Senator",
    )
    fig_aipac.update_layout(xaxis_tickangle=-45)
    st.plotly_chart(fig_aipac, use_container_width=True)

st.divider()

# ── Issue positions ───────────────────────────────────────────────────────────
pos_cols = [c for c in df.columns if c.endswith('_pos')]

st.subheader("📜 Issue Positions")
if pos_cols:
    pos_score_map = {'sponsored': 2, 'cosponsored': 1, 'voted_yes': 1,
                     'voted_no': -2, 'neutral': 0, 'unknown': 0}
    score = view[pos_cols].apply(lambda col: col.map(pos_score_map).fillna(0)).sum(axis=1)

    fig_scatter = px.scatter(
        view, x='pac_total', y=score, color='party',
        color_discrete_map={'Democratic': '#1f77b4', 'Republican': '#d62728', 'Independent': '#2ca02c'},
        hover_name='name',
        hover_data=['state', 'aipac_total'] if 'aipac_total' in view.columns else ['state'],
        labels={'x': 'Total PAC Contributions ($)', 'y': 'Issue Activity Score'},
        title="PAC Funding vs Issue Activity Score",
    )
    st.plotly_chart(fig_scatter, use_container_width=True)

    positive = {'sponsored', 'cosponsored', 'voted_yes'}
    activity_counts = {
        ISSUE_LABELS.get(col.replace('_pos', ''), col.replace('_pos', '')):
        int(view[col].isin(positive).sum())
        for col in pos_cols if col in view.columns
    }
    fig_bar = px.bar(
        x=list(activity_counts.values()), y=list(activity_counts.keys()),
        orientation='h',
        labels={'x': 'Senators with activity (sponsored / cosponsored / voted yes)', 'y': ''},
        title="Senators with recorded activity per issue",
        color=list(activity_counts.values()), color_continuous_scale='Blues',
    )
    fig_bar.update_coloraxes(showscale=False)
    fig_bar.update_layout(height=420)
    st.plotly_chart(fig_bar, use_container_width=True)

# Full positions table
with st.expander("📋 Full positions table"):
    st.markdown(
        "**Legend:** "
        "<span style='background:#155724;color:#fff;padding:2px 6px'>sponsored</span> &nbsp;"
        "<span style='background:#d4edda;color:#155724;padding:2px 6px'>cosponsored</span> &nbsp;"
        "<span style='background:#cce5ff;color:#004085;padding:2px 6px'>voted yes</span> &nbsp;"
        "<span style='background:#f8d7da;color:#721c24;padding:2px 6px'>voted no</span> &nbsp;"
        "<span style='background:#f8f9fa;color:#6c757d;padding:2px 6px'>neutral</span>",
        unsafe_allow_html=True,
    )
    display_cols = ['name', 'party', 'state'] + pos_cols
    tbl = view[[c for c in display_cols if c in view.columns]].copy()
    tbl.columns = [c.replace('_pos', '') for c in tbl.columns]
    pos_display_cols = [c.replace('_pos', '') for c in pos_cols if c in view.columns]
    st.dataframe(
        tbl.style.map(_color_position, subset=pos_display_cols),
        use_container_width=True, hide_index=True,
    )

st.divider()

# ── Senator detail ────────────────────────────────────────────────────────────
st.subheader("🔎 Senator Detail")
sel_name = st.selectbox("Select senator", sorted(view['name'].tolist()))
if sel_name:
    row = view[view['name'] == sel_name].iloc[0]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Party",     row.get('party', 'N/A'))
    c2.metric("State",     row.get('state', 'N/A'))
    c3.metric("Total PAC", f"${row.get('pac_total', 0):,.0f}")
    c4.metric("AIPAC",     f"${row.get('aipac_total', 0):,.0f}")

    fec_note = row.get('fec_note', '')
    if fec_note and fec_note not in ('ok', 'no_key_totals_only', ''):
        st.warning(f"⚠️ FEC data incomplete: `{fec_note}` — PAC figures may be zero.")
    elif fec_note == 'no_key_totals_only':
        st.info("ℹ️ PAC total shown; named donor breakdown needs FEC_API_KEY.")

    d1, d2 = row.get('pac_donor_1', ''), row.get('pac_donor_2', '')
    if d1:
        donor_str = f"**Top PAC donors:** 1) {d1} (${row.get('pac_donor_1_amt', 0):,.0f})"
        if d2:
            donor_str += f"  2) {d2} (${row.get('pac_donor_2_amt', 0):,.0f})"
        st.markdown(donor_str)

    issue_rows = [
        {'Issue': k, 'Goal': ISSUE_LABELS[k], 'Position': row.get(f"{k}_pos", ''),
         'Detail': row.get(f"{k}_summary", '')}
        for k in ISSUES if f"{k}_pos" in row.index
    ]
    if issue_rows:
        st.dataframe(
            pd.DataFrame(issue_rows).style.map(_color_position, subset=['Position']),
            use_container_width=True, hide_index=True,
        )

st.sidebar.caption(
    "Keys in .env:\n"
    "CONGRESS_API_KEY → api.congress.gov\n"
    "FEC_API_KEY → api.open.fec.gov"
)
