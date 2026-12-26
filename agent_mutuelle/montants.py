"""Montants (en centimes, jamais en nombres à virgule), dates et mois : lecture et affichage."""
import datetime as dt
import re
from zoneinfo import ZoneInfo

from agent_mutuelle.erreurs import ErreurMutuelle

PARIS = ZoneInfo("Europe/Paris")
JOUR_CAMPAGNE = 5     # la campagne d'un mois va du 5 au 4 du mois suivant
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
        "décembre")

DATE = re.compile(r"(?<![\d/.,-])(\d{2})([/.-])(\d{2})\2(\d{4}|\d{2})(?![\d/-])")
# « 1 234,56 », « 1.234,56 », « 25,00 », « 25.00 », « -3,50 » ; jamais un pourcentage
MONTANT = re.compile(r"(?<![\d.,/])(-\s?)?(\d{1,3}(?:[ .]\d{3})+,\d{2}|\d+[.,]\d{2})(?![\d/]|[.,]\d)(?!\s?%)")

_IBAN = re.compile(r"\bFR\d{2}(?: ?[A-Z0-9]{4}){5} ?[A-Z0-9]{3}\b")


def maintenant():
    return dt.datetime.now(PARIS)


def centimes(texte):
    """« 1 234,56 € » -> 123456 ; None si ce n'est pas un montant."""
    m = MONTANT.fullmatch(re.sub(r"[\u00a0\u202f]", " ", str(texte or "")).replace("€", "").strip())
    return _centimes(m) if m else None


def _centimes(m):
    chiffres = int(re.sub(r"\D", "", m.group(2)))
    return -chiffres if m.group(1) else chiffres


def montants(ligne):
    """[(centimes, début, fin)] des montants d'une ligne. Dates et IBAN sont écartés avant."""
    for motif in (DATE, _IBAN):
        ligne = motif.sub(lambda m: "_" * len(m.group(0)), ligne)
    return [(_centimes(m), m.start(), m.end()) for m in MONTANT.finditer(ligne)]


def dates(ligne):
    """[(« AAAA-MM-JJ », début, fin)] des dates valides d'une ligne."""
    sortie = []
    for m in DATE.finditer(ligne):
        annee = int(m.group(4)) + (2000 if len(m.group(4)) == 2 else 0)
        try:
            sortie.append((dt.date(annee, int(m.group(3)), int(m.group(1))).isoformat(), m.start(), m.end()))
        except ValueError:
            continue
    return sortie


def euros(valeur):
    """123456 -> « 1 234,56 € »."""
    if valeur is None:
        return "montant illisible"
    entier, cents = divmod(abs(int(valeur)), 100)
    return ("-" if valeur < 0 else "") + f"{entier:,}".replace(",", " ") + f",{cents:02d} €"


def date_fr(iso):
    """« 2026-11-03 » -> « 03/11/2026 »."""
    if not iso:
        return "date illisible"
    annee, mois, jour = iso.split("-")
    return f"{jour}/{mois}/{annee}"


def mois_fr(mois):
    """« 2026-11 » -> « novembre 2026 »."""
    annee, numero = mois.split("-")
    return f"{MOIS[int(numero) - 1]} {annee}"


def mois_courant(jour=None):
    """Mois de la campagne en cours : avant le 5, c'est encore celle du mois précédent."""
    jour = jour or maintenant().date()
    if jour.day < JOUR_CAMPAGNE:
        jour = jour.replace(day=1) - dt.timedelta(days=1)
    return jour.strftime("%Y-%m")


def mois_valide(mois):
    """Mois demandé (« AAAA-MM ») ou, s'il est vide, celui de la campagne en cours."""
    mois = str(mois or "").strip()
    if not mois:
        return mois_courant()
    if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", mois):
        raise ErreurMutuelle("Mois illisible : format attendu AAAA-MM (ex. 2026-12).")
    return mois


def jour_valide(jour):
    """Date du jour, ou celle fournie (date ou « AAAA-MM-JJ »)."""
    if jour is None:
        return maintenant().date()
    if isinstance(jour, dt.datetime):
        return jour.date()
    if isinstance(jour, dt.date):
        return jour
    try:
        return dt.date.fromisoformat(str(jour))
    except ValueError:
        raise ErreurMutuelle("Date illisible : format attendu AAAA-MM-JJ.") from None
