"""Lecture d'un décompte, en local et sans modèle : tableau des actes, virements, totaux, et contrôles.

Aucune présentation n'est supposée : les colonnes sont reconnues à leurs intitulés, puis chaque ligne est vérifiée par
le calcul (dépense = Sécu + mutuelle + autre organisme + reste à charge). Une valeur absente ou douteuse reste vide et
donne un « doute » ; elle n'est jamais devinée. Les doutes sont destinés à l'agent chef : dates et montants seulement.

Résultat : {"actes": [...], "virements": [{"date", "montant"}], "totaux": [{"ecarts": {...}}], "doutes": [textes]}.
Acte : {"date", "beneficiaire", "type", "depense", "secu", "mutuelle", "autre", "reste", "tiers_payant", "virement",
"doutes"} ; montants en centimes, None si illisibles ; "virement" : {"date", "montant"} une fois rattaché.
"""
import re
import unicodedata
from collections import namedtuple

from agent_mutuelle.montants import date_fr, dates, euros, montants

PARTS = ("secu", "mutuelle", "autre")
NUMERIQUES = ("depense", "base", "taux", *PARTS, "reste")
TOTALISEES = ("depense", *PARTS, "reste")
NOMS = {"depense": "dépense", "secu": "part Sécu", "mutuelle": "part mutuelle", "autre": "autre organisme",
        "reste": "reste à charge"}

# Intitulés de colonnes, sans accent : la première règle qui correspond l'emporte.
COLONNES = tuple((nom, re.compile(motif)) for nom, motif in (
    ("tiers_payant", r"tiers.?payant|\bt\.?p\.?\b"),
    ("reste", r"reste|\brac\b"),
    ("taux", r"\btaux\b|%"),
    ("date_virement", r"date.*(virement|paiement|reglement|rembours)|(vire|paye|regle) le"),
    ("destinataire", r"destinataire|(regle|paye|verse) a\b"),
    ("base", r"(?<!regime de )\bbase\b(?! obligatoire)|\bbrs?s?\b|tarif"),
    ("autre", r"\bautres?\b"),
    ("secu", r"secu|\bss\b|\bs\.s\.|obligatoire|\br\.?o\.?\b|regime (de base|general)|\bcpam\b|\bamo\b|assurance maladie"),
    ("mutuelle", r"mutuelle|complementaire|\br\.?c\.?\b|\bamc\b|\bwtw\b|gras savoye|\bnotre\b|\bnos\b|verse|"
                 r"\bremb"),
    ("depense", r"depense|frais|honoraires|engage|facture|montant.*(paye|soins|acte)"),
    ("date", r"\bdates?\b"),
    ("beneficiaire", r"beneficiaire|assure|prenom|patient"),
    ("acte", r"nature|\bactes?\b|libelle|prestation|designation|soins?\b"),
))
TIERS = re.compile(r"tiers.?payant|\bt\.?p\.?\b|professionnel|pharmacie|etablissement (de sante|hospitalier)|"
                   r"praticien|\btiers\b")
VIREMENT = re.compile(r"\bvirement|\bvire[es]?\b|\breglement|\bversement|\bverse[es]?\b|\bpaiement")
MENTION_TIERS = re.compile(r"(?<!hors )(?<!non )(?<!sans )(tiers.?payant|\btp\b)")
TOTAL_VIRE = re.compile(r"\bvirement|\bvire[es]?\b")
TOTAL = re.compile(r"^\W*(sous.?|montant )?tota(l|ux)\b")
BENEFICIAIRE = re.compile(r"^\s*(?:beneficiaire|assure|patient)(?:\(e\)|e)?(?: des soins)?\s*:\s*(\S.*)$")


def normaliser(texte):
    """Minuscules sans accent, même longueur que l'original (les positions restent valables)."""
    return "".join((unicodedata.normalize("NFD", c)[0].lower() or c)[:1] for c in str(texte))


