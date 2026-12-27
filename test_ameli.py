"""Tests du contrôle des remboursements Ameli : lecture des relevés, reconnaissance du document, croisement avec WTW,
statuts, messages et rappels. Relevés entièrement fictifs, fabriqués ici ; aucun appel réseau.

Lancement : python -m unittest test_ameli -v
"""
import datetime as dt
import json
import os
import unittest
from unittest import mock

import agent_mutuelle
from agent_mutuelle import ameli, croisement, depot, documents, pdf, stockage
from test_mutuelle import CONSULTATION, ENTETE, NIR, RADIO, SENSIBLES, Base, decompte, fabriquer_pdf, rangee

COLS = (30, 110, 300, 370, 450, 510)
ENTETE_AMELI = [(COLS[0], "Date des soins"), (COLS[1], "Nature des prestations"), (COLS[2], "Montant payé"),
                (COLS[3], "Base du remb."), (COLS[4], "Taux"), (COLS[5], "Montant versé")]
HAUT_AMELI = ["L'Assurance Maladie - CPAM de Testville", "Relevé mensuel de vos paiements - {mois}",
              f"Numéro de sécurité sociale {NIR}", "Bénéficiaire : CAMILLE DUPONTEL"]
JOUR = "2026-12-20"


def ligne(*valeurs):
    return [(x, v) for x, v in zip(COLS, valeurs) if v]


CONSULT_A = ligne("03/11/2026", "CONSULTATION", "30,00", "30,00", "70 %", "21,00")
FORFAIT = ligne("", "PARTICIPATION FORFAITAIRE", "", "", "", "-2,00")
RADIO_A = ligne("05/11/2026", "RADIOLOGIE", "60,00", "50,00", "70 %", "35,00")
PHARMA_A = ligne("06/11/2026", "PHARMACIE", "20,00", "20,00", "65 %", "13,00")
PAIEMENT = "Paiement du 10/11/2026 : 54,00 €"


def releve(*corps, mois="novembre 2026", entete=ENTETE_AMELI, haut=HAUT_AMELI):
    return fabriquer_pdf([[*(h.format(mois=mois) for h in haut), *([entete] if entete else []), *corps]])


COMPLET = (PAIEMENT, CONSULT_A, FORFAIT, RADIO_A, "Sommes versées à des tiers", PHARMA_A)
VIDE = releve("Aucun remboursement sur cette période", mois="décembre 2026", entete=None)     # couvre décembre


def lire(octets):
    return ameli.lire(pdf.lignes(octets))


