# Observatoire immobilier — Les Deux Alpes

Prototype Streamlit de suivi des ventes d'appartements issus des fichiers DVF officiels. Le tableau de bord filtre par code INSEE, surface et millésimes, puis affiche des statistiques agrégées.

## Démarrage

1. Installer les dépendances : `pip install -r requirements.txt`
2. Démarrer l'application : `streamlit run app.py`
3. Sélectionner les millésimes souhaités et cliquer sur **Charger et analyser les ventes**.

Le premier chargement peut télécharger plusieurs archives nationales (quelques dizaines de Mo chacune). Les données filtrées sont mises en cache localement par Streamlit.

## Méthodologie

- Code INSEE initial : `38253` (Les Deux Alpes), département `38`.
- Filtre initial : appartements entre 20 et 30 m², ventes classiques (`Vente`).
- Par prudence, une transaction n'est retenue que si elle contient une seule ligne de type appartement et aucun autre type de local. Cela réduit le risque d'attribuer le prix global d'une transaction comprenant plusieurs biens à un seul appartement, mais exclut certaines ventes réelles.
- Les résultats sont agrégés par année. Les années avec moins de cinq ventes comparables ne sont pas détaillées.
- La commune n'est pas le périmètre exact de la station ; les ventes DVF n'indiquent pas la qualité du bien, les charges, l'étage, l'exposition ou les travaux.

## Source et conformité

Les fichiers sont récupérés depuis le catalogue de [Demandes de valeurs foncières (DVF)](https://www.data.gouv.fr/datasets/demandes-de-valeurs-foncieres/). L'interface n'affiche pas de détail par transaction, adresse ou parcelle ; consulter les conditions officielles avant toute autre réutilisation.