def cellules(ligne):
    """[(texte, début, fin)] : morceaux séparés par au moins deux espaces."""
    return [(m.group(0), m.start(), m.end()) for m in re.finditer(r"\S+(?: \S+)*", ligne)]


def _ecart(a, b):
    """Distance entre deux intervalles (négative s'ils se chevauchent)."""
    return max(a[0], b[0]) - min(a[1], b[1])


def _juste(ligne):
    """La ligne complète s'additionne-t-elle ? (Vrai si le PDF n'a pas de colonne « reste » pour le vérifier.)"""
    v = {n: m[0] for n, m in ligne.items()}
    return "reste" not in v or v["depense"] == sum(v.get(n, 0) for n in PARTS) + v["reste"]


# Ce qui distingue un tableau d'un autre : intitulés, colonnes sans lesquelles il n'est pas reconnu, colonnes de montants
# et contrôle d'une ligne complète. Le relevé Ameli a le sien (ameli.py).
Tableau = namedtuple("Tableau", "colonnes requises numeriques juste")
WTW = Tableau(COLONNES, frozenset({"depense", "secu", "mutuelle"}), NUMERIQUES, _juste)


# ---------- en-tête ----------
def _type_colonne(intitule, colonnes=COLONNES):
    return next((nom for nom, motif in colonnes if motif.search(intitule)), None)


def _sans_valeur(ligne):
    """Ligne qui peut faire partie d'un en-tête : ni montant, ni date, ni « Bénéficiaire : … »."""
    return not (montants(ligne) or dates(ligne) or BENEFICIAIRE.match(normaliser(ligne)))


def _colonnes(bloc, tableau):
    """Colonnes [(nom, début, fin)] d'un en-tête de une à trois lignes, ou None si ce n'en est pas un."""
    rangees = [cellules(normaliser(ligne)) for ligne in bloc]
    principale = max(rangees, key=len)
    cols = [[[], debut, fin] for _, debut, fin in principale]
    fixes = [(c[1], c[2]) for c in cols]
    for rangee in rangees:
        for texte, debut, fin in rangee:
            touchees = [c for c, f in zip(cols, fixes) if _ecart((debut, fin), f) < 0]
            if not touchees:
                cols.append([[], debut, fin])
                fixes.append((debut, fin))
                touchees = [cols[-1]]
            for c in touchees:
                c[0].append(texte)
                if len(touchees) == 1:
                    c[1], c[2] = min(c[1], debut), max(c[2], fin)
    trouvees = sorted(((_type_colonne(" ".join(t), tableau.colonnes), d, f) for t, d, f in cols), key=lambda c: c[1])
    noms = [n for n, _, _ in trouvees if n]
    if not tableau.requises <= set(noms):
        return None                 # une part manque : intitulé mal lu, les montants seraient mal attribués
    if any(noms.count(n) > 1 for n in tableau.numeriques):
        return None                 # deux colonnes de même sens : ambigu, donc non reconnu
    return [c for c in trouvees if c[0]]


def en_tete(lignes, i, tableau=WTW):
    """(colonnes, ligne qui suit) du meilleur en-tête trouvé dans les lignes sans valeur qui commencent à la ligne i :
    celui qui donne le plus de colonnes, puis le plus court (un titre placé au-dessus n'en fait pas partie)."""
    fin = i
    while fin < min(len(lignes), i + 6) and _sans_valeur(lignes[fin]):
        fin += 1
    essais = []
    for debut in range(i, fin):
        for taille in range(1, min(3, fin - debut) + 1):
            cols = _colonnes(lignes[debut:debut + taille], tableau)
            if cols:
                essais.append((len(cols), -taille, debut, cols))
    if not essais:
        return None, i
    _, taille, debut, cols = max(essais, key=lambda e: e[:3])
    return cols, debut - taille


