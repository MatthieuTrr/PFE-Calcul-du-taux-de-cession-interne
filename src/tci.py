def profil_credit(echeancier):
    """Encours du crédit en début de chaque mois, à partir de l'échéancier de credit_lineaire."""
    return [ligne["crd_debut"] for ligne in echeancier]


def profil_depot_in_fine(montant, nb_mois):
    """Encours d'un dépôt à terme remboursé en une seule fois à l'échéance."""
    return [montant] * nb_mois


def profil_depot_lineaire(montant, nb_mois):
    """Encours d'un dépôt qui s'écoule linéairement sur nb_mois."""
    return [montant * (nb_mois - k) / nb_mois for k in range(nb_mois)]


def tombees(encours):
    """Montant qui sort du bilan à la fin de chaque mois (strates horizontales)."""
    suivant = encours[1:] + [0.0]
    return [e - s for e, s in zip(encours, suivant)]


def taux_forwards(courbe):
    """Taux forward 1 mois (en %) implicites dans une courbe de taux simples mensuels."""
    facteurs = [1.0] + [1 / (1 + r / 100 * m / 12) for m, r in enumerate(courbe, start=1)]
    return [(facteurs[m - 1] / facteurs[m] - 1) * 12 * 100 for m in range(1, len(facteurs))]


def tci_horizontal(encours, courbe):
    """TCI par strates horizontales : chaque tombée est financée de 0 à sa date de sortie au taux spot."""
    if len(courbe) < len(encours):
        raise ValueError(f"La courbe contient {len(courbe)} taux, il en faut {len(encours)}.")

    cout = sum(t * courbe[m - 1] / 100 * m / 12 for m, t in enumerate(tombees(encours), start=1))
    encours_temps = sum(e / 12 for e in encours)
    return cout / encours_temps * 100, cout


def tci_vertical(encours, courbe):
    """TCI par strates verticales : l'encours de chaque mois est financé sur ce mois au taux forward."""
    if len(courbe) < len(encours):
        raise ValueError(f"La courbe contient {len(courbe)} taux, il en faut {len(encours)}.")

    forwards = taux_forwards(courbe[:len(encours)])
    cout = sum(e * f / 100 / 12 for e, f in zip(encours, forwards))
    encours_temps = sum(e / 12 for e in encours)
    return cout / encours_temps * 100, cout


def marge(tci, taux_client, sens):
    """Marge de l'agence en % : taux client - TCI pour un crédit, TCI - taux client pour un dépôt."""
    if sens == "credit":
        return taux_client - tci
    if sens == "depot":
        return tci - taux_client
    raise ValueError(f"sens = {sens} : attendu 'credit' ou 'depot'.")