class LectureAmeliTest(unittest.TestCase):
    def test_releve_type(self):
        lu = lire(releve(*COMPLET))
        self.assertEqual((lu["doutes"], lu["retenues"], lu["periode"]), ([], 200, ["2026-11-01", "2026-11-30"]))
        self.assertEqual(lu["virements"], [{"date": "2026-11-10", "montant": 5400}])
        self.assertEqual([(a["date"], a["depense"], a["secu"], a["retenue"], a["tiers_payant"]) for a in lu["actes"]],
                         [("2026-11-03", 3000, 2100, 200, False), ("2026-11-05", 6000, 3500, 0, False),
                          ("2026-11-06", 2000, 1300, 0, True)])
        self.assertEqual(lu["actes"][0]["beneficiaire"], "CAMILLE DUPONTEL")
        # un virement regroupe deux actes ; le tiers payant n'en attend aucun
        self.assertEqual([a["virement"] and a["virement"]["montant"] for a in lu["actes"]], [5400, 5400, None])

    def test_paiement_sous_ses_actes_et_dates_en_lettres(self):
        lu = lire(releve(CONSULT_A, FORFAIT, "Virement du 10 novembre 2026 : 19,00 €", RADIO_A,
                         "Virement du 13 novembre 2026 : 35,00 €"))
        self.assertEqual(lu["doutes"], [])
        self.assertEqual([a["virement"]["date"] for a in lu["actes"]], ["2026-11-10", "2026-11-13"])

    def test_colonne_date_de_paiement(self):
        entete = [*ENTETE_AMELI[:1], (110, "Nature"), (200, "Date de paiement"), *ENTETE_AMELI[2:]]
        lu = lire(releve([CONSULT_A[0], (110, "SOIN"), (200, "10/11/2026"), *CONSULT_A[2:]],
                         [RADIO_A[0], (110, "SOIN"), (200, "13/11/2026"), *RADIO_A[2:]], entete=entete))
        self.assertEqual(lu["virements"], [{"date": "2026-11-10", "montant": 2100}, {"date": "2026-11-13", "montant": 3500}])
        self.assertEqual([a["date"] for a in lu["actes"]], ["2026-11-03", "2026-11-05"])

    def test_franchises_retenues_sur_le_paiement_sans_ligne(self):
        # 21 + 35 = 56 €, 50 € payés : 6 € de franchises d'actes précédents, normal
        lu = lire(releve("Paiement du 10/11/2026 : 50,00 €", CONSULT_A, RADIO_A))
        self.assertEqual((lu["doutes"], lu["virements"][0]["montant"]), ([], 5000))
        # déjà déduite du montant versé
        net = lire(releve("Paiement du 10/11/2026 : 19,00 €", [*CONSULT_A[:-1], (COLS[5], "19,00")]))
        self.assertEqual((net["doutes"], net["actes"][0]["retenue"], net["retenues"]), ([], 200, 200))

    def test_ecart_inexplique_signale(self):
        lu = lire(releve("Paiement du 10/11/2026 : 49,13 €", CONSULT_A, RADIO_A))
        self.assertIn("Paiements du relevé Ameli : 49,13 €, pour 56,00 €", " ".join(lu["doutes"]))
        self.assertTrue(all(a["virement"] is None for a in lu["actes"]))
        lu = lire(releve([*CONSULT_A[:-1], (COLS[5], "12,34")]))
        self.assertIn("montant versé différent de la base et du taux", " ".join(lu["doutes"]))
        self.assertIn("aucun paiement", " ".join(lu["doutes"]))

    def test_rappels_et_explications_ne_sont_pas_des_retenues(self):
        lu = lire(releve(PAIEMENT, CONSULT_A, FORFAIT, "En cas de tiers payant, le montant est versé au professionnel de santé.",
                         RADIO_A, "Cumul des franchises de l'année : 23,00 €"))
        self.assertEqual((lu["doutes"], lu["retenues"]), ([], 200))
        self.assertFalse(any(a["tiers_payant"] for a in lu["actes"]))

    def test_totaux(self):
        self.assertEqual(lire(releve(*COMPLET, "Total des remboursements : 54,00 €"))["totaux"], [{"ecarts": {}}])
        self.assertEqual(lire(releve(PAIEMENT, CONSULT_A, FORFAIT, RADIO_A, "Total : 64,00 €"))["totaux"],
                         [{"ecarts": {"secu": [6400, 5400]}}])

    def test_periode_et_releve_vide(self):
        haut = [HAUT_AMELI[0], "Période du 01/11/2026 au 30/11/2026"]
        self.assertEqual(lire(releve(*COMPLET, haut=haut))["periode"], ["2026-11-01", "2026-11-30"])
        self.assertEqual(lire(releve(*COMPLET, haut=[HAUT_AMELI[0]]))["periode"], ["2026-11-01", "2026-11-30"])
        lu = lire(VIDE)
        self.assertEqual((lu["vide"], lu["actes"], lu["periode"]), (True, [], ["2026-12-01", "2026-12-31"]))

    def test_autres_presentations(self):
        haut = ["L'Assurance Maladie", "Vos remboursements du 01/11/2026 au 30/11/2026"]
        # intitulés sur deux lignes, paiements annoncés sans leur montant
        deux = [[(30, "Dates"), (110, "Nature des"), (290, "Montant"), (360, "Base du"), (450, "Taux"), (505, "Montant")],
                [(110, "prestations"), (290, "payé"), (360, "remboursement"), (505, "versé")]]
        lu = lire(fabriquer_pdf([[*haut, *deux, "Paiement effectué le 10/11/2026", CONSULT_A, FORFAIT,
                                  "Paiement effectué le 14/11/2026", RADIO_A]]))
        self.assertEqual((lu["doutes"], [v["montant"] for v in lu["virements"]]), ([], [1900, 3500]))
        # colonne « Montant retenu », montant remboursé déjà net
        entete = [(30, "Date des soins"), (110, "Nature de l'acte"), (210, "Montant facturé"), (290, "Base"), (340, "Taux"),
                  (380, "Montant remboursé"), (480, "Montant retenu")]
        acte = [(30, "03/11/2026"), (110, "SOIN"), (210, "30,00"), (290, "30,00"), (340, "70 %"), (380, "19,00"), (480, "2,00")]
        lu = lire(fabriquer_pdf([[*haut, entete, acte, "Virement du 10/11/2026 : 19,00 €"]]))
        self.assertEqual((lu["doutes"], lu["actes"][0]["secu"], lu["retenues"]), ([], 1900, 200))
        # paiements récapitulés en tête, puis détaillés : comptés une fois
        un, autre = "Virement du 10/11/2026 : 19,00 €", "Virement du 13/11/2026 : 35,00 €"
        lu = lire(fabriquer_pdf([[*haut, un, autre, ENTETE_AMELI, un, CONSULT_A, FORFAIT, autre, RADIO_A]]))
        self.assertEqual((lu["doutes"], len(lu["virements"])), ([], 2))

    def test_un_releve_mal_lu_n_est_pas_un_releve_vide(self):
        # tableau non reconnu, et « aucun paiement » pour une autre partie : ce n'est pas un mois sans remboursement
        lu = lire(releve("Paiements à des tiers : aucun paiement", CONSULT_A, entete=[(30, "Divers"), (300, "Divers")]))
        self.assertFalse(lu["vide"])

    def test_tiers_payant_seul_sans_doute(self):
        self.assertEqual(lire(releve("Sommes versées à des tiers", PHARMA_A))["doutes"], [])

    def test_colonne_date_de_paiement_avec_retenue(self):
        entete = [*ENTETE_AMELI[:1], (110, "Nature"), (200, "Date de paiement"), *ENTETE_AMELI[2:]]
        acte = [CONSULT_A[0], (110, "SOIN"), (200, "10/11/2026"), *CONSULT_A[2:]]
        self.assertEqual(lire(releve(acte, FORFAIT, entete=entete))["virements"], [{"date": "2026-11-10", "montant": 1900}])
        sans = [RADIO_A[0], (110, "SOIN"), *RADIO_A[2:]]
        self.assertIn("1 remboursement(s) sans date de paiement", " ".join(lire(releve(acte, sans, entete=entete))["doutes"]))

    def test_case_vide_jamais_supposee(self):
        lu = lire(releve([c for c in CONSULT_A if c[0] != COLS[2]], "Paiement du 10/11/2026 : 21,00 €"))
        self.assertIsNone(lu["actes"][0]["depense"])
        self.assertTrue(lu["actes"][0]["doutes"])