# ---------- lignes ----------
def _colonnes_servies(noms, rangees):
    """Colonnes de montants d'une ligne complète ; None si une ligne contient plus de montants que d'intitulés
    reconnus (un intitulé mal lu décalerait tout). rangees : lignes du tableau (voir _repartir_tableaux)."""
    plus = max(len(r[1]) for r in rangees)
    sans_taux = tuple(n for n in noms if n != "taux")
    if "taux" in noms and plus == len(noms) and not any(r[3] for r in rangees):
        return noms                                    # taux écrit « 70,00 », sans « % »
    return sans_taux if plus <= len(sans_taux) else None


def _repartir(trouves, noms, reperes):
    """{colonne: centimes} ; {} si un montant ne peut pas être attribué sans hésiter.

    Ligne complète : l'ordre suffit. Quand des cases sont vides, les intitulés ne suffisent pas (ils débordent souvent
    sur la colonne voisine) : chaque montant doit être aligné, à gauche, à droite ou au centre, sur la même colonne d'une
    ligne complète et juste du même tableau."""
    if len(trouves) == len(noms):
        return dict(zip(noms, (m[0] for m in trouves)))
    for repere in reperes:
        sortie = {}
        for valeur, debut, fin in trouves:
            ecarts = sorted((min(abs(debut - d), abs(fin - f), abs((debut + fin) - (d + f)) / 2), nom)
                            for nom, (_, d, f) in repere.items())
            if ecarts[0][0] > 1 or ecarts[0][1] in sortie or (len(ecarts) > 1 and ecarts[1][0] <= 3):
                break
            sortie[ecarts[0][1]] = valeur
        else:
            return sortie
    return {}


def _sous_leurs_intitules(trouves, noms, cols, numeriques):
    """Chaque montant est-il plus près de son intitulé que de tout autre ?"""
    places = {n: (d, f) for n, d, f in cols if n in numeriques}
    return all(min(places, key=lambda n: abs((debut + fin) - sum(places[n]))) == nom
               for nom, (_, debut, fin) in zip(noms, trouves))


def repartir_tableaux(en_suspens, tableau=WTW):
    """Montants par colonne de chaque ligne en suspens (cible, montants, colonnes, avec « % », infos ou None pour un
    total), tableau par tableau."""
    def noms_de(ligne):
        return tuple(c[0] for c in ligne[2] if c[0] in tableau.numeriques)

    tableaux = {}
    for ligne in en_suspens:
        tableaux.setdefault(noms_de(ligne), []).append(ligne)
    servies = {noms: _colonnes_servies(noms, rangees) for noms, rangees in tableaux.items()}
    reperes = {noms: [] for noms in tableaux}
    for noms, rangees in tableaux.items():
        sommes = tuple(n for n in noms if n in TOTALISEES)
        for _, trouves, cols, _, infos in rangees if servies[noms] else []:
            if len(trouves) == len(servies[noms]):
                repere = dict(zip(servies[noms], trouves))
            elif infos is None and "reste" in noms and len(trouves) == len(sommes):
                repere = dict(zip(sommes, trouves))    # total sans la base ni le taux, vérifié par le calcul
            else:
                continue
            if tableau.juste(repere):
                reperes[noms].append(repere)
    sortie = []
    for ligne in en_suspens:
        noms, trouves = noms_de(ligne), ligne[1]
        cols = servies[noms]
        if not cols or ("reste" not in noms and len(trouves) == len(cols)
                        and not _sous_leurs_intitules(trouves, cols, ligne[2], tableau.numeriques)):
            sortie.append({})       # sans « reste à charge », le calcul ne détecterait pas un décalage
        else:
            sortie.append(_repartir(trouves, cols, reperes[noms]))
    return sortie


