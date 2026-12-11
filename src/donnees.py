from pathlib import Path

import pandas as pd

DOSSIER_DATA = Path(__file__).resolve().parent.parent / "data"

FICHIERS_EURIBOR = {
    1: "euribor_1m.csv",
    3: "euribor_3m.csv",
    6: "euribor_6m.csv",
    12: "euribor_12m.csv",
}


def lire_serie_bce(chemin):
    """Lecture des taux Euribor téléchargés depuis la BCE"""
    df = pd.read_csv(chemin)
    serie = pd.Series(
        pd.to_numeric(df["OBS_VALUE"], errors="coerce").values,
        index=pd.PeriodIndex(df["TIME_PERIOD"].astype(str), freq="M"),
    )
    return serie.dropna().sort_index()


def fusionner_euribor(fichiers=FICHIERS_EURIBOR, dossier=DOSSIER_DATA, sortie="euribor_data.csv"):
    """Fusion des fichiers CSV en un seul dataset .CSV"""
    series = {mat: lire_serie_bce(Path(dossier) / nom) for mat, nom in fichiers.items()}
    tableau = pd.DataFrame(series).dropna().sort_index()
    tableau.index.name = "date"

    chemin_sortie = Path(dossier) / sortie
    tableau.to_csv(chemin_sortie)
    print(f"{len(tableau)} mois enregistres dans {chemin_sortie} "
          f"({tableau.index.min()} -> {tableau.index.max()})")
    return tableau


def charger_euribor(dossier=DOSSIER_DATA, nom="euribor_data.csv"):
    """Renvoie le tableau des données brut Euribor"""
    tableau = pd.read_csv(Path(dossier) / nom, index_col="date")
    tableau.index = pd.PeriodIndex(tableau.index, freq="M")
    tableau.columns = [int(c) for c in tableau.columns]
    return tableau


DOSSIER_BLOOMBERG = DOSSIER_DATA / "bloomberg"

FICHIERS_BLOOMBERG = (
    "Bloomberg_Histo4Y_SwapOIS_au14112013.xlsx",  # 01/01/2009 -> 14/11/2013
    "Données Bloomberg.xlsx",                     # 31/12/2009 -> 08/11/2012 (sous-ensemble)
)


def maturite_ticker_ois(ticker):
    """Maturité en mois d'un ticker de swap OIS EONIA Bloomberg.

    EUSWEA..EUSWEK -> 1..11 mois ; EUSWE1A..EUSWE1K -> 13..23 mois ; EUSWEn -> n ans.
    """
    code = ticker.split()[0].removeprefix("EUSWE")
    lettres = "ABCDEFGHIJK"
    if code and code[-1] in lettres:
        annees = int(code[:-1]) if code[:-1] else 0
        return 12 * annees + lettres.index(code[-1]) + 1
    return 12 * int(code)


def lire_feuille_bloomberg(chemin, feuille="bloomberg"):
    """Lit une feuille Bloomberg au format (Date, PX_LAST) par paire de colonnes.

    Renvoie un DataFrame : index = dates, colonnes = maturités en mois, valeurs en %.
    """
    brut = pd.read_excel(chemin, sheet_name=feuille, header=None)
    series = {}
    for j in range(0, brut.shape[1] - 1, 2):
        ticker = brut.iat[0, j]
        if not isinstance(ticker, str) or not ticker.startswith("EUSWE"):
            continue
        mois = maturite_ticker_ois(ticker)
        if mois in series:  # le ticker 1M apparaît deux fois dans les fichiers
            continue
        dates = pd.to_datetime(brut.iloc[2:, j], errors="coerce")
        valeurs = pd.to_numeric(brut.iloc[2:, j + 1], errors="coerce")
        serie = pd.Series(valeurs.values, index=dates.values).dropna()
        serie = serie[serie.index.notna()]
        series[mois] = serie[~serie.index.duplicated(keep="last")]

    tableau = pd.DataFrame(series).sort_index()
    tableau = tableau[sorted(tableau.columns)]
    tableau.index.name = "date"
    return tableau


def charger_ois_bloomberg(fichiers=FICHIERS_BLOOMBERG, dossier=DOSSIER_BLOOMBERG):
    """Historique des taux de swaps OIS EONIA (en %), tous fichiers fusionnés.

    En cas de doublon, le premier fichier de la liste (le plus récent) est prioritaire.
    """
    tableau = None
    for nom in fichiers:
        chemin = Path(dossier) / nom
        if not chemin.exists():
            continue
        xls = pd.ExcelFile(chemin)
        feuille = next(f for f in xls.sheet_names if f.lower() == "bloomberg")
        donnees = lire_feuille_bloomberg(chemin, feuille)
        tableau = donnees if tableau is None else tableau.combine_first(donnees)
    if tableau is None:
        raise FileNotFoundError(f"Aucun fichier Bloomberg trouvé dans {dossier}.")
    return tableau


def dernieres_cotations(tableau, date=None):
    """Dernière cotation disponible de chaque maturité à la date donnée (par défaut la plus récente).

    Renvoie un DataFrame (index = maturité en mois) avec le taux (%) et sa date d'observation,
    ce qui permet de repérer les cotations anciennes.
    """
    date = tableau.index.max() if date is None else pd.Timestamp(date)
    historique = tableau.loc[:date]
    lignes = {}
    for mois in historique.columns:
        serie = historique[mois].dropna()
        if not serie.empty:
            lignes[mois] = {"taux": serie.iloc[-1], "date_obs": serie.index[-1]}
    cotations = pd.DataFrame.from_dict(lignes, orient="index")
    cotations.index.name = "mois"
    cotations["anciennete_j"] = (date - cotations["date_obs"]).dt.days
    return cotations


if __name__ == "__main__":
    fusionner_euribor()