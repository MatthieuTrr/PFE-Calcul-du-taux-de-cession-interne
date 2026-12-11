"""Construction de la courbe zéro-coupon et de la courbe forward à partir des swaps OIS EONIA.

Étapes :
1. cotations : dernière valeur disponible de chaque maturité, filtrage des cotations aberrantes ;
2. échéancier de chaque swap (date spot T+2, calendrier TARGET, convention « modified following ») ;
3. bootstrap des facteurs d'actualisation P(0, T) maturité par maturité ;
4. interpolation de ln P(t) (log-linéaire ou spline cubique) ;
5. taux zéro-coupon et taux forward (instantanés ou sur une période).

Conventions (swaps OIS EUR) :
- jambe fixe en ACT/360, contre EONIA capitalisé ;
- maturité <= 1 an : un seul flux à l'échéance ;
- maturité > 1 an : flux annuels, échéancier construit à rebours depuis l'échéance
  (première période courte, « stub » en tête) ;
- axe des temps des courbes : années ACT/365 depuis la date d'évaluation.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
from scipy.interpolate import CubicSpline

# ---------------------------------------------------------------------------
# Calendrier TARGET et dates
# ---------------------------------------------------------------------------


def paques(annee):
    """Date du dimanche de Pâques (algorithme grégorien anonyme)."""
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mois = (h + l - 7 * m + 114) // 31
    jour = (h + l - 7 * m + 114) % 31 + 1
    return date(annee, mois, jour)


def est_ouvre(jour):
    """Jour ouvré TARGET : ni week-end, ni 1/1, Vendredi saint, lundi de Pâques, 1/5, 25/12, 26/12."""
    if jour.weekday() >= 5:
        return False
    if (jour.month, jour.day) in {(1, 1), (5, 1), (12, 25), (12, 26)}:
        return False
    p = paques(jour.year)
    return jour not in {p - timedelta(days=2), p + timedelta(days=1)}


def ajuster(jour):
    """Convention « modified following » : jour ouvré suivant, sauf changement de mois."""
    suivant = jour
    while not est_ouvre(suivant):
        suivant += timedelta(days=1)
    if suivant.month == jour.month:
        return suivant
    precedent = jour
    while not est_ouvre(precedent):
        precedent -= timedelta(days=1)
    return precedent


def ajouter_jours_ouvres(jour, n):
    while n > 0:
        jour += timedelta(days=1)
        if est_ouvre(jour):
            n -= 1
    return jour


def ajouter_mois(jour, n):
    """Ajoute n mois (non ajusté), en ramenant au dernier jour du mois si besoin."""
    m = jour.month - 1 + n
    annee, mois = jour.year + m // 12, m % 12 + 1
    dernier = (date(annee + mois // 12, mois % 12 + 1, 1) - timedelta(days=1)).day
    return date(annee, mois, min(jour.day, dernier))


def act360(d1, d2):
    return (d2 - d1).days / 360


def act365(d1, d2):
    return (d2 - d1).days / 365


def echeancier_ois(spot, mois):
    """Dates de paiement (ajustées) de la jambe fixe d'un swap OIS de maturité `mois` mois.

    <= 12 mois : un seul paiement. Au-delà : paiements annuels générés à rebours depuis l'échéance.
    """
    if mois <= 12:
        return [ajuster(ajouter_mois(spot, mois))]
    dates = []
    k = mois
    while k > 0:
        dates.append(ajuster(ajouter_mois(spot, k)))
        k -= 12
    return sorted(dates)


# ---------------------------------------------------------------------------
# Cotations
# ---------------------------------------------------------------------------


def cotations_aberrantes(tableau, date_eval=None, seuil_pb=1.5):
    """Maturités dont la variation du jour s'écarte de celle de ses voisines de plus de `seuil_pb`.

    Pour chaque maturité intérieure : résidu = Δ(maturité) - moyenne(Δ voisine gauche, Δ voisine droite).
    Un tick erroné isolé donne un résidu fort sur sa seule maturité.
    """
    date_eval = tableau.index.max() if date_eval is None else pd.Timestamp(date_eval)
    historique = tableau.loc[:date_eval].ffill()
    variation = (historique.iloc[-1] - historique.iloc[-2]).values * 100
    residus = pd.Series(np.nan, index=tableau.columns)
    residus.iloc[1:-1] = variation[1:-1] - (variation[:-2] + variation[2:]) / 2
    return residus[residus.abs() > seuil_pb]


# ---------------------------------------------------------------------------
# Interpolation de ln P(t)
# ---------------------------------------------------------------------------


class InterpolateurLnP:
    """Interpolation de y(t) = -ln P(0, t) sur des piliers (t_i, y_i), avec (0, 0) en tête.

    methode = "loglin" : y linéaire par morceaux -> forwards instantanés constants par morceaux ;
    methode = "spline" : spline cubique naturelle sur y -> forwards instantanés continus.
    Au-delà du dernier pilier, le forward instantané est prolongé constant.
    """

    def __init__(self, t, y, methode="loglin"):
        self.t = np.concatenate(([0.0], np.asarray(t, dtype=float)))
        self.y = np.concatenate(([0.0], np.asarray(y, dtype=float)))
        self.methode = methode
        if methode == "spline":
            self._spline = CubicSpline(self.t, self.y, bc_type="natural")
        elif methode != "loglin":
            raise ValueError(f"methode = {methode} : attendu 'loglin' ou 'spline'.")
        self._f_fin = self._derivee_interieure(self.t[-1])

    def _valeur_interieure(self, t):
        if self.methode == "spline":
            return self._spline(t)
        return np.interp(t, self.t, self.y)

    def _derivee_interieure(self, t):
        if self.methode == "spline":
            return self._spline(t, 1)
        # pente du segment contenant t (segment de gauche aux piliers)
        i = np.clip(np.searchsorted(self.t, t, side="left"), 1, len(self.t) - 1)
        return (self.y[i] - self.y[i - 1]) / (self.t[i] - self.t[i - 1])

    def y_de(self, t):
        t = np.asarray(t, dtype=float)
        t_fin, y_fin = self.t[-1], self.y[-1]
        interieur = self._valeur_interieure(np.clip(t, 0.0, t_fin))
        return np.where(t > t_fin, y_fin + self._f_fin * (t - t_fin), interieur)

    def derivee(self, t):
        t = np.asarray(t, dtype=float)
        interieur = self._derivee_interieure(np.clip(t, 1e-12, self.t[-1]))
        return np.where(t > self.t[-1], self._f_fin, interieur)


# ---------------------------------------------------------------------------
# Courbe zéro-coupon
# ---------------------------------------------------------------------------


class CourbeZC:
    """Courbe zéro-coupon bootstrapée à partir de taux de swaps OIS (en %).

    Paramètres
    ----------
    date_eval : date d'évaluation (date des cotations).
    cotations : Series index = maturité en mois, valeurs = taux de swap en %.
    methode   : interpolation de ln P, "loglin" ou "spline".
    jours_spot : décalage de la date de départ des swaps (2 jours ouvrés en EUR).
    """

    def __init__(self, date_eval, cotations, methode="loglin", jours_spot=2):
        self.date_eval = pd.Timestamp(date_eval).date()
        self.spot = ajouter_jours_ouvres(self.date_eval, jours_spot)
        self.cotations = cotations.sort_index().astype(float)
        self.methode = methode
        self._bootstrap()

    # -- bootstrap ----------------------------------------------------------

    def _bootstrap(self):
        """Calcule P(spot, T_n) pilier par pilier, puis P(0, T_n) = P(0, spot) P(spot, T_n).

        Swap au pair : S * somme(tau_i P_i) = 1 - P_n, d'où
            P_n = (1 - S * somme_{i<n}(tau_i P_i)) / (1 + S * tau_n).
        Les P_i intermédiaires sont lus sur la courbe déjà construite (piliers précédents).
        """
        # du jour d'évaluation à la date spot : on capitalise au taux OIS le plus court
        taux_court = self.cotations.iloc[0] / 100
        self.p_spot = 1.0 / (1.0 + taux_court * act360(self.date_eval, self.spot))

        dates_piliers, p_piliers = [], []
        for mois, taux in self.cotations.items():
            s = taux / 100
            paiements = echeancier_ois(self.spot, int(mois))
            debuts = [self.spot] + paiements[:-1]
            taus = [act360(d1, d2) for d1, d2 in zip(debuts, paiements)]

            somme = 0.0
            if len(paiements) > 1:
                interp = self._interpolateur_spot(dates_piliers, p_piliers)
                for d, tau in zip(paiements[:-1], taus[:-1]):
                    somme += tau * np.exp(-interp.y_de(act365(self.spot, d)))
            p_n = (1.0 - s * somme) / (1.0 + s * taus[-1])

            dates_piliers.append(paiements[-1])
            p_piliers.append(p_n)

        self.dates_piliers = dates_piliers
        self.p_spot_piliers = np.array(p_piliers)
        self.t_piliers = np.array([act365(self.date_eval, d) for d in dates_piliers])
        self.p_piliers = self.p_spot * self.p_spot_piliers

        # courbe finale ancrée à la date d'évaluation
        t_spot = act365(self.date_eval, self.spot)
        t = np.concatenate(([t_spot], self.t_piliers))
        y = -np.log(np.concatenate(([self.p_spot], self.p_piliers)))
        self._interp = InterpolateurLnP(t, y, self.methode)

    def _interpolateur_spot(self, dates, p):
        """Interpolateur provisoire (log-linéaire) sur les piliers déjà bootstrapés, ancré au spot."""
        t = [act365(self.spot, d) for d in dates]
        return InterpolateurLnP(t, -np.log(p), "loglin")

    # -- grandeurs de la courbe ---------------------------------------------

    def _t(self, t):
        """Accepte des durées en années (float) ou des dates."""
        if isinstance(t, (date, pd.Timestamp, np.datetime64)):
            return act365(self.date_eval, pd.Timestamp(t).date())
        if isinstance(t, (list, tuple, np.ndarray, pd.Index, pd.Series)) and len(t) and \
                isinstance(np.asarray(t).flat[0], (date, pd.Timestamp, np.datetime64)):
            return np.array([act365(self.date_eval, pd.Timestamp(x).date()) for x in t])
        return np.asarray(t, dtype=float)

    def facteur(self, t):
        """Facteur d'actualisation P(0, t)."""
        return np.exp(-self._interp.y_de(self._t(t)))

    def taux_zc(self, t, composition="continu"):
        """Taux zéro-coupon en % (base ACT/365) : "continu", "annuel" (actuariel) ou "simple"."""
        t = np.maximum(self._t(t), 1e-10)
        p = self.facteur(t)
        if composition == "continu":
            return -np.log(p) / t * 100
        if composition == "annuel":
            return (p ** (-1.0 / t) - 1.0) * 100
        if composition == "simple":
            return (1.0 / p - 1.0) / t * 100
        raise ValueError(f"composition = {composition} inconnue.")

    def forward_instantane(self, t):
        """Taux forward instantané f(0, t) = -d ln P / dt, en % (continu, ACT/365)."""
        return self._interp.derivee(self._t(t)) * 100

    def forward(self, t1, t2):
        """Taux forward simple (en %, ACT/365) entre t1 et t2 (années) : (P1/P2 - 1) / (t2 - t1)."""
        t1, t2 = self._t(t1), self._t(t2)
        return (self.facteur(t1) / self.facteur(t2) - 1.0) / (t2 - t1) * 100

    def forward_monetaire(self, d1, d2):
        """Taux forward simple (en %, ACT/360) entre deux dates, convention marché monétaire EUR."""
        p1, p2 = self.facteur(d1), self.facteur(d2)
        return (p1 / p2 - 1.0) / act360(pd.Timestamp(d1).date(), pd.Timestamp(d2).date()) * 100

    def taux_swap(self, mois):
        """Taux de swap OIS au pair (en %) recalculé sur la courbe : sert de contrôle du bootstrap."""
        paiements = echeancier_ois(self.spot, int(mois))
        debuts = [self.spot] + paiements[:-1]
        taus = np.array([act360(d1, d2) for d1, d2 in zip(debuts, paiements)])
        p = self.facteur(paiements) / self.p_spot
        return (1.0 - p[-1]) / np.sum(taus * p) * 100

    # -- tableaux de synthèse -----------------------------------------------

    def piliers(self):
        """Tableau des piliers : cotation, date d'échéance, P(0, T) et taux zéro-coupon."""
        return pd.DataFrame({
            "mois": self.cotations.index,
            "taux_swap": self.cotations.values,
            "echeance": self.dates_piliers,
            "t": self.t_piliers,
            "facteur": self.p_piliers,
            "zc_continu": self.taux_zc(self.t_piliers),
            "zc_actuariel": self.taux_zc(self.t_piliers, "annuel"),
            "swap_recalcule": [self.taux_swap(m) for m in self.cotations.index],
        }).set_index("mois")

    def courbe_forward(self, pas_mois=1, horizon_mois=240):
        """Courbe des taux forward : forwards `pas_mois` mois successifs jusqu'à `horizon_mois`.

        Renvoie un DataFrame (dates de début/fin, forward monétaire ACT/360, forward instantané
        au début de la période, taux zéro-coupon de l'échéance).
        """
        debuts = [ajuster(ajouter_mois(self.spot, k)) if k else self.spot
                  for k in range(0, horizon_mois, pas_mois)]
        fins = [ajuster(ajouter_mois(self.spot, k + pas_mois)) for k in range(0, horizon_mois, pas_mois)]
        return pd.DataFrame({
            "debut": debuts,
            "fin": fins,
            "t_debut": self._t(debuts),
            "forward": [self.forward_monetaire(d1, d2) for d1, d2 in zip(debuts, fins)],
            "forward_instantane": self.forward_instantane(debuts),
            "zc_fin": self.taux_zc(fins),
        })

    def taux_simples_mensuels(self, nb_mois):
        """Taux simples (en %) des maturités 1..nb_mois mois, au format attendu par src.tci.

        r_m = (1 / P(m/12) - 1) / (m/12) : tci.taux_forwards retrouve exactement les forwards 1 mois.
        """
        t = np.arange(1, nb_mois + 1) / 12
        return list((1.0 / self.facteur(t) - 1.0) / t * 100)


def construire_courbe_ois(tableau, date_eval=None, methode="loglin", exclure="auto", seuil_pb=1.5):
    """Courbe zéro-coupon la plus récente possible à partir de l'historique Bloomberg.

    date_eval : par défaut la dernière date de l'historique. Pour chaque maturité on prend la
                dernière cotation disponible à cette date.
    exclure   : "auto" (cotations aberrantes détectées), une liste de maturités en mois, ou None.
    Renvoie (courbe, infos) où infos contient les cotations utilisées et les maturités exclues.
    """
    from src.donnees import dernieres_cotations

    date_eval = tableau.index.max() if date_eval is None else pd.Timestamp(date_eval)
    cotations = dernieres_cotations(tableau, date_eval)

    if exclure == "auto":
        exclues = list(cotations_aberrantes(tableau, date_eval, seuil_pb).index)
    else:
        exclues = list(exclure or [])
    utilisees = cotations.drop(index=exclues, errors="ignore")

    courbe = CourbeZC(date_eval, utilisees["taux"], methode=methode)
    return courbe, {"cotations": cotations, "exclues": exclues}