def textes(ligne, cols):
    """{colonne de texte: contenu} une fois retirés dates, montants et pourcentages."""
    reste = list(ligne)
    for _, debut, fin in montants(ligne) + dates(ligne):
        reste[debut:fin] = " " * (fin - debut)
    propre = re.sub(r"\d+(?:[.,]\d+)?\s?%|€|(?<!\w)EUR(?!\w)", lambda m: " " * len(m.group(0)), "".join(reste))
    sortie = {}
    voisines = [c for c in cols if c[0] in ("acte", "beneficiaire", "tiers_payant", "destinataire")]
    for texte, debut, fin in cellules(propre):
        # une case de tiers payant ou de destinataire doit être sous son intitulé, pas seulement au plus près
        proches = [c for c in voisines if c[0] in ("acte", "beneficiaire") or _ecart((debut, fin), c[1:]) <= 1]
        if proches and re.search(r"\w", texte):
            nom = min(proches, key=lambda c: (_ecart((debut, fin), c[1:]), abs(debut - c[1])))[0]
            sortie[nom] = (sortie.get(nom, "") + " " + texte).strip()
    return sortie


def est_tiers_payant(ligne, cases):
    case = normaliser(cases.get("tiers_payant", "")).strip()
    if case in ("non", "n"):
        return False
    # Un autre texte de la case vient d'une colonne voisine : il ne dit rien du tiers payant
    return bool(case in ("oui", "o", "x") or TIERS.search(normaliser(cases.get("destinataire", "")))
                or MENTION_TIERS.search(normaliser(ligne)))


def nouvel_acte(valeurs, date, type_acte="", beneficiaire="", tiers_payant=False, colonnes=NUMERIQUES):
    """Acte contrôlé par le calcul. valeurs : montants lus ; colonnes : celles que le PDF contient."""
    acte = {"date": date, "beneficiaire": beneficiaire, "type": type_acte, "tiers_payant": tiers_payant,
            "virement": None, "doutes": [], **{n: valeurs.get(n) for n in TOTALISEES}}
    doutes = acte["doutes"]
    if not date:
        doutes.append("date illisible")
    if acte["depense"] is None:
        doutes.append("dépense illisible")
        return acte
    parts = sum(acte[n] or 0 for n in PARTS)
    if "reste" not in colonnes:
        manque = [n for n in PARTS if acte[n] is None and (n in colonnes or n != "autre")]
        if manque:
            doutes.append(f"{NOMS[manque[0]]} illisible")
            return acte
        acte["reste"] = acte["depense"] - parts        # calculé : le PDF ne le donne pas
        if acte["reste"] * acte["depense"] < 0:
            doutes.append("les remboursements dépassent la dépense")
    elif acte["reste"] is None and acte["depense"] == parts:
        acte["reste"] = 0
    if acte["reste"] is None:
        doutes.append("reste à charge illisible")
    elif acte["depense"] != parts + acte["reste"]:
        doutes.append("les montants ne s'additionnent pas")
    else:                                              # case vide et calcul juste : c'est bien zéro
        for n in PARTS:
            acte[n] = acte[n] or 0
    return acte


def _total_seul(ligne, trouves):
    """Total écrit hors du tableau : son intitulé doit dire sans ambiguïté de quoi il s'agit, sinon None."""
    intitule = re.sub(r"^\W*(sous.?|montant )?tota(l|ux)\b", "", normaliser(ligne))
    nom = _type_colonne(intitule) if re.search(r"[a-z]{2}", intitule) else None
    if nom == "mutuelle" and not re.search(r"mutuelle|complementaire|\brc\b|wtw|verse", intitule):
        return None                 # « Total remboursé » : Sécu comprise ou non ? Non interprété.
    return {nom: trouves[0][0]} if nom in TOTALISEES else None