class ReconnaissanceTest(unittest.TestCase):
    def type(self, octets):
        return documents.reconnaitre(pdf.lignes(octets))

    def test_types(self):
        self.assertEqual(self.type(decompte()), "wtw")
        self.assertEqual(self.type(releve(*COMPLET)), "ameli")
        self.assertEqual(self.type(VIDE), "ameli")

    def test_chacun_cite_l_autre(self):
        self.assertEqual(self.type(releve(*COMPLET, "Informations transmises à votre complémentaire WTW")), "ameli")
        sans_nom = fabriquer_pdf([["Décompte de prestations", ENTETE, CONSULTATION, "Assurance Maladie : CPAM de Testville"]])
        self.assertEqual(self.type(sans_nom), "wtw")

    def test_jamais_suppose(self):
        self.assertIsNone(self.type(fabriquer_pdf([["Facture de téléphone du mois de novembre", "Total 12,00 €"]])))


def acte_w(date="2026-11-03", depense=3000, secu=2100, mutuelle=900, qui="CAMILLE", tiers=False, mois="2026-12"):
    return {"date": date, "beneficiaire": qui, "type": "", "depense": depense, "secu": secu, "mutuelle": mutuelle, "autre": 0,
            "reste": depense - secu - mutuelle, "tiers_payant": tiers, "virement": None, "doutes": [], "mois": mois}


def acte_a(date="2026-11-03", depense=3000, secu=2100, qui="CAMILLE DUPONTEL", tiers=False, retenue=0):
    return {**acte_w(date, depense, secu, 0, qui, tiers), "retenue": retenue, "deduite": retenue}


