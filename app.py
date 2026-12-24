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


def compute_stats(counts: dict[str, int]) -> dict[str, float | int]:
    red = counts["red"]
    yellow = counts["yellow"]
    green = counts["green"]
    total = red + yellow + green
    if total == 0:
        return {
            "total": 0,
            "red": 0,
            "yellow": 0,
            "green": 0,
            "pct_unrecorded": 0.0,
            "pct_recorded": 0.0,
            "pct_complete": 0.0,
        }
    return {
        "total": total,
        "red": red,
        "yellow": yellow,
        "green": green,
        "pct_unrecorded": (red / total) * 100,
        "pct_recorded": ((yellow + green) / total) * 100,
        "pct_complete": (green / total) * 100,
    }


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

# Map completed combos by gender-agnostic species pair -> deduplicated offspring
completed_combos: dict[frozenset[str], list[dict]] = {}
seen_combo_ids: set[str] = set()
for p in raw_pals:
    if not p.get("complete"):
        continue
    pid = p.get("id")
    if pid:
        if pid in seen_combo_ids:
            continue
        seen_combo_ids.add(pid)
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

# Track species by gender and compute red / yellow / green combo stats per side
species_by_gender: dict[str, dict[str, str]] = {"Male": {}, "Female": {}}
raw_counts_by_gender_species: dict[str, dict[str, dict[str, int]]] = {
    "Male": {},
    "Female": {},
}

for p in males:
    sp = species_key(p["pal_name"])
    if sp:
        species_by_gender["Male"][sp] = p["pal_name"].strip()
        raw_counts_by_gender_species["Male"].setdefault(
            sp, {"red": 0, "yellow": 0, "green": 0}
        )

for p in females:
    sp = species_key(p["pal_name"])
    if sp:
        species_by_gender["Female"][sp] = p["pal_name"].strip()
        raw_counts_by_gender_species["Female"].setdefault(
            sp, {"red": 0, "yellow": 0, "green": 0}
        )

for m, f in valid_pairs:
    m_sp = species_key(m["pal_name"])
    f_sp = species_key(f["pal_name"])
    sp_key = frozenset([m_sp, f_sp])
    reg_count = len(completed_combos.get(sp_key, []))

    if reg_count >= 2:
        bucket = "green"
    elif reg_count == 1:
        bucket = "yellow"
    else:
        bucket = "red"

    raw_counts_by_gender_species["Male"][m_sp][bucket] += 1
    raw_counts_by_gender_species["Female"][f_sp][bucket] += 1

# Main Combo Matrix Header & Progress
st.title("🧬 Palworld Breeding Combo Tracker")
total_combos = len(valid_pairs)
fully_completed_count = sum(
    1
    for m, f in valid_pairs
    if len(
        completed_combos.get(
            frozenset([species_key(m["pal_name"]), species_key(f["pal_name"])]), []
        )
    )
    >= 2
)
partial_count = sum(
    1
    for m, f in valid_pairs
    if len(
        completed_combos.get(
            frozenset([species_key(m["pal_name"]), species_key(f["pal_name"])]), []
        )
    )
    == 1
)

st.caption(
    f"Pool: {len(males)} :blue[♂] × {len(females)} :red[♀] = {total_combos} Unique Species Combos | "
    f"Full (2/2): {fully_completed_count} | Partial (1/2): {partial_count}"
)
if total_combos > 0:
    st.progress(fully_completed_count / total_combos)

if not valid_pairs:
    st.info("Add distinct Male and Female Pals above to generate valid combinations.")
