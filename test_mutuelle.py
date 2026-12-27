"""Tests de l'agent mutuelle. Aucun appel réseau : le modèle et l'agent comptable sont des fonctions de test, les PDF
sont fabriqués ici (personnes, numéros et montants inventés) et les données vont dans un dossier temporaire.

Lancement : python -m unittest test_mutuelle -v
"""
import datetime as dt
import glob
import json
import os
import re
import tempfile
import time
import unittest
from unittest import mock

import agent_mutuelle
from agent_mutuelle import analyse, config, depot, lecture, masquage, modele, montants, pdf, rapprochement, stockage

JOUR = "2026-12-10"
COLS = (30, 90, 170, 300, 355, 410, 470, 530)     # abscisses des colonnes du décompte type
ENTETE = [(COLS[0], "Date"), (COLS[1], "Bénéficiaire"), (COLS[2], "Nature des soins"), (COLS[3], "Dépense"),
          (COLS[4], "Base SS"), (COLS[5], "Part Sécu"), (COLS[6], "Mutuelle"), (COLS[7], "Reste")]
NIR = "1 80 03 75 123 456 78"
IBAN = "FR76 3000 4000 0312 3456 7890 143"
SENSIBLES = ("CAMILLE", "DUPONTEL", "Camille", "Dupontel", "Consultation", "Pharmacie", "Radiologie", "80 03 75",
             "3000 4000", "ADH998877", "12/03/1980")


def fabriquer_pdf(pages):
    """PDF minimal en Helvetica. pages : [[ligne, ...]] ; ligne : texte, ou [(abscisse, texte), ...]."""
    objets, kids = [], []
    for lignes in pages:
        flux = ["BT /F1 8 Tf"]
        for n, ligne in enumerate(lignes):
            for x, t in [(30, ligne)] if isinstance(ligne, str) else ligne:
                t = t.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
                flux.append(f"1 0 0 1 {x} {780 - 14 * n} Tm ({t}) Tj")
        contenu = "\n".join([*flux, "ET"]).encode("cp1252")
        rang = 4 + len(objets)
        kids.append(f"{rang} 0 R")
        objets.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
                      f"/Contents {rang + 1} 0 R >>".encode())
        objets.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(contenu), contenu))
    objets = [b"<< /Type /Catalog /Pages 2 0 R >>",
              f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode(),
              b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>", *objets]
    sortie, positions = b"%PDF-1.4\n", []
    for n, o in enumerate(objets, 1):
        positions.append(len(sortie))
        sortie += b"%d 0 obj\n%s\nendobj\n" % (n, o)
    debut = len(sortie)
    sortie += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objets) + 1)
    sortie += b"".join(b"%010d 00000 n \n" % p for p in positions)
    return sortie + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objets) + 1, debut)


def rangee(*valeurs):
    return [(x, v) for x, v in zip(COLS, valeurs) if v]


CONSULTATION = rangee("03/11/2026", "CAMILLE", "Consultation", "30,00", "30,00", "19,00", "9,00", "2,00")
RADIO = rangee("05/11/2026", "CAMILLE", "Radiologie", "60,00", "50,00", "35,00", "20,00", "5,00")
PHARMACIE = rangee("06/11/2026", "CAMILLE", "Pharmacie tiers payant", "20,00", "20,00", "13,00", "7,00", "0,00")
HAUT = ["WTW - Décompte de prestations santé", f"Assurée : Mme CAMILLE DUPONTEL née le 12/03/1980  N° {NIR}",
        "Adhérent ADH998877"]


def decompte(actes=(CONSULTATION, RADIO, PHARMACIE), total=("110,00", "", "67,00", "36,00", "7,00"),
             virement=f"Virement du 12/11/2026 sur le compte {IBAN} : 29,00 €", entete=ENTETE):
    bas = [[(30, "Total"), *[(x, v) for x, v in zip(COLS[3:], total) if v]]] if total else []
    return fabriquer_pdf([[*HAUT, entete, *actes, *bas, *([virement] if virement else [])]])


def lire(octets):
    return lecture.lire(pdf.lignes(octets))