class CroisementTest(unittest.TestCase):
    def liens(self, wtw, ameli_):
        return [(len(d["wtw"]), len(d["ameli"]), d["lien"]) for d in croisement.croiser(wtw, ameli_)]

    def test_meme_acte(self):
        self.assertEqual(self.liens([acte_w()], [acte_a()]), [(1, 1, "sur")])
        self.assertEqual(self.liens([acte_w(qui="C. DUPONTEL")], [acte_a()]), [(1, 1, "sur")])
        self.assertEqual(self.liens([acte_w(qui="Assuré principal")], [acte_a()]), [(1, 1, "sur")])

    def test_deux_personnes_le_meme_jour(self):
        d = croisement.croiser([acte_w(qui="ALEX"), acte_w()], [acte_a(), acte_a(qui="ALEX DUPONTEL")])
        self.assertEqual([(x["lien"], x["wtw"][0]["beneficiaire"] in x["ameli"][0]["beneficiaire"]) for x in d],
                         [("sur", True)] * 2)

    def test_pharmacie_detaillee_par_ameli(self):
        lignes = [acte_a(depense=800, secu=520), acte_a(depense=1200, secu=780), acte_a(depense=5000, secu=3500)]
        self.assertEqual(sorted(map(str, self.liens([acte_w(depense=2000, secu=1300)], lignes))),
                         sorted(map(str, [(1, 2, "sur"), (0, 1, None)])))

    def test_correspondance_incertaine(self):
        self.assertEqual(self.liens([acte_w(depense=3500)], [acte_a()]), [(1, 1, "montants")])
        self.assertEqual(self.liens([acte_w(date="2026-11-05")], [acte_a()]), [(1, 1, "incertain")])
        self.assertEqual(self.liens([acte_w(qui="ALEX")], [acte_a()]), [(1, 1, "incertain")])
        self.assertEqual(self.liens([acte_w(date="2026-11-20")], [acte_a()]), [(0, 1, None), (1, 0, None)])
        # un acte que la Sécu n'a pas payé n'est pas l'acte d'Ameli du même jour
        self.assertEqual(sorted(x[2] is None for x in self.liens([acte_w(depense=5000, secu=0)], [acte_a()])), [True, True])

    def test_periodes_couvertes(self):
        nov, dec, fev = ["2026-11-01", "2026-11-30"], ["2026-12-01", "2026-12-31"], ["2027-02-01", "2027-02-28"]
        self.assertTrue(croisement.ameli_muet([dec, nov], "2026-11-03"))
        self.assertFalse(croisement.ameli_muet([nov], "2026-11-03"))
        self.assertFalse(croisement.ameli_muet([nov, dec, fev], "2026-12-15"))      # janvier manque


