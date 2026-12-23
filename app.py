import hashlib
import streamlit as st
from db import DB

st.set_page_config(page_title="Palworld Combo Tracker", layout="wide")


def format_gender(gender: str | None) -> str:
    if gender == "Male":
        return ":blue[♂] Male"
    if gender == "Female":
        return ":red[♀] Female"
    return ""


def pal_entity_key(pal_name: str | None, gender: str | None) -> tuple[str, str]:
    return ((pal_name or "").strip().lower(), (gender or "").strip())


def species_key(pal_ref: str | None) -> str:
    if not pal_ref:
        return ""
    raw = pal_ref.strip()
    # Handle legacy/hashed IDs like "Bakemi_Female__a1b2c3d4e5" or "Bakemi_Female"
    base = raw.split("__", 1)[0]
    if base.endswith("_Male"):
        base = base[: -len("_Male")]
    elif base.endswith("_Female"):
        base = base[: -len("_Female")]
    return base.strip().lower()


def combo_species_key(p1: str | None, p2: str | None) -> frozenset[str] | None:
    s1, s2 = species_key(p1), species_key(p2)
    if not s1 or not s2 or s1 == s2:
        return None
    return frozenset([s1, s2])


def recipe_pal_id(
    pal_name: str,
    gender: str,
    parent_1_name: str | None = None,
    parent_2_name: str | None = None,
) -> str:
    base = f"{pal_name}_{gender}"
    s1, s2 = species_key(parent_1_name), species_key(parent_2_name)
    if not s1 or not s2:
        return base
    pair_tag = "__".join(sorted([s1, s2]))
    digest = hashlib.sha1(f"{base}__{pair_tag}".encode("utf-8")).hexdigest()[:10]
    return f"{base}__{digest}"


def is_same_pal(m: dict, f: dict) -> bool:
    m_name = (m.get("pal_name") or "").strip().lower()
    f_name = (f.get("pal_name") or "").strip().lower()
    return bool(m_name) and m_name == f_name


@st.cache_resource
def get_db_obj():
    return DB(st.secrets["supabase"]["url"])


db_obj = get_db_obj()

# Load rows from Postgres and deduplicate Pals by (pal_name, gender),
# preferring completed/bred rows over empty base rows if both exist.
raw_pals = db_obj.fetch_all_pals()

unique_pals_by_key: dict[tuple[str, str], dict] = {}
for p in raw_pals:
    key = pal_entity_key(p.get("pal_name"), p.get("gender"))
    if not key[0] or key[1] not in ("Male", "Female"):
        continue
    existing = unique_pals_by_key.get(key)
    if existing is None or (not existing.get("complete") and p.get("complete")):
        unique_pals_by_key[key] = p

pals = list(unique_pals_by_key.values())

males = [p for p in pals if p.get("gender") == "Male"]
females = [p for p in pals if p.get("gender") == "Female"]

# Map completed combos by gender-agnostic species pair -> list of registered offspring
completed_combos: dict[frozenset[str], list[dict]] = {}
for p in raw_pals:
    if not p.get("complete"):
        continue
    pair_key = combo_species_key(p.get("parent_1"), p.get("parent_2"))
    if pair_key:
        completed_combos.setdefault(pair_key, []).append(p)

# Add Base / Wild Pal to Pool
with st.expander("➕ Add Base / Wild Pal to Pool"):
    with st.form("add_base_pal", clear_on_submit=True):
        c1, c2, c3 = st.columns([3, 2.2, 1.5])
        base_name = c1.text_input("Pal Name (e.g., Splatterina #1)")
        base_gender = c2.radio(
            "Gender",
            options=["Male", "Female"],
            format_func=format_gender,
            horizontal=True,
        )
        submitted = c3.form_submit_button("Add to Pool", use_container_width=True)

        if submitted and base_name.strip() and base_gender:
            clean_name = base_name.strip()
            unique_id = f"{clean_name}_{base_gender}"
            db_obj.upsert_pal(
                pal_id=unique_id,
                pal_name=clean_name,
                gender=base_gender,
                parent_1=None,
                parent_2=None,
                complete=False,
            )
            st.rerun()

# Build deduplicated species-level pairs from available cross-gender pool
valid_pairs_by_species: dict[frozenset[str], tuple[dict, dict]] = {}
for m in males:
    for f in females:
        if is_same_pal(m, f):
            continue
        sp_key = frozenset([species_key(m["pal_name"]), species_key(f["pal_name"])])
        if sp_key not in valid_pairs_by_species:
            valid_pairs_by_species[sp_key] = (m, f)

valid_pairs = list(valid_pairs_by_species.values())

# Compute remaining incomplete slots (max 2 per species pair) for each parent Pal
incomplete_counts_by_pal: dict[str, int] = {p["id"]: 0 for p in males + females}
for m, f in valid_pairs:
    sp_key = frozenset([species_key(m["pal_name"]), species_key(f["pal_name"])])
    registered_count = min(len(completed_combos.get(sp_key, [])), 2)
    remaining = 2 - registered_count
    incomplete_counts_by_pal[m["id"]] += remaining
    incomplete_counts_by_pal[f["id"]] += remaining

parent_ids = [p["id"] for p in males + females]
parent_meta = {p["id"]: p for p in males + females}

# Main Combo Matrix Header & Progress
st.title("🧬 Palworld Breeding Combo Tracker")
total_combos = len(valid_pairs)
fully_completed_count = sum(
    1
    for m, f in valid_pairs
    if len(completed_combos.get(frozenset([species_key(m["pal_name"]), species_key(f["pal_name"])]), [])) >= 2
)
partial_count = sum(
    1
    for m, f in valid_pairs
    if len(completed_combos.get(frozenset([species_key(m["pal_name"]), species_key(f["pal_name"])]), [])) == 1
)

st.caption(
    f"Pool: {len(males)} :blue[♂] × {len(females)} :red[♀] = {total_combos} Unique Species Combos | "
    f"Full (2/2): {fully_completed_count} | Partial (1/2): {partial_count}"
)
if total_combos > 0:
    st.progress(fully_completed_count / total_combos)

if not valid_pairs or not parent_ids:
    st.info("Add distinct Male and Female Pals above to generate valid combinations.")
else:
    f_col1, f_col2 = st.columns([2.5, 1])
    selected_parent_id = f_col1.selectbox(
        "Show combos involving:",
        options=parent_ids,
        format_func=lambda pid: (
            f"{parent_meta[pid]['pal_name']} "
            f"({':blue[♂]' if parent_meta[pid]['gender'] == 'Male' else ':red[♀]'}) "
            f"— {incomplete_counts_by_pal.get(pid, 0)} incomplete"
        ),
    )
    hide_completed = f_col2.toggle("Hide completed (🟢)", value=False)

    st.divider()

    h_status, h_pair, h_name, h_gender, h_action = st.columns([0.6, 3.0, 2.5, 2.2, 1.5])
    h_status.markdown("**Status**")
    h_pair.markdown("**Parent Pair (:blue[♂] × :red[♀])**")
    h_name.markdown("**Offspring Name**")
    h_gender.markdown("**Gender**")
    h_action.markdown("**Action**")

    visible_rows = 0
    gender_options = ["Male", "Female"]
    selected_species = species_key(parent_meta[selected_parent_id]["pal_name"])

    for m, f in valid_pairs:
        m_sp = species_key(m["pal