def lire(lignes):
    """Lit les lignes d'un décompte (voir pdf.lignes)."""
    actes, virements, totaux, doutes = [], [], [], []
    cols, beneficiaire, i, a_moitie = None, "", 0, None
    en_suspens = []                     # lignes de tableau, réparties par colonne une fois tout le PDF lu
    while i < len(lignes):
        nouvelles, suite = en_tete(lignes, i)
        if nouvelles:
            cols, i = nouvelles, suite
            continue
        ligne = lignes[i]
        i += 1
        plate, trouves, jours = normaliser(ligne), montants(ligne), dates(ligne)
        groupe = BENEFICIAIRE.match(plate)
        if groupe and not trouves:
            beneficiaire = cellules(ligne[groupe.start(1):])[0][0]
            continue
        total_vire = TOTAL.search(plate) and len(trouves) == 1 and TOTAL_VIRE.search(plate)
        if total_vire and not jours and trouves[0][0] == sum(v["montant"] for v in virements if not v.get("tiers")):
            continue                                   # récapitulatif des virements déjà lus
        if TOTAL.search(plate) and trouves and not total_vire:
            total = {"valeurs": _total_seul(ligne, trouves) if len(trouves) == 1 else None, "rang": len(actes)}
            totaux.append(total)
            if len(trouves) > 1 and cols:
                en_suspens.append((total, trouves, cols, "%" in ligne, None))
            continue
        if VIREMENT.search(plate) and len(trouves) <= 1:
            if TIERS.search(plate):                    # payé au professionnel : rien n'arrive sur le compte
                if trouves:
                    virements.append({"date": jours[0][0] if jours else None, "montant": trouves[0][0], "tiers": True})
                continue
            montant, jour = (trouves[0][0] if trouves else None), (jours[0][0] if len(jours) == 1 else None)
            if a_moitie and i - a_moitie[2] <= 3:      # date et montant sur deux lignes voisines
                if montant is None and jour and a_moitie[1] is None:
                    montant = a_moitie[0]
                elif jour is None and montant is not None and a_moitie[0] is None:
                    jour = a_moitie[1]
            a_moitie = None
            if montant and jour:
                virements.append({"date": jour, "montant": montant})
            elif montant or jour:
                a_moitie = (montant, jour, i)
                if montant:
                    doutes.append(f"Virement de {euros(montant)} : date illisible.")
            if montant and jour:                       # le doute noté pour la première moitié est levé
                doutes[:] = [d for d in doutes if d != f"Virement de {euros(montant)} : date illisible."]
            continue
        if not cols or not trouves or (len(trouves) == 1 and not jours):
            continue
        if any(c[0] == "date_virement" for c in cols):
            cible = {c[0]: c for c in cols if c[0] in ("date", "date_virement")}
            par_colonne = {}
            for jour, debut, fin in jours:
                nom = min(cible, key=lambda n: abs((debut + fin) - (cible[n][1] + cible[n][2])))
                par_colonne.setdefault(nom, jour)
        else:
            par_colonne = {"date": jours[0][0]} if jours else {}
        cases = textes(ligne, cols)
        actes.append({})
        en_suspens.append((actes[-1], trouves, cols, "%" in ligne, {
            "date": par_colonne.get("date"), "type_acte": cases.get("acte", ""),
            "beneficiaire": cases.get("beneficiaire", "") or beneficiaire,
            "tiers_payant": est_tiers_payant(ligne, cases), "vire_le": par_colonne.get("date_virement")}))
    for (cible, _, cols, _, infos), valeurs in zip(en_suspens, repartir_tableaux(en_suspens)):
        if infos is None:
            cible["valeurs"] = {n: v for n, v in valeurs.items() if n in TOTALISEES}
        else:
            vire_le = infos.pop("vire_le")
            cible.update(nouvel_acte(valeurs, colonnes={c[0] for c in cols}, **infos), _vire_le=vire_le)
    if any(not t["valeurs"] for t in totaux):
        doutes.append("Un total du décompte n'a pas pu être interprété.")
        totaux = [t for t in totaux if t["valeurs"]]
    return controler(actes, virements, totaux, doutes)


# ---------- contrôles, communs à la lecture locale et à celle du modèle ----------
def decrire(acte):
    """Désignation d'un acte pour l'agent chef : date et montant, jamais le soin ni la personne."""
    return f"Dépense du {date_fr(acte['date'])} ({euros(acte['depense'])})"