class ControleTest(Base):
    """Bilan complet, décompte WTW et relevé Ameli déposés le 20 décembre 2026."""
    def setUp(self):
        super().setUp()
        p = mock.patch.object(depot, "maintenant", lambda: dt.datetime(2026, 12, 20, 9))
        p.start()
        self.addCleanup(p.stop)
        self.sante, self.periodes = [], []

    def depenses_sante(self, debut, fin):
        self.periodes.append((debut, fin))
        return self.sante

    def configurer(self, **options):
        return super().configurer(**{"depenses_sante": self.depenses_sante, **options})

    def bilan(self, *fichiers, jour=JOUR, mois="2026-12"):
        if fichiers:
            self.deposer(*fichiers)
        b = agent_mutuelle.bilan(mois, jour)
        self.statuts = {a["date"][8:]: a["statut"] for a in b["actes"]}
        return b

    # WTW donne la part Sécu nette de la participation forfaitaire (19,00 €), Ameli la donne avant (21,00 €)
    def test_tout_est_ok(self):
        b = self.bilan(decompte(), releve(*COMPLET))
        self.assertTrue(b["resume"].startswith("**Tout est OK**\n"), b["resume"])
        self.assertEqual(self.statuts, {"03": "OK", "05": "OK", "06": "OK"})
        self.assertEqual((b["points"], b["messages"], b["doutes"], b["manquants"]), ([], [], [], []))
        self.assertEqual((b["totaux"]["depense"], b["retenues"]), (11000, 200))      # chaque acte compté une fois
        self.assertIn("CPAM 1 sur 1, WTW 1 sur 1", b["resume"])
        self.assertEqual(b["virements_cpam"], [{"date": "2026-11-10", "montant": 5400, "statut": "recu"}])

    def test_virement_reduit_par_des_franchises(self):
        self.reponses = {("credit", 5400): {"statut": "montant_different", "centimes": 5250}}
        self.assertEqual(self.bilan(decompte(), releve(*COMPLET))["points"], [])
        self.reponses = {("credit", 5400): {"statut": "montant_different", "centimes": 5213}}
        p, = self.bilan()["points"]
        self.assertEqual((p["statut"], p["organisme"]), ("À CONTRÔLER", "CPAM"))

    def test_virement_manquant_apres_dix_jours(self):
        self.reponses = {("credit", 5400): {"statut": "absent"}}
        b = self.bilan(decompte(), releve(*COMPLET), jour="2026-11-20")
        self.assertEqual((b["points"], self.statuts["03"]), ([], "EN ATTENTE"))
        b = self.bilan(jour="2026-11-21")
        p, = b["points"]
        self.assertEqual((p["statut"], p["date"], p["montant"], p["organisme"]),
                         ("VIREMENT MANQUANT", "2026-11-10", 5400, "CPAM"))
        self.assertEqual(self.statuts, {"03": "VIREMENT MANQUANT", "05": "VIREMENT MANQUANT", "06": "OK"})
        self.assertTrue(b["resume"].startswith("**1 point à vérifier**"))
        self.assertIn("54,00 €", p["message"])
        self.assertIn("[à compléter]", p["message"])
        self.assertIn(p["message"], b["resume"])

    def test_en_attente_puis_a_reclamer(self):
        wtw = decompte([RADIO], ("60,00", "", "35,00", "20,00", "5,00"), "Virement du 12/11/2026 : 20,00 €")
        b = self.bilan(wtw, releve(*COMPLET), jour="2026-12-10")            # payé par la Sécu le 10/11 : 30 jours
        self.assertEqual((b["points"], self.statuts["03"]), ([], "EN ATTENTE"))
        self.assertIn("En attente de remboursement (moins de 30 jours) : 1", b["resume"])
        b = self.bilan(jour="2026-12-11")
        p, = b["points"]
        self.assertEqual((p["statut"], p["date"], p["montant"], p["organisme"]),
                         ("À RÉCLAMER À WTW", "2026-11-03", 3000, "WTW"))
        self.assertIn("21,00 € le 10/11/2026", p["message"])
        self.assertEqual(self.statuts["06"], "OK")                          # tiers payant : rien à réclamer
        self.assertNotIn("refus", b["resume"].lower())

    def test_rien_a_reclamer_sans_decompte_wtw(self):
        b = self.bilan(releve(*COMPLET))
        self.assertEqual((b["points"], b["manquants"]), ([], ["wtw"]))
        self.assertEqual(self.statuts["03"], "EN ATTENTE")
        self.assertIn("**Tout est OK** (contrôle partiel : décompte WTW manquant)", b["resume"])
        self.assertIn("dépose ton décompte WTW.", b["resume"])
        self.assertNotIn("dépose ton relevé", b["resume"])

    def test_remboursement_wtw_le_mois_suivant(self):
        self.deposer(releve(*COMPLET), mois="2026-11")
        b = self.bilan(decompte())
        self.assertEqual((self.statuts["03"], b["precedents"], b["points"]), ("OK", 0, []))
        self.assertEqual(agent_mutuelle.bilan("2026-11", JOUR)["totaux"]["depense"], 0)     # passé en décembre

    def test_montants_differents(self):
        autre = ligne("05/11/2026", "RADIOLOGIE", "70,00", "50,00", "70 %", "35,00")
        b = self.bilan(decompte(), releve(PAIEMENT, CONSULT_A, FORFAIT, autre))
        p, = b["points"]
        self.assertEqual((p["statut"], p["organisme"], self.statuts["05"]), ("À CONTRÔLER", "WTW", "À CONTRÔLER"))
        self.assertIn("70,00 €", p["texte"])

    def test_non_pris_en_charge_pas_une_anomalie(self):
        zero_a = ligne("03/11/2026", "SOIN", "30,00", "0,00", "0 %", "0,00")
        zero_w = rangee("03/11/2026", "CAMILLE", "Soin", "30,00", "0,00", "0,00", "0,00", "30,00")
        osteo = rangee("05/11/2026", "CAMILLE", "Soin", "50,00", "0,00", "0,00", "40,00", "10,00")
        cent = ligne("07/11/2026", "SOIN", "30,00", "30,00", "100 %", "30,00")
        b = self.bilan(decompte([zero_w, osteo], ("80,00", "", "0,00", "40,00", "40,00"), "Virement du 12/11/2026 : 40,00 €"),
                       releve("Paiement du 10/11/2026 : 30,00 €", zero_a, cent), VIDE)
        self.assertEqual((b["points"], b["doutes"]), ([], []))
        self.assertEqual(self.statuts, {"03": "OK", "05": "OK", "07": "OK"})

    def test_part_secu_absente_d_ameli(self):
        b = self.bilan(decompte(), releve("Paiement du 10/11/2026 : 35,00 €", RADIO_A))
        self.assertEqual((b["points"], self.statuts["03"]), ([], "NON VÉRIFIÉ"))     # décembre peut encore l'apporter
        p, = self.bilan(VIDE)["points"]
        self.assertEqual((p["date"], p["statut"], p["organisme"]), ("2026-11-03", "À CONTRÔLER", "CPAM"))

    def test_depense_en_banque_absente_d_ameli(self):
        self.sante = [{"date": "2026-11-04", "centimes": 3000}, {"date": "2026-11-12", "centimes": 2500},
                      {"date": "2026-11-06", "centimes": 700}, {"date": "2026-12-15", "centimes": 4000}]
        b = self.bilan(decompte(), releve(*COMPLET))
        self.assertEqual((b["points"], self.periodes), ([], []))                    # décembre pas encore couvert
        b = self.bilan(VIDE)
        p, = b["points"]
        self.assertEqual((p["statut"], p["date"], p["montant"], p["organisme"]),
                         ("À VÉRIFIER CÔTÉ SÉCU", "2026-11-12", 2500, "CPAM"))
        self.assertIn("feuille de soins", p["message"])
        self.assertEqual(self.periodes, [("2026-11-01", "2026-11-20")])      # relevé de décembre déposé le 20

    def test_une_depense_payee_deux_fois_n_est_justifiee_qu_une_fois(self):
        self.sante = [{"date": "2026-11-03", "centimes": 3000}, {"date": "2026-11-04", "centimes": 3000}]
        p, = self.bilan(decompte(), releve(*COMPLET), VIDE)["points"]
        self.assertEqual(p["date"], "2026-11-04")
        self.sante = [{"date": "2026-11-05", "centimes": 9000}]                      # deux actes de jours différents
        self.assertEqual(len(self.bilan()["points"]), 1)

    def test_depense_wtw_jamais_vue_par_ameli(self):
        zero = rangee("03/11/2026", "CAMILLE", "Consultation", "30,00", "30,00", "0,00", "0,00", "30,00")
        b = self.bilan(decompte([zero], ("30,00", "", "0,00", "0,00", "30,00"), None),
                       releve("Paiement du 10/11/2026 : 35,00 €", RADIO_A), VIDE)
        self.assertIn(("À VÉRIFIER CÔTÉ SÉCU", "2026-11-03"), [(p["statut"], p["date"]) for p in b["points"]])

    def test_agent_comptable_muet_ou_en_panne(self):
        self.deposer(decompte(), releve(*COMPLET), VIDE)
        for sante in (None, mock.Mock(side_effect=RuntimeError("CB PHARMACIE")), lambda a, b: "x", lambda a, b: [{"date": 3}]):
            self.configurer(rapprocher=None, depenses_sante=sante)
            b = self.bilan()
            self.assertEqual(b["points"], [])
            self.assertEqual(set(self.statuts.values()), {"NON VÉRIFIÉ", "OK"})        # le tiers payant n'attend rien
            self.assertIn("contrôle partiel : comptes bancaires non consultés", b["resume"])
            self.assertIn("non recherchées", b["resume"])
            self.assertNotIn("PHARMACIE", b["resume"])

    def test_secu_en_tiers_payant_seul_le_reste_est_cherche(self):
        wtw = decompte([CONSULTATION], ("30,00", "", "19,00", "9,00", "2,00"), "Virement du 12/11/2026 : 9,00 €")
        self.bilan(wtw, releve("Sommes versées à des tiers", CONSULT_A))
        self.assertEqual([(d["sens"], d["centimes"]) for d in self.demandes[-1]], [("credit", 900), ("debit", 900)])
        # 30,00 - 21,00 € versés au professionnel : WTW donne 19,00 €, participation forfaitaire déjà retirée
        self.assertEqual(self.bilan()["doutes"], [])

    def test_franchise_sur_une_ligne_a_part_ne_reduit_pas_ce_que_doit_wtw(self):
        boite = ligne("03/11/2026", "PHARMACIE", "2,00", "2,00", "65 %", "1,30")
        franchise = ligne("", "FRANCHISE", "", "", "", "-1,00")
        wtw = decompte([RADIO], ("60,00", "", "35,00", "20,00", "5,00"), "Virement du 12/11/2026 : 20,00 €")
        b = self.bilan(wtw, releve("Paiement du 10/11/2026 : 35,30 €", boite, franchise, RADIO_A))
        self.assertEqual([(p["statut"], p["montant"]) for p in b["points"]], [("À RÉCLAMER À WTW", 200)])

    def test_ok_sans_reserve_seulement_si_tout_a_ete_controle(self):
        self.deposer(decompte(), releve("Paiement du 10/11/2026 : 35,00 €", RADIO_A))
        self.assertIn("**Tout est OK** (contrôle partiel : 1 acte(s) non vérifié(s))", self.bilan()["resume"])
        self.deposer(releve(*COMPLET), VIDE)
        self.assertTrue(self.bilan()["resume"].startswith("**Tout est OK**\n"))
        self.configurer(depenses_sante=None)
        self.assertIn("(contrôle partiel : dépenses de santé des comptes non recherchées)", self.bilan()["resume"])

    def test_retenue_vue_sur_le_compte_est_dite(self):
        self.reponses = {("credit", 5400): {"statut": "montant_different", "centimes": 5250}}
        self.assertIn("1,50 € de moins que l'annonce", self.bilan(decompte(), releve(*COMPLET))["resume"])

    def test_releve_du_mois_en_cours(self):
        # relevé de décembre déposé le 20 : il ne dit rien des dix derniers jours du mois
        self.sante = [{"date": "2026-11-25", "centimes": 2500}]
        self.assertEqual(self.bilan(decompte(), releve(*COMPLET), VIDE)["points"], [])
        self.assertEqual(self.periodes, [("2026-11-01", "2026-11-20")])

    def test_un_message_par_organisme_et_rien_n_est_envoye(self):
        self.reponses = {("credit", 5400): {"statut": "absent"}, ("credit", 2900): {"statut": "absent"}}
        autre = ligne("08/11/2026", "SOIN", "45,00", "30,00", "70 %", "21,00")
        b = self.bilan(decompte(), releve(*COMPLET[:4], "Paiement du 11/11/2026 : 21,00 €", autre))
        self.assertEqual(len(b["points"]), 3)
        self.assertEqual([m["organisme"] for m in b["messages"]], ["WTW", "CPAM"])
        self.assertIn("1. ", b["messages"][0]["texte"])
        self.assertTrue(all(p["message"] and p["montant"] and p["date"] and p["organisme"] for p in b["points"]))
        self.assertIn("envoyer toi-même", b["resume"])

    def test_rien_de_sensible_ne_sort(self):
        self.reponses = {("credit", 5400): {"statut": "absent"}}
        fichiers = [releve(*COMPLET), decompte([RADIO], None, None)]
        demande = agent_mutuelle.preparer_depot(fichiers, "2026-12")
        self.assertFalse(os.path.exists(self.dossier))                      # préparer n'écrit rien
        sorties = [demande, agent_mutuelle.deposer(demande["depot"]), agent_mutuelle.bilan("2026-12", JOUR),
                   agent_mutuelle.etat(), agent_mutuelle.rappel(JOUR), agent_mutuelle.diagnostic(fichiers[0]), self.demandes]
        texte = json.dumps(sorties, ensure_ascii=False).lower()
        for mot in (*SENSIBLES, "Testville", NIR):
            self.assertNotIn(mot.lower(), texte)
        self.assertTrue(all(set(d) == {"ref", "sens", "date", "centimes"} for liste in self.demandes for d in liste))
        self.assertNotRegex(sorties[2]["notification"], r"\d,\d|€")

    def test_ancien_decompte_sans_type(self):
        self.deposer(decompte())
        donnees = stockage.lire()
        del donnees["decomptes"][0]["type"]                                 # déposé par la version précédente
        stockage.ecrire(donnees)
        self.assertEqual(self.bilan()["manquants"], ["ameli"])
        self.assertTrue(agent_mutuelle.etat()["decomptes"][0]["type"] == "wtw")


