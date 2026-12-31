from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from dvf_data import annual_summary, extract_comparable_sales, get_dvf_resources, read_commune_archive

st.set_page_config(page_title="Observatoire immobilier | Les Deux Alpes", page_icon="🏔️", layout="wide")
st.markdown(
    """
    <style>
      .stApp { background: #f5f7fb; }
      .block-container { max-width: 1440px; padding-top: 2rem; }
      [data-testid="stMetric"] { background: white; border: 1px solid #e8edf5; padding: 18px; border-radius: 16px; }
      div[data-testid="stVerticalBlock"] div[data-testid="stPlotlyChart"] { background: white; border: 1px solid #e8edf5; border-radius: 16px; padding: 12px; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Observatoire immobilier Alpes")
st.caption("Étude exploratoire des ventes d’appartements à partir des données DVF officielles")

with st.sidebar:
    st.header("Paramètres de l’étude")
    commune_code = st.text_input("Code INSEE de la commune", value="38253", max_chars=5)
    st.caption("38253 = Les Deux Alpes. Le périmètre DVF est communal, pas limité à la station.")
    min_area, max_area = st.slider("Surface du studio (m²)", min_value=10, max_value=60, value=(20, 30))
    st.divider()
    st.caption("Les archives nationales peuvent être volumineuses. Les fichiers choisis sont téléchargés puis filtrés localement.")

@st.cache_data(ttl=24 * 60 * 60, show_spinner="Recherche des fichiers DVF officiels…")
def cached_resources() -> list[dict[str, str]]:
    return get_dvf_resources()

@st.cache_data(ttl=7 * 24 * 60 * 60, show_spinner=False)
def cached_archive(url: str, code: str) -> pd.DataFrame:
    return read_commune_archive(url, code)

try:
    resources = cached_resources()
except Exception as error:
    st.error(f"Impossible de récupérer le catalogue DVF : {error}")
    st.stop()

# Keep only comparable transaction files, ordered chronologically by the year in the title.
def resource_year(resource: dict[str, str]) -> int:
    import re
    match = re.search(r"20\d{2}", resource["title"])
    return int(match.group()) if match else 0

resources = sorted(resources, key=resource_year)
available_years = sorted({resource_year(resource) for resource in resources if resource_year(resource)})
if len(available_years) > 1:
    default_start_year = available_years[-3] if len(available_years) >= 3 else available_years[0]
    start_year, end_year = st.slider(
        "Années à analyser",
        min_value=available_years[0],
        max_value=available_years[-1],
        value=(default_start_year, available_years[-1]),
        step=1,
        help="Faites glisser les deux poignées pour choisir la première et la dernière année. Tous les fichiers DVF disponibles dans cette plage seront inclus.",
    )
    selected_resources = [
        resource for resource in resources if start_year <= resource_year(resource) <= end_year
    ]
    st.caption(
        f"Plage sélectionnée : {start_year}–{end_year} · "
        f"{len(selected_resources)} fichier(s) DVF disponible(s)"
    )
else:
    selected_resources = resources
    if available_years:
        st.caption(f"Millésime DVF disponible : {available_years[0]}")

if st.button("Charger et analyser les ventes", type="primary", use_container_width=False):
    st.session_state["run_analysis"] = True

if not st.session_state.get("run_analysis"):
    st.info("Choisissez une plage d’années avec le curseur, puis lancez l’analyse. Au premier chargement, les archives correspondantes sont téléchargées.")
    st.stop()

frames = []
progress = st.progress(0, text="Préparation des données…")
try:
    for index, resource in enumerate(selected_resources, start=1):
        progress.progress((index - 1) / len(selected_resources), text=f"Lecture : {resource['title']}")
        frame = cached_archive(resource["url"], commune_code)
        if not frame.empty:
            frames.append(frame)
    progress.progress(1.0, text="Calcul des indicateurs…")
except Exception as error:
    progress.empty()
    st.error(f"Échec du chargement DVF : {error}")
    st.stop()
progress.empty()

all_rows = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
sales = extract_comparable_sales(all_rows, min_area, max_area)
summary = annual_summary(sales)

st.markdown("### Synthèse")
if sales.empty:
    st.warning("Aucune vente comparable trouvée avec ces critères. Essayez d’élargir la surface ou la période.")
else:
    total = len(sales)
    if total < 5:
        st.info("Moins de 5 ventes comparables sur l’ensemble de la sélection : les indicateurs chiffrés sont masqués.")
    else:
        median_price_m2 = sales["price_m2"].median()
        median_price = sales["price_eur"].median()
        median_area = sales["area_m2"].median()
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Ventes comparables", f"{total:,}".replace(",", " "))
        c2.metric("Prix médian au m²", f"{median_price_m2:,.0f} €".replace(",", " "))
        c3.metric("Prix médian", f"{median_price:,.0f} €".replace(",", " "))
        c4.metric("Surface médiane", f"{median_area:.1f} m²")

    st.markdown("### Évolution annuelle")
    publishable = summary.loc[summary["Ventes"] >= 5].copy()
    suppressed = int((summary["Ventes"] < 5).sum())
    if publishable.empty:
        st.info("Il y a moins de 5 ventes par année dans la sélection : les statistiques annuelles sont masquées pour éviter une lecture trop individualisante.")
    else:
        left, right = st.columns([1.5, 1])
        with left:
            chart = px.line(
                publishable,
                x="Année",
                y="Prix médian €/m²",
                markers=True,
                title="Prix médian des ventes comparables",
                labels={"Prix médian €/m²": "Prix médian (€/m²)"},
            )
            chart.update_traces(line_color="#2563eb", marker_size=9, line_width=3)
            chart.update_layout(plot_bgcolor="white", paper_bgcolor="white", margin=dict(l=20, r=20, t=55, b=20), yaxis_tickprefix="€")
            st.plotly_chart(chart, use_container_width=True)
        with right:
            count_chart = px.bar(publishable, x="Année", y="Ventes", title="Nombre de ventes comparables", text_auto=True)
            count_chart.update_traces(marker_color="#0f766e")
            count_chart.update_layout(plot_bgcolor="white", paper_bgcolor="white", margin=dict(l=20, r=20, t=55, b=20))
            st.plotly_chart(count_chart, use_container_width=True)

        shown = publishable.copy()
        for column in ["Prix médian €/m²", "Prix médian", "P25 €/m²", "P75 €/m²"]:
            shown[column] = shown[column].round(0).astype("int64")
        shown["Surface médiane (m²)"] = shown["Surface médiane (m²)"].round(1)
        st.dataframe(shown, hide_index=True, use_container_width=True, column_config={
            "Prix médian €/m²": st.column_config.NumberColumn(format="%d €"),
            "Prix médian": st.column_config.NumberColumn(format="%d €"),
            "P25 €/m²": st.column_config.NumberColumn(format="%d €"),
            "P75 €/m²": st.column_config.NumberColumn(format="%d €"),
        })
        if suppressed:
            st.caption(f"{suppressed} année(s) avec moins de 5 ventes ne sont pas détaillées dans le tableau.")

st.markdown("### Méthode et limites")
st.markdown(
    """
    - Source : fichiers DVF officiels publiés sur [data.gouv.fr](https://www.data.gouv.fr/datasets/demandes-de-valeurs-foncieres/) ; le catalogue est consulté à l’ouverture pour récupérer les millésimes disponibles.
    - Filtre : ventes de type **Appartement**, surface bâtie dans la plage choisie, et mutation contenant exactement une ligne d’appartement et aucun autre type de local. Cette règle stricte évite d’attribuer le prix total d’une vente mixte ou de plusieurs logements à un seul studio.
    - Les résultats sont agrégés ; aucune adresse, parcelle ou liste de ventes individuelles n’est affichée/exportée. Les millésimes partiels (ex. premier semestre 2026) ne sont pas directement comparables à une année complète.
    - Le code INSEE 38253 couvre toute la commune des Deux Alpes, notamment des secteurs au-delà du cœur de station. DVF ne renseigne pas l’état, l’étage, la vue, les travaux, les charges, le mobilier ou les caractéristiques de copropriété.
    - Ces indicateurs décrivent les ventes enregistrées et ne constituent ni une estimation immobilière ni un avis financier. Lire les [conditions d’utilisation DVF](https://www.data.gouv.fr/datasets/demandes-de-valeurs-foncieres/).
    """
)
