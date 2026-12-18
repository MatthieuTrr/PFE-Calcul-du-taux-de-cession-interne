from pathlib import Path

import numpy as np
import pandas as pd

from src.courbe_zc import CourbeZC, act360, ajouter_mois, ajuster

BLOOMBERG_DATA="Bloomberg_Histo4Y_SwapOIS_au14112013.xlsx"
BLOOMBERG_FILE="data/bloomberg"
TICKER_TO_MATURITY8_DICT={"A":1/12,"B":2/12,"C":3/12,"D":4/12,"E":5/12,"F":6/12,"G":7/12,"H":8/12,"I":9/12,"J":10/12,"K":11/12}
def ticker_to_maturity(ticker):
    """
    ticker: chaîne caractère, ticker Bloomberg du swap.
    Renvoie la maturité du swap en années.
    """
    ticker=ticker.removeprefix("EUSWE")
    ticker=ticker.removesuffix(" Curncy")
    maturity=0
    # Récupère le nb d'années ("1", "20", ...)
    annees=""
    while ticker and ticker[0].isdigit():
        annees+=ticker[0]
        ticker=ticker[1:]
    if annees:
        maturity+=int(annees)
    # Ajoute les mois ("A" = 1 mois, ..., "K" = 11 mois)
    if ticker:
        if ticker not in TICKER_TO_MATURITY8_DICT:
            raise ValueError(f"Ticker non reconnu : EUSWE{annees}{ticker}")
        maturity+=TICKER_TO_MATURITY8_DICT[ticker]
    if maturity==0:
        raise ValueError("Ticker sans maturité")
    return maturity

def charger_taux_ois(chemin, date):
    """
    Renvoie un dictionnaire {maturité en années: taux en %} des swaps OIS
    annuels (1 à 20 ans), cotés à la date donnée.
    """
    brut = pd.read_excel(chemin, header=None)
    date = pd.Timestamp(date)
    taux = {}

    for c in range(0, brut.shape[1], 2):     # une paire de colonnes par swap
        ticker = brut.iloc[0, c]             # ligne 0 : le nom du swap
        maturite = ticker_to_maturity(ticker)

        if maturite !=int(maturite):
            continue

        dates = brut.iloc[2:, c] # colonne des dates 
        valeurs = brut.iloc[2:, c + 1]  # colonne des taux

        # trouver la ligne où dates == date, et mettre la valeur dans taux[maturite]
        for i in range(len(dates)):
            if dates.iloc[i]==date:
                taux[maturite]=valeurs.iloc[i]

    return taux

def discount_factors(taux):
    """
    taux : dictionnaire {maturité en années: taux de swap en %}
    Renvoie un dictionnaire {maturité: P(maturité)}.
    """
    DF={}
    somme=0
    for n in sorted(taux):
        r=taux[n]/100
        DF[n]=(1-r*somme)/(1+r)
        somme+=DF[n]
    return DF

def taux_fixe_swap(DF,n):
    """
    DF : dictionnaire {maturité: P(maturité)}
    n : maturité du swap en années
    Renvoie le taux fixe du swap de maturité n.
    """
    jambe_variable=1-DF[n]
    annuite=sum(DF[i] for i in range(1,n+1))
    return jambe_variable/annuite*100

def nominaux_lineaires(N, n):
    """Encours en début de chaque année d'un crédit de N remboursé linéairement sur n ans."""
    return [ N-k*N/n for k in range(n)]

def taux_fixe_swap_amortissable(DF, nominaux):
    """TCI (en %) : taux fixe du swap dont le nominal suit les encours."""
    DF = {0: 1, **DF}                  # on ajoute DF(0) = 1 : 1 € aujourd'hui vaut 1 €
    jambe_variable = 0
    annuite = 0
    for i in range(1, len(nominaux) + 1):
        N_i = nominaux[i-1]                      # attention : la liste commence à l'indice 0
        jambe_variable += N_i*(DF[i-1]-DF[i])
        annuite += N_i*DF[i]
    return jambe_variable/annuite*100