class DepotAmeliTest(Base):
    def test_ce_qui_manque_est_dit(self):
        demande = agent_mutuelle.preparer_depot([releve(*COMPLET)], "2026-12")
        self.assertIn("Relevé Ameli 1 : 3 acte(s), 1 virement(s), paiements conformes", demande["resume"])
        self.assertIn("il manque encore ton décompte WTW", demande["resume"])
        fait = agent_mutuelle.deposer(demande["depot"])
        self.assertEqual((fait["enregistres"], fait["manquants"]), (1, ["wtw"]))
        demande = agent_mutuelle.preparer_depot([decompte()], "2026-12")
        self.assertNotIn("manque", demande["resume"] + agent_mutuelle.deposer(demande["depot"])["resume"])

    def test_document_inconnu_refuse(self):
        demande = agent_mutuelle.preparer_depot([fabriquer_pdf([["Facture de téléphone de novembre", "Total 12,00 €"]])])
        self.assertFalse(demande["a_confirmer"])
        self.assertIn("ni décompte WTW ni relevé Ameli", demande["resume"])

    def test_suppression_nomme_le_document(self):
        self.deposer(releve(*COMPLET))
        ident = agent_mutuelle.etat()["decomptes"][0]["id"]
        self.assertIn("relevé mensuel Ameli", agent_mutuelle.preparer_suppression(ident)["resume"])
        agent_mutuelle.supprimer(ident)
        self.assertEqual(agent_mutuelle.etat()["decomptes"], [])


