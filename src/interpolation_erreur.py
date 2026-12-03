import re
from pathlib import Path

import pandas as pd

from src.courbe_taux import interpoler_euribor, interpoler_euribor_loglin, interpoler_euribor_spline
from src.donnees import DOSSIER_DATA

DOSSIER_HISTORIQUE = DOSSIER_DATA / "euribor_historique"

PILIERS_COURT = [1, 3, 6]

PILIERS_COMPLET = [1, 3, 6, 12]

PILIERS = PILIERS_COURT

METHODES = {
    "lineaire": interpoler_euribor,
    "loglin": interpoler_euribor_loglin,
    "spline": interpoler_euribor_spline,
}

PERIODES = {
    "1999-2007": ("1999-01", "2007-12"),
    "2008-2013": ("2008-01", "2013-12"),
    "2014-2018": ("2014-01", "2018-12"),
}


def charger_historique(dossier=DOSSIER_HISTORIQUE):
    """Tableau date x maturité (en mois) à partir des fichiers euribor-{n}m-monthly.csv et euribor-{n}y-monthly.csv."""
    series = {}
    for chemin in Path(dossier).glob("euribor-*-monthly.csv"):
        nom = re.fullmatch(r"euribor-(\d+)([my])-monthly\.csv", chemin.name)
        if nom is None:
            continue
        maturite = int(nom.group(1)) * (12 if nom.group(2) == "y" else 1)
        df = pd.read_csv(chemin).sort_values("date")
        serie = pd.Series(
            pd.to_numeric(df["rate"], errors="coerce").values,
            index=pd.PeriodIndex(pd.to_datetime(df["date"]), freq="M"),
        )
        serie = serie.dropna().groupby(level=0).first()
        series[maturite] = serie.combine_first(series[maturite]) if maturite in series else serie
    if not series:
        raise FileNotFoundError(f"Aucun fichier euribor-<n>m-monthly.csv dans {dossier}.")
    historique = pd.DataFrame(series).sort_index()
    historique = historique[sorted(historique.columns)]
    historique.index.name = "date"
    return historique


def couverture(historique):
    """Première date, dernière date et nombre d'observations de chaque maturité."""
    return historique.apply(lambda s: pd.Series({
        "debut": s.first_valid_index(),
        "fin": s.last_valid_index(),
        "n": s.notna().sum(),
    })).T


def erreurs_interpolation(historique, methode, piliers=PILIERS):
    """Erreur (interpolé - observé) en points de base, pour chaque date et chaque maturité hors piliers."""
    base = historique[piliers].dropna()
    interpole = methode(base, maturite_max=max(piliers))
    cibles = [m for m in historique.columns if m not in piliers and m <= max(piliers)]
    observe = historique.loc[base.index, cibles]
    return (interpole[cibles] - observe) * 100


def erreurs_par_methode(historique, methodes=METHODES, piliers=PILIERS):
    """Dictionnaire nom de méthode -> tableau des erreurs (date x maturité)."""
    return {nom: erreurs_interpolation(historique, methode, piliers) for nom, methode in methodes.items()}


def statistiques(erreurs):
    """Nombre d'observations, moyenne, écart-type, variance, MAE, RMSE et maximum (en pb) d'une série d'erreurs."""
    erreurs = pd.Series(erreurs).dropna()
    return pd.Series({
        "n": len(erreurs),
        "moyenne": erreurs.mean(),
        "ecart_type": erreurs.std(),
        "variance": erreurs.var(),
        "mae": erreurs.abs().mean(),
        "rmse": (erreurs ** 2).mean() ** 0.5,
        "max": erreurs.abs().max(),
    })


def comparaison_globale(erreurs_methodes):
    """Statistiques de chaque méthode, toutes dates et toutes maturités confondues, triées par RMSE."""
    return pd.DataFrame({
        nom: statistiques(erreurs.stack()) for nom, erreurs in erreurs_methodes.items()
    }).T.sort_values("rmse")


def comparaison_par_maturite(erreurs_methodes, indicateur="rmse"):
    """Indicateur choisi pour chaque maturité (lignes) et chaque méthode (colonnes)."""
    return pd.DataFrame({
        nom: erreurs.apply(lambda colonne: statistiques(colonne)[indicateur])
        for nom, erreurs in erreurs_methodes.items()
    })


def comparaison_par_periode(erreurs_methodes, indicateur="rmse", periodes=PERIODES):
    """Indicateur choisi pour chaque sous-période (lignes) et chaque méthode (colonnes)."""
    return pd.DataFrame({
        nom: {
            periode: statistiques(erreurs.loc[debut:fin].stack())[indicateur]
            for periode, (debut, fin) in periodes.items()
        }
        for nom, erreurs in erreurs_methodes.items()
    })


def erreur_moyenne_par_date(erreurs_methodes):
    """Erreur absolue moyenne sur les maturités disponibles, pour chaque date et chaque méthode."""
    return pd.DataFrame({nom: erreurs.abs().mean(axis=1) for nom, erreurs in erreurs_methodes.items()})


def meilleure_methode(erreurs_methodes, indicateur="rmse"):
    """Nom de la méthode qui minimise l'indicateur sur l'ensemble des erreurs."""
    return comparaison_globale(erreurs_methodes)[indicateur].idxmin()