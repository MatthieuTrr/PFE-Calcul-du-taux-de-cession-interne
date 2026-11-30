import numpy as np
import pandas as pd
from scipy.interpolate import CubicSpline

from src.donnees import charger_euribor


def interpoler_euribor(tableau, maturite_max=12):
    """Interpolation linéaire pour combler les trous dans la courbe Euribor.
    Permet  d'avoir les taux pour des maturités de 1 à 12 mois."""
    colonnes = range(1, maturite_max + 1)
    return tableau.reindex(columns=colonnes).interpolate(method="index", axis=1)


def taux_vers_facteur(taux, t):
    """Taux simple (en %) -> facteur d'actualisation P(t) = 1 / (1 + r t)."""
    return 1.0 / (1.0 + np.asarray(taux, dtype=float) / 100 * np.asarray(t, dtype=float))


def facteur_vers_taux(facteur, t):
    """Facteur d'actualisation -> taux simple (en %) : r = (1/P - 1) / t."""
    facteur = np.asarray(facteur, dtype=float)
    t = np.asarray(t, dtype=float)
    return (1.0 / facteur - 1.0) / t * 100


def facteur_actualisation_loglin(t, t_piliers, ln_p_piliers):
    """Facteur d'actualisation P(t) interpolé log-linéairement.

    t_piliers / ln_p_piliers : piliers triés, avec le point d'ancrage (0, 0) en tête.
    t peut être un scalaire ou un tableau (en années).
    """
    t = np.asarray(t, dtype=float)
    t_piliers = np.asarray(t_piliers, dtype=float)
    ln_p_piliers = np.asarray(ln_p_piliers, dtype=float)

    ln_p = np.interp(t, t_piliers, ln_p_piliers)

    t_n, ln_p_n = t_piliers[-1], ln_p_piliers[-1]
    dernier_forward = (ln_p_piliers[-2] - ln_p_n) / (t_n - t_piliers[-2])
    ln_p = np.where(t > t_n, ln_p_n - dernier_forward * (t - t_n), ln_p)

    ln_p = np.where(t <= 0, 0.0, ln_p)
    return np.exp(ln_p)


def construire_piliers(maturites_mois, taux):
    """Renvoie (t_piliers, ln_p_piliers) à partir des taux Euribor d'une date.

    Les piliers manquants (NaN) sont ignorés ; le point (0, 0) est ajouté en tête.
    """
    maturites_mois = np.asarray(maturites_mois, dtype=float)
    taux = np.asarray(taux, dtype=float)

    valides = ~np.isnan(taux)
    ordre = np.argsort(maturites_mois[valides])
    t = maturites_mois[valides][ordre] / 12
    r = taux[valides][ordre]
    if len(t) == 0:
        raise ValueError("Aucun taux disponible pour construire la courbe.")

    ln_p = np.log(taux_vers_facteur(r, t))
    return np.concatenate(([0.0], t)), np.concatenate(([0.0], ln_p))


def interpoler_euribor_loglin(tableau, maturite_max=12):
    """Interpolation log-linéaire des facteurs d'actualisation de la courbe Euribor.

    Renvoie les taux simples (en %) pour des maturités de 1 à maturite_max mois.
    """
    colonnes = list(range(1, maturite_max + 1))
    t_cibles = np.array(colonnes, dtype=float) / 12
    maturites_piliers = list(tableau.columns)

    lignes = []
    for _, taux in tableau.iterrows():
        t_piliers, ln_p_piliers = construire_piliers(maturites_piliers, taux.values)
        facteurs = facteur_actualisation_loglin(t_cibles, t_piliers, ln_p_piliers)
        lignes.append(facteur_vers_taux(facteurs, t_cibles))

    return pd.DataFrame(lignes, index=tableau.index, columns=colonnes)


def interpoler_euribor_spline(tableau, maturite_max=12):
    """Interpolation par spline cubique naturelle des taux Euribor.

    Renvoie les taux (en %) pour des maturités de 1 à maturite_max mois.
    Hors des piliers, la spline est prolongée par son polynôme de bord.
    """
    colonnes = list(range(1, maturite_max + 1))
    maturites_piliers = np.asarray(tableau.columns, dtype=float)

    lignes = []
    for _, taux in tableau.iterrows():
        valeurs = taux.values.astype(float)
        valides = ~np.isnan(valeurs)
        ordre = np.argsort(maturites_piliers[valides])
        x = maturites_piliers[valides][ordre]
        y = valeurs[valides][ordre]
        if len(x) < 2:
            raise ValueError("Il faut au moins deux piliers pour une spline.")
        spline = CubicSpline(x, y, bc_type="natural")
        lignes.append(spline(colonnes))

    return pd.DataFrame(lignes, index=tableau.index, columns=colonnes)


def charger_courbe(date, nb_mois, methode=interpoler_euribor, tableau=None):
    """Renvoie le courbe euribor pour une date donnée jusqu'à une maturité demandée."""
    if not 1 <= nb_mois <= 12:
        raise ValueError(f"nb_mois = {nb_mois} : l'Euribor ne va que de 1 a 12 mois.")

    if tableau is None:
        tableau = charger_euribor()

    periode = pd.Period(date, freq="M")
    if periode not in tableau.index:
        raise KeyError(f"Pas de donnees Euribor pour {periode}.")

    courbe_complete = methode(tableau, maturite_max=12)
    return courbe_complete.loc[periode, list(range(1, nb_mois + 1))].tolist()