class Base(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        env = {n: v for n, v in os.environ.items() if not n.startswith("MUTUELLE_")}
        p = mock.patch.dict(os.environ, {**env, "DATA_DIR": dossier.name}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.dossier, self.coffre, self.demandes, self.reponses = os.path.join(dossier.name, "mutuelle"), {}, [], {}
        config._memoire["cle_creee"] = ""
        depot._attente.clear()
        self.configurer()

    def comptable(self, demandes):
        self.demandes.append(demandes)
        return [{"ref": d["ref"], "statut": "trouve", **self.reponses.get((d["sens"], d["centimes"]), {})}
                for d in demandes]

    def configurer(self, **options):
        options = {"enregistrer": self.coffre.__setitem__, "rapprocher": self.comptable, **options}
        return agent_mutuelle.configurer(self.coffre, **options)

    def deposer(self, *fichiers, mois="2026-12"):
        demande = agent_mutuelle.preparer_depot(list(fichiers), mois)
        self.assertTrue(demande["a_confirmer"], demande["resume"])
        return agent_mutuelle.deposer(demande["depot"])


class LectureTest(unittest.TestCase):
    def test_decompte_type(self):
        lu = lire(decompte())
        self.assertEqual(lu["doutes"], [])
        self.assertEqual(lu["totaux"], [{"ecarts": {}}])
        self.assertEqual(lu["virements"], [{"date": "2026-11-12", "montant": 2900}])
        a, b, c = lu["actes"]
        self.assertEqual((a["date"], a["beneficiaire"], a["type"]), ("2026-11-03", "CAMILLE", "Consultation"))
        self.assertEqual([a[n] for n in ("depense", "secu", "mutuelle", "reste")], [3000, 1900, 900, 200])
        # un virement regroupe deux actes ; le tiers payant n'en attend pas
        self.assertEqual([x["virement"] and x["virement"]["montant"] for x in (a, b, c)], [2900, 2900, None])
        self.assertEqual([x["tiers_payant"] for x in (a, b, c)], [False, False, True])

    def test_entete_sur_deux_lignes_et_beneficiaire_en_groupe(self):
        haut = [(30, "Date des"), (120, "Désignation"), (260, "Montant"), (330, "Remboursement"), (420, "Remboursement"),
                (510, "Reste à")]
        bas = [(30, "soins"), (120, "des actes"), (260, "dépensé"), (330, "Sécurité sociale"), (420, "complémentaire"),
               (510, "charge")]
        lu = lire(fabriquer_pdf([[
            "Relevé de prestations", haut, bas, "Bénéficiaire : CAMILLE",
            [(30, "03/11/26"), (120, "Consultation"), (260, "1 030,00 €"), (330, "19,00 €"), (420, "1 009,00 €"), (510, "2,00 €")],
            "Bénéficiaire : ALEX",
            [(30, "04/11/26"), (120, "Soin dentaire"), (260, "50,00 €"), (330, "30,00 €"), (420, "20,00 €"), (510, "0,00 €")],
            "Date de virement : 12/11/2026", "Montant du virement : 1 029,00 €",
            [(30, "TOTAL"), (260, "1 080,00 €"), (330, "49,00 €"), (420, "1 029,00 €"), (510, "2,00 €")]]]))
        self.assertEqual(lu["doutes"], [])
        self.assertEqual([(a["beneficiaire"], a["depense"], a["mutuelle"]) for a in lu["actes"]],
                         [("CAMILLE", 103000, 100900), ("ALEX", 5000, 2000)])
        self.assertEqual(lu["virements"], [{"date": "2026-11-12", "montant": 102900}])
        self.assertEqual(lu["totaux"], [{"ecarts": {}}])

    def test_sans_colonne_reste_il_est_calcule(self):
        lu = lire(decompte([CONSULTATION[:-1]], None, None, ENTETE[:-1]))
        self.assertEqual(lu["actes"][0]["reste"], 200)

    def test_case_vide_jamais_supposee(self):
        sans_secu = [c for c in CONSULTATION if c[1] != "19,00"]
        lu = lire(decompte([sans_secu, RADIO], None, None))
        self.assertIsNone(lu["actes"][0]["secu"])
        self.assertIn("Dépense du 03/11/2026 (30,00 €) : les montants ne s'additionnent pas.", lu["doutes"])
        # sans colonne « reste » pour vérifier, une part absente reste illisible
        lu = lire(decompte([sans_secu[:-1], RADIO[:-1]], None, None, ENTETE[:-1]))
        self.assertIsNone(lu["actes"][0]["reste"])
        self.assertIn("part Sécu illisible", " ".join(lu["doutes"]))
        # case vide : la colonne vient de l'alignement sur une ligne complète, et le calcul confirme le zéro
        osteo = rangee("03/11/2026", "CAMILLE", "Ostéopathie", "50,00", "", "", "40,00", "10,00")
        lu = lire(decompte([osteo, RADIO], None, None))
        self.assertEqual([lu["actes"][0][n] for n in ("secu", "mutuelle", "doutes")], [0, 4000, []])
        # sans ligne complète pour repère, Sécu et mutuelle pourraient être confondues : rien n'est affirmé
        lu = lire(decompte([osteo], None, None))
        self.assertIsNone(lu["actes"][0]["mutuelle"])
        self.assertTrue(lu["actes"][0]["doutes"])

    def test_intitule_inconnu_rien_n_est_attribue(self):
        # colonne « Mutuelle » mal nommée : le tableau n'est pas reconnu plutôt que mal lu
        self.assertEqual(lire(decompte(entete=[*ENTETE[:6], (COLS[6], "Divers"), ENTETE[7]]))["actes"], [])
        # colonne sans intitulé (« Base » manque) : cinq montants pour quatre colonnes, tout est signalé
        lu = lire(decompte([CONSULTATION], None, None, [*ENTETE[:4], *ENTETE[5:]]))
        self.assertIsNone(lu["actes"][0]["depense"])
        self.assertTrue(lu["actes"][0]["doutes"])

    def test_total_du_pdf_different(self):
        lu = lire(decompte(total=("115,00", "", "67,00", "36,00", "7,00")))
        self.assertEqual(lu["totaux"], [{"ecarts": {"depense": [11500, 11000]}}])
        self.assertIn("Aucun total lisible", " ".join(lire(decompte(total=None))["doutes"]))

    def test_sous_totaux_et_plusieurs_pages(self):
        lu = lire(fabriquer_pdf([
            [ENTETE, CONSULTATION, [(30, "Sous-total"), *CONSULTATION[3:]], RADIO, [(30, "Sous-total"), *RADIO[3:]]],
            [ENTETE, PHARMACIE, rangee("Total", "", "", "110,00", "100,00", "67,00", "36,00", "7,00"),
             "Virement du 12/11/2026 : 9,00 €", "Virement du 19/11/2026 : 20,00 €"]]))
        self.assertEqual((lu["doutes"], lu["totaux"]), ([], [{"ecarts": {}}] * 3))
        self.assertEqual([a["virement"] and a["virement"]["date"] for a in lu["actes"]], ["2026-11-12", "2026-11-19", None])

    def test_virement_incoherent_signale(self):
        lu = lire(decompte(virement="Virement du 12/11/2026 : 25,00 €"))
        self.assertIn("Virements du décompte : 25,00 €, pour 29,00 €", " ".join(lu["doutes"]))
        self.assertTrue(all(a["virement"] is None for a in lu["actes"]))
        self.assertIn("aucun virement", " ".join(lire(decompte(virement=None))["doutes"]))

    def test_paiement_au_professionnel_vaut_tiers_payant(self):
        lu = lire(decompte([CONSULTATION], ("30,00", "", "19,00", "9,00", "2,00"),
                           "Règlement au professionnel de santé le 12/11/2026 : 9,00 €"))
        self.assertEqual((lu["virements"], lu["doutes"], lu["actes"][0]["tiers_payant"]), ([], [], True))

    def test_total_des_virements(self):
        lu = lire(decompte(virement="Total viré le 12/11/2026 : 29,00 €"))
        self.assertEqual((lu["virements"], lu["doutes"]), ([{"date": "2026-11-12", "montant": 2900}], []))
        # simple récapitulatif d'un virement déjà lu : ni second virement, ni doute
        lu = lire(fabriquer_pdf([[ENTETE, CONSULTATION, "Total dépense 30,00", "Virement du 12/11/2026 : 9,00 €",
                                  "Total des virements : 9,00 €"]]))
        self.assertEqual((len(lu["virements"]), lu["doutes"]), (1, []))

    def test_tiers_payant_jamais_suppose(self):
        virement = "Virement du 12/11/2026 : 9,00 €"
        hors = [*CONSULTATION[:2], (COLS[2], "Visite hors tiers payant"), *CONSULTATION[3:]]
        self.assertFalse(lire(decompte([hors], None, virement))["actes"][0]["tiers_payant"])
        entete = [(30, "Date"), (90, "Praticien"), (170, "TP"), (200, "Acte"), *ENTETE[3:]]
        for case, attendu in ((None, False), ("NON", False), ("X", True)):       # le praticien n'est pas une case cochée
            ligne = [(30, "03/11/2026"), (90, "Dr Exemple"), *([(170, case)] if case else []), (200, "Visite"), *CONSULTATION[3:]]
            self.assertEqual(lire(decompte([ligne], None, virement, entete))["actes"][0]["tiers_payant"], attendu, case)

    def test_rien_dans_le_journal(self):
        octets = fabriquer_pdf([[*HAUT, ENTETE, CONSULTATION]]).replace(b"(Consultation) Tj", b"[/Confidentiel] TJ  ")
        with self.assertNoLogs(level="WARNING"):
            pdf.lignes(octets)

    def test_date_de_virement_par_ligne(self):
        entete = [*ENTETE[:-1], (520, "Date virement")]
        lignes = [[*l[:3], *l[3:-1], (520, d)] for l, d in ((CONSULTATION, "12/11/2026"), (RADIO, "19/11/2026"))]
        lu = lire(decompte(lignes, None, None, entete))
        self.assertEqual(lu["virements"], [{"date": "2026-11-12", "montant": 900}, {"date": "2026-11-19", "montant": 2000}])
        self.assertEqual(lu["actes"][0]["date"], "2026-11-03")

    def test_montants_et_dates(self):
        self.assertEqual([m[0] for m in montants.montants("70,00 %  1 234,56 €  -3,50  03.11.2026  25.00")],
                         [123456, -350, 2500])
        self.assertEqual([m[0] for m in montants.montants(f"{IBAN} 245,60")], [24560])
        self.assertEqual(montants.dates("31/02/2026 et 01/03/26"), [("2026-03-01", 14, 22)])
        self.assertEqual(montants.mois_courant(dt.date(2027, 1, 4)), "2026-12")
        self.assertEqual(montants.mois_courant(dt.date(2027, 1, 5)), "2027-01")

    def test_pdf_refuses(self):
        for octets, message in ((b"", "vide"), (b"bonjour", "pas un PDF"), (b"%PDF-1.4 abime", "abîmé"),
                                (fabriquer_pdf([[""]]), "scan"), (b"%PDF-" + b"0" * pdf.TAILLE_MAX, "10 Mo")):
            with self.assertRaisesRegex(agent_mutuelle.ErreurMutuelle, message):
                pdf.lignes(octets)


class ConsolidationTest(unittest.TestCase):
    @staticmethod
    def doc(mois, *lignes, virements=()):
        actes = [lecture.nouvel_acte(dict(zip(("depense", "secu", "mutuelle", "reste"), m)), d, "Soin", "ALEX")
                 for d, *m in lignes]
        return {"mois": mois, "actes": actes, "virements": list(virements)}

    def test_acte_dans_deux_decomptes(self):
        ligne, v = ("2026-11-03", 3000, 1900, 900, 200), {"date": "2026-11-12", "montant": 900}
        vue = analyse.consolider([self.doc("2026-11", ligne, virements=[v]), self.doc("2026-12", ligne, virements=[v])])
        self.assertEqual([len(vue["actes"]), len(vue["virements"]), vue["doublons"]], [1, 1, {"2026-12": 1}])
        self.assertEqual(vue["actes"][0]["mois"], "2026-11")

    def test_deux_seances_identiques_le_meme_jour(self):
        ligne = ("2026-11-03", 3000, 1900, 900, 200)
        self.assertEqual(len(analyse.consolider([self.doc("2026-11", ligne, ligne)])["actes"]), 2)

    def test_remboursement_arrive_plus_tard(self):
        vue = analyse.consolider([self.doc("2026-11", ("2026-11-03", 3000, 0, 0, 3000)),
                                  self.doc("2026-12", ("2026-11-03", 3000, 1900, 900, 200))])
        self.assertEqual([(a["mois"], analyse.rembourse(a)) for a in vue["actes"]], [("2026-12", 2800)])
        self.assertEqual(vue["doutes"], {})

    def test_remboursements_contradictoires(self):
        vue = analyse.consolider([self.doc("2026-11", ("2026-11-03", 3000, 1900, 900, 200)),
                                  self.doc("2026-12", ("2026-11-03", 3000, 1900, 1000, 100))])
        self.assertEqual(len(vue["actes"]), 1)
        self.assertIn("remboursement différent", vue["doutes"]["2026-12"][0])


class DepotTest(Base):
    def test_preparer_n_a_aucun_effet(self):
        demande = agent_mutuelle.preparer_depot({"name": "DUPONTEL.pdf", "data": decompte()}, "2026-12")
        self.assertIn("3 acte(s), 1 virement(s), totaux conformes", demande["resume"])
        self.assertNotIn("DUPONTEL", json.dumps(demande))
        self.assertFalse(os.path.exists(self.dossier))
        self.assertEqual((self.coffre, self.demandes), ({}, []))

    def test_donnees_chiffrees(self):
        octets = decompte()
        self.deposer(octets)
        self.assertEqual(list(self.coffre), ["MUTUELLE_CLE"])
        fichiers = [f for f in glob.glob(self.dossier + "/**", recursive=True) if os.path.isfile(f)]
        self.assertEqual(len(fichiers), 2)
        for f in fichiers:
            with open(f, "rb") as flux:
                brut = flux.read()
            self.assertFalse(any(m.encode() in brut for m in (*SENSIBLES, "2026", "PDF")))
            self.assertEqual(os.stat(f).st_mode & 0o777, 0o600)
        self.assertEqual(stockage.lire_pdf(agent_mutuelle.etat()["decomptes"][0]["id"]), octets)

    def test_depot_unique_et_expire(self):
        demande = agent_mutuelle.preparer_depot([decompte()])
        agent_mutuelle.deposer(demande["depot"])
        with self.assertRaisesRegex(agent_mutuelle.ErreurMutuelle, "expiré"):
            agent_mutuelle.deposer(demande["depot"])
        self.assertFalse(agent_mutuelle.preparer_depot([decompte()])["a_confirmer"])      # même PDF
        demande = agent_mutuelle.preparer_depot([decompte([RADIO], None, None)])
        depot._attente[demande["depot"]]["at"] -= depot.DELAI + 1
        with self.assertRaisesRegex(agent_mutuelle.ErreurMutuelle, "expiré"):
            agent_mutuelle.deposer(demande["depot"])

    def test_un_pdf_illisible_n_empeche_pas_les_autres(self):
        demande = agent_mutuelle.preparer_depot([b"rien", decompte()], "2026-12")
        self.assertIn("ce n'est pas un PDF", demande["resume"])
        fait = agent_mutuelle.deposer(demande["depot"])
        self.assertEqual(fait["enregistres"], 1)
        self.assertIn("Décompte 2 enregistré", fait["resume"])          # même numéro que dans la demande

    def test_pdf_oublie_sans_autre_demande(self):
        with mock.patch.object(depot, "DELAI", 0.05):
            agent_mutuelle.preparer_depot([decompte()])
            limite = time.monotonic() + 5
            while depot._attente and time.monotonic() < limite:
                time.sleep(0.01)
        self.assertEqual(depot._attente, {})

    def test_cle_absente_ou_changee(self):
        self.configurer(enregistrer=None)
        with self.assertRaisesRegex(agent_mutuelle.ErreurMutuelle, "Clé de chiffrement absente"):
            self.deposer(decompte())
        self.assertFalse(os.path.exists(self.dossier))
        self.configurer()
        self.deposer(decompte())
        self.coffre.clear()
        config._memoire["cle_creee"] = ""
        self.configurer()
        with self.assertRaisesRegex(agent_mutuelle.ErreurMutuelle, "clé .* manque"):
            agent_mutuelle.noter_rappel(JOUR)
        self.assertEqual(self.coffre, {})                       # jamais de nouvelle clé sur des données existantes
        self.coffre["MUTUELLE_CLE"] = "A" * 43
        self.configurer()
        with self.assertRaisesRegex(agent_mutuelle.ErreurMutuelle, "ne se déchiffrent pas"):
            agent_mutuelle.bilan()

    def test_coffre_en_panne_rien_n_est_ecrit(self):
        self.configurer(enregistrer=mock.Mock(side_effect=RuntimeError("secret")))
        with self.assertRaises(agent_mutuelle.ErreurMutuelle) as e:
            self.deposer(decompte())
        self.assertNotIn("secret", str(e.exception))
        self.assertFalse(os.path.exists(self.dossier))

    def test_suppression(self):
        self.deposer(decompte())
        identifiant = agent_mutuelle.etat()["decomptes"][0]["id"]
        agent_mutuelle.preparer_suppression(identifiant)
        self.assertEqual(len(agent_mutuelle.etat()["decomptes"]), 1)
        agent_mutuelle.supprimer(identifiant)
        self.assertEqual((agent_mutuelle.etat()["decomptes"], glob.glob(self.dossier + "/pdf/*")), ([], []))
        with self.assertRaises(agent_mutuelle.ErreurMutuelle):
            agent_mutuelle.supprimer("../donnees")


class BilanTest(Base):
    def test_bilan_sans_anomalie(self):
        self.deposer(decompte())
        b = agent_mutuelle.bilan("2026-12", JOUR)
        self.assertEqual(b["totaux"], {"depense": 11000, "secu": 6700, "mutuelle": 3600, "autre": 0, "reste": 700,
                                       "rembourse": 10300})
        for attendu in ("Dépensé : 110,00 €", "Remboursé : 103,00 €", "Reste à charge : 7,00 €", "1 sur 1", "rien à faire"):
            self.assertIn(attendu, b["resume"])
        self.assertEqual((b["anomalies"], b["doutes"], b["actions"]), ([], [], []))

    def test_rien_de_sensible_ne_sort(self):
        demande = agent_mutuelle.preparer_depot([decompte()], "2026-12")
        sorties = [demande, agent_mutuelle.deposer(demande["depot"]), agent_mutuelle.bilan("2026-12", JOUR),
                   agent_mutuelle.etat(), agent_mutuelle.diagnostic(decompte()), self.demandes]
        texte = json.dumps(sorties, ensure_ascii=False)
        for mot in SENSIBLES:
            self.assertNotIn(mot.lower(), texte.lower())
        for d in self.demandes[0]:
            self.assertEqual(set(d), {"ref", "sens", "date", "centimes"})
        # la pharmacie en tiers payant (20,00 €) n'est pas cherchée dans les comptes
        self.assertEqual([(d["sens"], d["centimes"]) for d in self.demandes[0]],
                         [("credit", 2900), ("debit", 3000), ("debit", 6000)])
        self.assertNotRegex(sorties[2]["notification"], r"\d,\d|€")

    def test_anomalies_des_comptes(self):
        self.reponses = {("credit", 2900): {"statut": "absent"}, ("debit", 6000): {"statut": "montant_different", "centimes": 6500}}
        self.deposer(decompte())
        b = agent_mutuelle.bilan("2026-12", JOUR)
        self.assertEqual(b["virements"], [{"date": "2026-11-12", "montant": 2900, "statut": "absent"}])
        self.assertIn("Virement de 29,00 € du 12/11/2026 : absent de tes comptes.", b["anomalies"])
        self.assertIn("Dépense du 05/11/2026 (60,00 €) : montant différent sur ton compte (65,00 €).", b["anomalies"])
        self.assertIn("2 point(s)", b["notification"])
        # virement trop récent : pas encore une anomalie
        self.assertEqual(agent_mutuelle.bilan("2026-12", "2026-11-15")["virements"][0]["statut"], "en_attente")

    def test_comptable_absent_ou_en_panne(self):
        self.deposer(decompte())
        for rapprocher in (None, mock.Mock(side_effect=RuntimeError("CB PHARMACIE")), lambda d: "n'importe quoi",
                           lambda d: [{"ref": "v0", "statut": "perdu"}]):
            self.configurer(rapprocher=rapprocher)
            b = agent_mutuelle.bilan("2026-12", JOUR)
            self.assertEqual((b["virements"][0]["statut"], b["anomalies"]), ("non_verifie", []))
            self.assertIn("non consultés", b["resume"])

    def test_reprise_jamais_dite_absente(self):
        virements = [{"date": "2026-11-12", "montant": -500}]
        rapprochement.rapprocher([], virements)
        self.assertEqual((virements[0]["compte"], self.demandes), ("non_verifie", []))

    def test_plusieurs_actes_payes_en_une_fois(self):
        meme_jour = [(COLS[0], "03/11/2026"), *RADIO[1:]]
        self.reponses = {("debit", 3000): {"statut": "absent"}, ("debit", 6000): {"statut": "absent"}}
        self.deposer(decompte([CONSULTATION, meme_jour], ("90,00", "", "54,00", "29,00", "7,00")))
        self.assertEqual(agent_mutuelle.bilan("2026-12", JOUR)["anomalies"], [])        # 90,00 € retrouvés
        self.reponses[("debit", 9000)] = {"statut": "absent"}
        self.assertEqual(len(agent_mutuelle.bilan("2026-12", JOUR)["anomalies"]), 2)

    def test_trente_jours_a_verifier_jamais_refuse(self):
        self.deposer(decompte([rangee("03/11/2026", "CAMILLE", "Consultation", "30,00", "30,00", "0,00", "0,00", "30,00")],
                              ("30,00", "", "0,00", "0,00", "30,00"), None))
        b = agent_mutuelle.bilan("2026-12", "2026-12-03")        # 30 jours : encore en attente
        self.assertEqual(b["anomalies"], [])
        self.assertIn("En attente de remboursement", b["resume"])
        b = agent_mutuelle.bilan("2026-12", "2026-12-04")
        self.assertIn("à vérifier", b["anomalies"][0])
        self.assertNotIn("refus", b["resume"].lower())
        # le mois suivant, le point ouvert est rappelé sans entrer dans les totaux
        self.deposer(decompte([RADIO], None, "Virement du 12/11/2026 : 20,00 €"), mois="2027-01")
        b = agent_mutuelle.bilan("2027-01", "2027-01-10")
        self.assertEqual((b["precedents"], b["totaux"]["depense"]), (1, 6000))

    def test_doublon_entre_deux_mois(self):
        self.deposer(decompte())
        self.deposer(decompte([RADIO, rangee("20/11/2026", "CAMILLE", "Consultation", "30,00", "30,00", "19,00", "9,00", "2,00")],
                              ("90,00", "", "54,00", "29,00", "7,00"), "Virement du 12/12/2026 : 29,00 €"), mois="2027-01")
        b = agent_mutuelle.bilan("2027-01", "2027-01-10")
        self.assertEqual((b["totaux"]["depense"], b["doutes"]), (3000, []))
        self.assertIn("1 acte(s) déjà présent(s)", b["resume"])

    def test_total_different_et_mois_vide(self):
        self.deposer(decompte(total=("115,00", "", "67,00", "36,00", "7,00")))
        self.assertIn("Total dépense : 115,00 € dans le PDF, 110,00 € calculés.", agent_mutuelle.bilan("2026-12", JOUR)["doutes"])
        self.assertIn("Aucun décompte reçu pour novembre 2026", agent_mutuelle.bilan("2026-11")["resume"])
        with self.assertRaises(agent_mutuelle.ErreurMutuelle):
            agent_mutuelle.bilan("décembre")


class ModeleTest(Base):
    """Présentation sans intitulés de colonnes : lecture par le modèle, sur texte masqué."""
    LIGNES = [*HAUT, "Consultation CAMILLE le 03/11/2026 payé 30,00 Sécu 19,00 mutuelle 9,00 reste 2,00",
              "Total dépense 30,00", "Virement du 12/11/2026 : 9,00 €"]
    BONNE = {"actes": [{"ligne": 4, "date": "03/11/2026", "depense": "30,00", "secu": "19,00", "mutuelle": "9,00",
                        "autre": None, "reste": "2,00", "tiers_payant": False}],
             "virements": [{"ligne": 6, "date": "12/11/2026", "montant": "9,00"}],
             "totaux": [{"ligne": 5, "depense": "30,00"}]}

    def analyser(self, reponse):
        self.consignes = []
        self.configurer(analyser=lambda c: self.consignes.append(c) or reponse)

    def test_masquage_avant_le_modele(self):
        self.analyser(self.BONNE)
        demande = agent_mutuelle.preparer_depot([fabriquer_pdf([self.LIGNES])], "2026-12")
        self.assertEqual(self.consignes, [])                     # préparer n'appelle pas le modèle
        self.assertIn("aide du modèle", demande["resume"])
        agent_mutuelle.deposer(demande["depot"])
        envoye = self.consignes[0].split("Texte :\n")[1]
        for mot in (*SENSIBLES, "Mme", IBAN[:9]):
            self.assertNotIn(mot.lower(), envoye.lower())
        self.assertIn("03/11/2026", envoye)
        b = agent_mutuelle.bilan("2026-12", JOUR)
        self.assertEqual((b["totaux"]["rembourse"], b["doutes"]), (2800, []))
        self.assertIn("Consultation", stockage.lire()["decomptes"][0]["actes"][0]["type"])   # relu en local

    def test_valeur_inventee_ecartee(self):
        fausse = json.loads(json.dumps(self.BONNE))
        fausse["actes"][0].update(mutuelle="11,00", date="04/11/2026")
        fausse["actes"].append({"ligne": 99, "depense": "500,00"})
        self.analyser(json.dumps(fausse))
        self.deposer(fabriquer_pdf([self.LIGNES]))
        acte, = stockage.lire()["decomptes"][0]["actes"]
        self.assertEqual((acte["mutuelle"], acte["date"]), (None, None))
        self.assertIn("2 valeur(s) proposée(s) par le modèle", " ".join(agent_mutuelle.bilan("2026-12", JOUR)["doutes"]))

    def test_total_et_tiers_payant_du_modele_verifies(self):
        fausse = json.loads(json.dumps(self.BONNE))
        fausse["actes"][0]["tiers_payant"] = True                   # la ligne ne le dit pas
        fausse["actes"].append({"ligne": 5, "depense": "30,00"})    # la ligne de total n'est pas un acte
        self.analyser(fausse)
        self.deposer(fabriquer_pdf([self.LIGNES]))
        acte, = stockage.lire()["decomptes"][0]["actes"]
        self.assertFalse(acte["tiers_payant"])
        self.assertEqual(agent_mutuelle.bilan("2026-12", JOUR)["totaux"]["depense"], 3000)

    def test_modele_absent_ou_en_panne(self):
        octets = fabriquer_pdf([self.LIGNES])
        self.assertFalse(agent_mutuelle.preparer_depot([octets])["a_confirmer"])
        for reponse in ("pas du JSON", [], {"actes": []}, {"actes": "x"}):
            self.analyser(reponse)
            demande = agent_mutuelle.preparer_depot([octets])
            self.assertEqual(agent_mutuelle.deposer(demande["depot"])["enregistres"], 0)
        self.assertEqual(agent_mutuelle.etat()["decomptes"], [])

    def test_diagnostic_sans_donnee(self):
        texte = agent_mutuelle.diagnostic(decompte())["resume"]
        self.assertRegex(texte, r"Date .*Dépense .*Mutuelle")
        self.assertIsNone(re.search(r"[1-9]", re.sub(r"^\d+: ", "", texte, flags=re.M)))

    def test_date_de_naissance_masquee(self):
        self.assertNotIn("1980", masquage.masquer_ligne("Paiement né le 12/03/1980 : 30,00"))


class RappelTest(Base):
    def passer(self, jour):
        r = agent_mutuelle.rappel(jour)
        if r["a_envoyer"]:
            self.assertTrue(r["texte"].startswith("Dépose ton "), r["texte"])
            agent_mutuelle.noter_rappel(jour)
        return r["a_envoyer"]

    def test_le_5_puis_trois_relances(self):
        jours = [dt.date(2026, 12, 1) + dt.timedelta(days=n) for n in range(40)]
        self.assertEqual([j.isoformat() for j in jours if self.passer(j)],
                         ["2026-12-05", "2026-12-08", "2026-12-11", "2026-12-14", "2027-01-05", "2027-01-08"])

    def test_arret_des_reception_et_pas_de_doublon(self):
        self.assertTrue(self.passer("2026-12-05"))
        self.assertFalse(self.passer("2026-12-05"))
        # les deux documents du mois : tant qu'il en manque un, la relance continue (voir test_ameli.py)
        self.deposer(decompte(), fabriquer_pdf([["L'Assurance Maladie", "Relevé mensuel - novembre 2026", "Aucun paiement"]]))
        self.assertFalse(self.passer("2026-12-08"))
        self.assertTrue(self.passer("2027-01-05"))

    def test_installation_tardive(self):
        self.assertFalse(self.passer("2026-12-28"))


class InterfaceTest(Base):
    def test_fonctions_exposees(self):
        for nom in agent_mutuelle.__all__:
            self.assertTrue(hasattr(agent_mutuelle, nom), nom)
        self.assertEqual(agent_mutuelle.texte({"resume": "ok"}), "ok")
        self.assertEqual(agent_mutuelle.texte(None), "")
        self.assertTrue(agent_mutuelle.SCHEMA_CONFIGURATION["champs"]["MUTUELLE_CLE"]["secret"])

    def test_cle_gardee_si_la_configuration_est_relue_trop_tot(self):
        self.deposer(decompte())
        agent_mutuelle.configurer({}, enregistrer=self.coffre.__setitem__)
        self.assertEqual(len(agent_mutuelle.etat()["decomptes"]), 1)

    def test_modele_reconnait_ses_propres_lignes(self):
        self.assertEqual(modele._texte_acte("03/11/2026  Soin  30,00 EUR"), "Soin")


if __name__ == "__main__":
    unittest.main()