def controler(actes, virements, totaux, doutes):
    """Rattache les virements, compare les totaux à ceux du PDF et rassemble les doutes."""
    doutes = list(doutes)
    for acte in actes:
        if acte["doutes"]:
            doutes.append(f"{decrire(acte)} : {', '.join(acte['doutes'])}.")
    virements = _rattacher(actes, virements, doutes)
    resultats = [_verifier_total(actes, totaux, k) for k in range(len(totaux))]
    if not totaux and actes:
        doutes.append("Aucun total lisible dans le PDF : les sommes calculées n'ont pas pu être comparées.")
    for acte in actes:
        acte.pop("_vire_le", None)
    return {"actes": actes, "virements": virements, "totaux": resultats, "doutes": doutes}


def _sommes(actes, noms):
    return {n: sum(a[n] or 0 for a in actes) for n in noms}


def _verifier_total(actes, totaux, k):
    """Écarts {colonne: (PDF, calculé)} d'un total, comparé à tout ce qui précède ou, pour un sous-total, aux seuls
    actes depuis le total précédent. Un total récapitulé en tête de document est comparé à l'ensemble des actes."""
    attendu, rang = totaux[k]["valeurs"], totaux[k]["rang"]
    precedent = max((t["rang"] for t in totaux[:k] if t["rang"] < rang), default=0)
    essais = [actes[:rang] if rang else actes, actes, actes[precedent:rang]]
    sommes = [_sommes(groupe, attendu) for groupe in essais]
    if attendu in sommes:
        return {"ecarts": {}}
    return {"ecarts": {n: [v, sommes[0][n]] for n, v in attendu.items() if v != sommes[0][n]}}


def _partager(attendus, virements):
    """Groupes d'actes qui se suivent, un par virement, dont les parts mutuelle s'additionnent exactement ; sinon None."""
    groupes, rang = [], 0
    for v in virements:
        somme, debut = 0, rang
        while rang < len(attendus) and (somme != v["montant"] or rang == debut):
            somme += attendus[rang]["mutuelle"]
            rang += 1
        if somme != v["montant"]:
            return None
        groupes.append(attendus[debut:rang])
    return groupes if rang == len(attendus) else None


def _rattacher(actes, lus, doutes):
    """Un virement peut regrouper plusieurs actes ; le tiers payant n'en attend aucun. Si le calcul ne tombe pas juste,
    rien n'est rattaché et c'est signalé. Renvoie les virements vers le compte."""
    virements = [{"date": v["date"], "montant": v["montant"]} for v in lus if not v.get("tiers")]
    attendus = [a for a in actes if not a["tiers_payant"] and a["mutuelle"]]
    par_date = {}
    for a in attendus:
        if a.get("_vire_le"):
            par_date.setdefault(a["_vire_le"], []).append(a)
    if par_date:                                       # le tableau a une colonne « date de virement »
        calcules = [{"date": d, "montant": sum(a["mutuelle"] for a in g)} for d, g in sorted(par_date.items())]
        if not virements or sorted(virements, key=lambda v: (v["date"], v["montant"])) == calcules:
            for v in calcules:
                for a in par_date[v["date"]]:
                    a["virement"] = dict(v)
            sans = [a for a in attendus if not a["virement"]]
            if sans:
                doutes.append(f"{len(sans)} remboursement(s) sans date de virement dans le décompte.")
            return calcules
    for essai in (virements, lus) if len(lus) > len(virements) else (virements,):
        groupes = _partager(attendus, essai)
        if groupes is None:
            continue
        for v, groupe in zip(essai, groupes):
            for a in groupe:
                if v.get("tiers"):
                    a["tiers_payant"] = True
                else:
                    a["virement"] = dict(v)
        return virements
    attendu = sum(a["mutuelle"] for a in attendus)
    if not virements:
        doutes.append(f"Le décompte n'indique aucun virement pour {euros(attendu)} de remboursements hors tiers payant.")
    elif sum(v["montant"] for v in virements) != attendu:
        doutes.append(f"Virements du décompte : {euros(sum(v['montant'] for v in virements))}, pour {euros(attendu)} de "
                      "remboursements mutuelle hors tiers payant.")
    return virements
