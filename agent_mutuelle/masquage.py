"""Masquage avant tout appel à un modèle externe.

Le texte n'est pas nettoyé de ce qui paraît sensible (un nom inattendu passerait) : seul ce qui est connu comme inoffensif
est gardé, c'est-à-dire les montants, les dates de soins ou de virement et les mots de structure d'un décompte. Tout
le reste (noms, numéros de Sécu et d'adhérent, IBAN, adresses, nature des soins) devient « [masqué] ».
"""
import re

from agent_mutuelle.lecture import normaliser
from agent_mutuelle.montants import dates, maintenant, montants

MOTS = frozenset("""
date dates soin soins nature acte actes libelle designation prestation prestations beneficiaire depense depenses
depensee frais reel reels engage engages montant montants base taux remboursement remboursements rembourse rembourses
securite sociale secu ss ro rc br brss regime obligatoire complementaire mutuelle part reste charge total totaux sous
general virement virements vire vires reglement reglements regle regles versement versements verse verses paiement
paiements paye payes tiers payant tp professionnel destinataire autre autres organisme organismes decompte decomptes
releve periode compte banque bancaire euros euro eur wtw notre votre a au aux de des du d le la les l et en par sur pour
oui non x assurance maladie cpam caisse primaire ameli mensuel participation participations forfaitaire forfaitaires
franchise franchises retenue retenues
""".split())
MASQUE = "[masqué]"
_ANNEES_MAX = 3        # une date plus ancienne peut être une date de naissance


def _jeton(brut, chiffres):
    if re.fullmatch(r"\d{1,3}(?:[.,]\d+)?%|[€%:()|/–-]+", brut):
        return brut if chiffres else re.sub(r"\d", "0", brut)
    mots = re.findall(r"[^\W\d_]+", brut)
    connu = mots and not re.search(r"\d", brut) and all(normaliser(m) in MOTS for m in mots)
    return brut if connu else MASQUE


def masquer_ligne(ligne, chiffres=True):
    """chiffres=False : montants et dates sont remplacés par des zéros (diagnostic à montrer à quelqu'un)."""
    limite = maintenant().year - _ANNEES_MAX
    gardes = [(d, f) for _, d, f in montants(ligne)]
    # Une date seule (naissance, adhésion) n'est gardée que si la ligne parle d'argent
    if gardes or re.search(r"virement|vire|reglement|paiement|versement", normaliser(ligne)):
        gardes += [(d, f) for jour, d, f in dates(ligne) if int(jour[:4]) >= limite]
    sortie, position = [], 0
    for debut, fin in sorted(gardes) + [(len(ligne), len(ligne))]:
        for m in re.finditer(r"\s+|\S+", ligne[position:debut]):
            morceau = m.group(0)
            sortie.append(("  " if len(morceau) > 1 else " ") if morceau.isspace() else _jeton(morceau, chiffres))
        brut = ligne[debut:fin]
        sortie.append(brut if chiffres else re.sub(r"\d", "0", brut))
        position = fin
    texte = "".join(sortie)
    return re.sub(re.escape(MASQUE) + r"(?: ?" + re.escape(MASQUE) + ")+", MASQUE, texte).strip()


def masquer(lignes, chiffres=True):
    """Lignes numérotées à partir de 1 ; celles qui ne contiennent plus rien d'utile sont omises."""
    sortie = []
    for n, ligne in enumerate(lignes, 1):
        propre = masquer_ligne(ligne, chiffres)
        if propre.replace(MASQUE, "").strip():
            sortie.append(f"{n}: {propre}")
    return "\n".join(sortie)