else:
    f_toggle, f_dropdown, f_hide_done, f_hide_rec = st.columns([1.2, 2.4, 1.0, 1.0])

    selected_gender = (
        f_toggle.segmented_control(
            "Filter gender",
            options=["Male", "Female"],
            default="Male",
            format_func=format_gender,
            selection_mode="single",
            label_visibility="collapsed",
        )
        or "Male"
    )

    gender_species_map = species_by_gender[selected_gender]
    species_options = sorted(gender_species_map.keys())

    hide_completed = f_hide_done.toggle("Hide completed (🟢)", value=False)
    hide_recorded = f_hide_rec.toggle("Hide recorded (🟡)", value=False)

    if not species_options:
        st.info(f"No {selected_gender} Pals in pool.")
        selected_species = None
    else:
        stats_lookup = {
            sp: compute_stats(counts)
            for sp, counts in raw_counts_by_gender_species[selected_gender].items()
        }
        selected_species = f_dropdown.selectbox(
            f"Show combos involving ({selected_gender}):",
            options=species_options,
            format_func=lambda sp: (
                f"{gender_species_map[sp]} — "
                f"{stats_lookup[sp]['pct_recorded']:.1f}% recorded"
            ),
        )

    st.divider()

    if selected_species:
        pal_stats = compute_stats(
            raw_counts_by_gender_species[selected_gender][selected_species]
        )
        m1, m2, m3 = st.columns(3)
        m1.metric(
            "Unrecorded (🔴)",
            f"{pal_stats['pct_unrecorded']:.1f}%",
            f"{pal_stats['red']} / {pal_stats['total']} combos",
            delta_color="off",
        )
        m2.metric(
            "Recorded (🟡 + 🟢)",
            f"{pal_stats['pct_recorded']:.1f}%",
            f"{pal_stats['yellow'] + pal_stats['green']} / {pal_stats['total']} combos",
            delta_color="off",
        )
        m3.metric(
            "Complete (🟢)",
            f"{pal_stats['pct_complete']:.1f}%",
            f"{pal_stats['green']} / {pal_stats['total']} combos",
            delta_color="off",
        )

        h_status, h_pair, h_name, h_gender, h_action = st.columns(
            [0.6, 3.0, 2.5, 2.2, 1.5]
        )
        h_status.markdown("**Status**")
        h_pair.markdown("**Parent Pair (:blue[♂] × :red[♀])**")
        h_name.markdown("**Offspring Name**")
        h_gender.markdown("**Gender**")
        h_action.markdown("**Action**")

        visible_rows = 0
        gender_options = ["Male", "Female"]

        for m, f in valid_pairs:
            m_sp = species_key(m["pal_name"])
            f_sp = species_key(f["pal_name"])

            if selected_gender == "Male" and m_sp != selected_species:
                continue
            if selected_gender == "Female" and f_sp != selected_species:
                continue

            sp_key = frozenset([m_sp, f_sp])
            combo_uid = "__".join(sorted([m_sp, f_sp]))
            registered_children = completed_combos.get(sp_key, [])
            registered_genders = {c.get("gender") for c in registered_children}
            reg_count = len(registered_children)
            is_fully_complete = reg_count >= 2
            is_recorded_only = reg_count == 1

            if hide_completed and is_fully_complete:
                continue
            if hide_recorded and is_recorded_only:
                continue

            visible_rows += 1
            col_status, col_pair, col_name, col_gender, col_action = st.columns(
                [0.6, 3.0, 2.5, 2.2, 1.5]
            )

            with col_status:
                if is_fully_complete:
                    st.markdown("🟢")
                elif is_recorded_only:
                    st.markdown("🟡")
                else:
                    st.markdown("🔴")

            with col_pair:
                st.markdown(
                    f"**{m['pal_name']}** :blue[♂] × **{f['pal_name']}** :red[♀]"
                )
                if registered_children:
                    badges = ", ".join(
                        f"{c['pal_name']} ({':blue[♂]' if c.get('gender') == 'Male' else ':red[♀]'})"
                        for c in registered_children
                    )
                    st.caption(f"Registered ({reg_count}/2): {badges}")

            latest_child = registered_children[-1] if registered_children else None
            default_name = latest_child["pal_name"] if latest_child else ""

            available_genders = [g for g in gender_options if g not in registered_genders]
            default_gender_idx = (
                gender_options.index(latest_child["gender"])
                if is_fully_complete
                and latest_child
                and latest_child.get("gender") in gender_options
                else None
            )

            with col_name:
                child_name = st.text_input(
                    "Offspring Name",
                    value=default_name,
                    key=f"name_{combo_uid}_{reg_count}",
                    label_visibility="collapsed",
                    placeholder="Enter hatched Pal name...",
                    disabled=is_fully_complete,
                )

            with col_gender:
                if is_fully_complete:
                    child_gender = st.radio(
                        "Offspring Gender",
                        options=gender_options,
                        index=default_gender_idx,
                        format_func=format_gender,
                        horizontal=True,
                        key=f"gender_{combo_uid}_done",
                        label_visibility="collapsed",
                        disabled=True,
                    )
                else:
                    child_gender = st.radio(
                        "Offspring Gender",
                        options=available_genders,
                        index=None,
                        format_func=format_gender,
                        horizontal=True,
                        key=f"gender_{combo_uid}_{reg_count}",
                        label_visibility="collapsed",
                    )

            with col_action:
                same_gender_blocked = child_gender in registered_genders
                can_register = (
                    bool(child_name.strip())
                    and bool(child_gender)
                    and not is_fully_complete
                    and not same_gender_blocked
                )
                button_label = (
                    "Full (2/2)"
                    if is_fully_complete
                    else f"Register ({reg_count}/2)"
                )
                if st.button(
                    button_label,
                    key=f"btn_{combo_uid}_{reg_count}",
                    disabled=not can_register,
                    use_container_width=True,
                ):
                    clean_child = child_name.strip()
                    child_id = recipe_pal_id(
                        clean_child,
                        child_gender,
                        m["pal_name"],
                        f["pal_name"],
                    )

                    db_obj.upsert_pal(
                        pal_id=child_id,
                        pal_name=clean_child,
                        gender=child_gender,
                        parent_1=m["id"],
                        parent_2=f["id"],
                        complete=True,
                    )
                    st.rerun()

        if visible_rows == 0:
            st.info("No matching combinations under the current filters.")