class ModeleAmeliTest(Base):
    """Présentation sans colonnes reconnues : lecture par le modèle, sur texte masqué."""
    LIGNES = [*(h.format(mois="novembre 2026") for h in HAUT_AMELI), "Paiement du 10/11/2026 : 19,00 €",
              "Consultation le 03/11/2026 payé 30,00 base 30,00 versé 21,00", "Participation forfaitaire 2,00"]
    REPONSE = {"actes": [{"ligne": 6, "date": "03/11/2026", "depense": "30,00", "base": "30,00", "secu": "21,00"}],
               "retenues": [{"ligne": 7, "montant": "-2,00"}],
               "paiements": [{"ligne": 5, "date": "10/11/2026", "montant": "19,00"}], "totaux": []}

    def lire(self, reponse):
        self.consignes = []
        self.configurer(analyser=lambda c: self.consignes.append(c) or reponse)
        self.deposer(fabriquer_pdf([self.LIGNES]))
        return stockage.lire()["decomptes"][-1]

    def test_masque_puis_controle(self):
        d = self.lire(self.REPONSE)
        envoye = self.consignes[0].split("Texte :\n")[1]
        for mot in (*SENSIBLES, "Testville", "Consultation"):
            self.assertNotIn(mot.lower(), envoye.lower())
        self.assertEqual((d["type"], d["methode"], d["doutes"], d["retenues"]), ("ameli", "modele", [], 200))
        self.assertEqual(d["actes"][0]["virement"], {"date": "2026-11-10", "montant": 1900})
        self.assertEqual(d["actes"][0]["beneficiaire"], "CAMILLE DUPONTEL")          # relu en local

    def test_valeur_inventee_ecartee(self):
        fausse = json.loads(json.dumps(self.REPONSE))
        fausse["actes"][0].update(secu="99,00", tiers_payant=True)
        d = self.lire(fausse)
        self.assertIsNone(d["actes"][0]["secu"])
        self.assertFalse(d["actes"][0]["tiers_payant"])
        self.assertIn("1 valeur(s) proposée(s) par le modèle", " ".join(d["doutes"]))


