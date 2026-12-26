"""Texte d'un décompte PDF, extrait en local par pdfminer.six. Le PDF n'est jamais envoyé ailleurs.

Chaque ligne est restituée à chasse fixe d'après la position réelle des caractères sur la page : une même abscisse donne
la même colonne de texte d'une ligne à l'autre. C'est ce qui dit à quelle colonne du tableau va un montant.
"""
import io
import logging
import statistics

from agent_mutuelle.erreurs import ErreurMutuelle

TAILLE_MAX = 10 * 1024 * 1024
PAGES_MAX = 30
ECART_MOT = 0.15          # en taille de caractère : au-delà, un espace
ECART_COLONNE = 0.7       # au-delà, un changement de colonne (deux espaces au moins)


def _caracteres(objet):
    """Caractères horizontaux d'une page, blocs et figures compris : (ligne de base, x0, x1, taille, texte)."""
    from pdfminer.layout import LTChar, LTContainer
    for o in objet:
        if isinstance(o, LTContainer):
            yield from _caracteres(o)
        elif isinstance(o, LTChar) and o.upright and o.get_text().strip() and not o.get_text().startswith("(cid:"):
            yield o.matrix[5], o.x0, o.x1, o.size or 1, o.get_text()


def _page(objet):
    chars = sorted(_caracteres(objet), key=lambda c: (-c[0], c[1]))
    if not chars:
        return []
    pas = statistics.median(c[2] - c[1] for c in chars) or 1
    rangees = []
    for c in chars:
        if rangees and abs(rangees[-1][0][0] - c[0]) <= 0.4 * min(c[3], rangees[-1][0][3]):
            rangees[-1].append(c)
        else:
            rangees.append([c])
    sortie = []
    for rangee in rangees:
        ligne, avant = "", None
        for c in sorted(rangee, key=lambda c: c[1]):
            _, x0, x1, taille, texte = c
            if avant:
                if texte == avant[4] and x0 - avant[1] < 0.3 * (x1 - x0):
                    continue                # faux gras : le même caractère dessiné deux fois
                ecart = x0 - avant[2]
                if ecart > ECART_COLONNE * taille:
                    ligne += " " * max(2, round(x0 / pas) - len(ligne))
                elif ecart > ECART_MOT * taille:
                    ligne += " "
            else:
                ligne = " " * max(0, round(x0 / pas))
            ligne, avant = ligne + texte, c
        sortie.append(ligne)
    return sortie


def lignes(octets):
    """Lignes non vides du PDF, colonnes alignées."""
    if not isinstance(octets, (bytes, bytearray)) or not octets:
        raise ErreurMutuelle("le fichier est vide ou illisible.")
    if len(octets) > TAILLE_MAX:
        raise ErreurMutuelle("le fichier dépasse 10 Mo.")
    if b"%PDF-" not in bytes(octets[:1024]):
        raise ErreurMutuelle("ce n'est pas un PDF.")
    from pdfminer.high_level import extract_pages
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    # Ses avertissements citent des morceaux bruts du PDF : ils iraient dans le journal de l'agent chef
    logging.getLogger("pdfminer").setLevel(logging.CRITICAL + 1)
    sortie = []
    try:
        for n, page in enumerate(extract_pages(io.BytesIO(octets))):
            if n >= PAGES_MAX:
                raise ErreurMutuelle(f"le PDF a plus de {PAGES_MAX} pages : ce n'est sans doute pas un décompte.")
            sortie += _page(page)
    except ErreurMutuelle:
        raise
    except PDFPasswordIncorrect:
        raise ErreurMutuelle("le PDF est protégé par un mot de passe : enregistre-le sans protection.") from None
    except Exception:       # le texte de l'erreur pourrait citer le contenu du PDF : il n'est pas repris
        raise ErreurMutuelle("le PDF est abîmé ou illisible.") from None
    sortie = [ligne.replace("\u2212", "-") for ligne in sortie]
    if sum(c.isalnum() for ligne in sortie for c in ligne) < 30:
        raise ErreurMutuelle("aucun texte dans ce PDF (scan ou photo ?). Télécharge le décompte d'origine en PDF.")
    return sortie