class RappelAmeliTest(Base):
    def test_deux_documents_puis_celui_qui_manque(self):
        r = agent_mutuelle.rappel("2026-12-05")
        self.assertEqual(r["texte"], "Dépose ton décompte WTW et ton relevé mensuel Ameli (site ameli : Mes paiements > "
                                     "Mes relevés mensuels)")
        agent_mutuelle.noter_rappel("2026-12-05")
        self.deposer(decompte())
        self.assertFalse(agent_mutuelle.rappel("2026-12-07")["a_envoyer"])
        r = agent_mutuelle.rappel("2026-12-08")
        self.assertEqual((r["a_envoyer"], r["manquants"]), (True, ["ameli"]))
        self.assertTrue(r["texte"].startswith("Dépose ton relevé mensuel Ameli"))
        self.assertNotIn("WTW", r["texte"])
        self.deposer(releve(*COMPLET))
        r = agent_mutuelle.rappel("2026-12-11")
        self.assertEqual((r["a_envoyer"], r["texte"]), (False, ""))

    def test_seul_le_decompte_manque(self):
        self.deposer(releve(*COMPLET))
        self.assertEqual(agent_mutuelle.rappel("2026-12-05")["texte"], "Dépose ton décompte WTW")


if __name__ == "__main__":
    unittest.main()
