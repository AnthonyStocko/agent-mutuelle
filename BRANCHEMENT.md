# Branchement de l'agent mutuelle

Ce dépôt ne contient que la bibliothèque. État au 27 décembre 2026 :

| Dépôt | Déjà fait | Reste à faire |
|---|---|---|
| agent-manager | dépôt, bilan, suppression, diagnostic et rappel, dans la discussion | § 2 : nouvelle version, nom des relevés Ameli masqué, deux tests, `depenses_sante` |
| agent-comptable | rien | § 1 : `rechercher_mouvements` et `depenses_sante` |
| serveur-agents | rien à changer | rien : ni variable, ni port, ni réveil nouveau |

**Ordre conseillé** : § 1, puis § 2. Le § 2 seul fonctionne déjà : sans l'agent comptable, le bilan croise Ameli et WTW, mais
les actes payés des deux côtés sont « NON VÉRIFIÉ », et ni « VIREMENT MANQUANT » ni les dépenses en banque absentes d'Ameli
ne peuvent être signalés.

Le code ci-dessous a été essayé sur des copies d'agent-manager (f59f075) et d'agent-comptable (e205dbd).

## 1. agent-comptable : chercher un mouvement et lister les dépenses de santé

L'agent comptable n'a encore aucune fonction pour cela : `budget` ne donne que des totaux par mois. Ajouter à la fin de
`agent_comptable/suivi.py` :

```python
# ---------- recherche de mouvements, pour l'agent mutuelle ----------
FENETRES = {"credit": (1, 10), "debit": (2, 10)}      # jours acceptés avant et après la date demandée
ORGANISMES_SANTE = ("WTW", "GRAS SAVOYE", "WILLIS TOWERS", "CPAM", "C.P.A.M", "ASSURANCE MALADIE", "CAISSE PRIMAIRE")
COTISATIONS_SANTE = ("MUTUELLE", "COTIS", *ORGANISMES_SANTE)      # payées à un organisme : ce ne sont pas des soins


def rechercher_mouvements(demandes):
    """Pour chaque demande {"ref", "sens" ("credit" ou "debit"), "date", "centimes"}, dit si le mouvement est dans la
    base locale : trouve, absent, montant_different (un seul candidat de santé, à un autre montant) ou non_verifie
    (comptes pas lus sur toute la période). Jamais un libellé, un compte ni un IBAN. Aucun appel à la banque."""
    lu_le = base.lire_meta("derniere_synchro")[:10]
    with base.connexion() as con:
        ops = [dict(r) for r in con.execute(
            "SELECT id, date, centimes, libelle, categorie FROM operations WHERE devise = 'EUR' ORDER BY date")]
    demandes, premiere, pris, reponses = list(demandes)[:500], ops[0]["date"] if ops else "", set(), {}

    def proches(d):
        avant, apres = FENETRES[d["sens"]]
        jour, signe = dt.date.fromisoformat(d["date"]), 1 if d["sens"] == "credit" else -1
        debut, fin = (jour - dt.timedelta(days=avant)).isoformat(), (jour + dt.timedelta(days=apres)).isoformat()
        return debut, fin, signe, [o for o in ops if debut <= o["date"] <= fin and o["centimes"] * signe > 0
                                   and o["id"] not in pris]

    # Montants exacts d'abord : le virement de la CPAM ne doit pas passer pour celui de WTW, d'un autre montant
    for d in demandes:
        _, _, signe, candidates = proches(d)
        exacte = next((o for o in candidates if o["centimes"] * signe == d["centimes"]), None)
        if exacte:
            pris.add(exacte["id"])          # une opération ne justifie qu'une demande
            reponses[d["ref"]] = {"ref": d["ref"], "statut": "trouve"}
    for d in demandes:
        if d["ref"] in reponses:
            continue
        debut, fin, signe, candidates = proches(d)
        sante = [o for o in candidates if (o["categorie"] == "sante" if signe < 0 else
                                           any(n in o["libelle"].upper() for n in ORGANISMES_SANTE))]
        if not premiere or debut < premiere or fin > lu_le:
            reponses[d["ref"]] = {"ref": d["ref"], "statut": "non_verifie"}
        elif len(sante) == 1:
            reponses[d["ref"]] = {"ref": d["ref"], "statut": "montant_different", "centimes": abs(sante[0]["centimes"])}
        else:
            reponses[d["ref"]] = {"ref": d["ref"], "statut": "absent"}
    return [reponses[d["ref"]] for d in demandes]


def depenses_sante(debut, fin):
    """Dépenses de santé des comptes entre deux dates (« AAAA-MM-JJ ») : [{"date", "centimes"}], sans libellé ni compte ;
    None si les comptes n'ont pas été lus jusqu'à la fin. Les cotisations de mutuelle, rangées elles aussi dans « sante »,
    sont écartées. Aucun appel à la banque."""
    if base.lire_meta("derniere_synchro")[:10] < fin:
        return None
    with base.connexion() as con:
        ops = con.execute("SELECT date, centimes, libelle FROM operations WHERE devise = 'EUR' AND categorie = 'sante' "
                          "AND centimes < 0 AND date BETWEEN ? AND ? ORDER BY date", (debut, fin)).fetchall()
    return [{"date": o["date"], "centimes": -o["centimes"]} for o in ops
            if not any(n in o["libelle"].upper() for n in COTISATIONS_SANTE)]
```

Dans `agent_comptable/__init__.py`, ajouter `depenses_sante` et `rechercher_mouvements` à l'import de
`agent_comptable.suivi` et à `__all__`.

Dans son `README.md`, sous la ligne `agent_comptable.alertes()`, ajouter ces deux lignes. Sans elles, son test
`test_claude_md_et_readme` échoue et la modification est rejetée :

```text
agent_comptable.rechercher_mouvements(demandes)   # agent mutuelle : [{"ref", "statut"}], sans libellé
agent_comptable.depenses_sante(debut, fin)        # agent mutuelle : [{"date", "centimes"}], sans libellé, ou None
```

**Incompatibilité à trancher par Anthony** : le `CLAUDE.md` d'agent-comptable interdit de sortir une opération (règle 3) et fixe
la liste des fonctions (règle 9). `depenses_sante` donne la date et le montant de dépenses, sans rien d'autre. Ce fichier est
protégé. Texte proposé, à ajouter à la fin de la règle 3 :

> Exception, pour le seul agent mutuelle : `rechercher_mouvements` (un mouvement est-il passé ?) et `depenses_sante` (date et
> montant des dépenses de santé). Jamais un libellé, un compte ni un IBAN, et jamais vers un modèle.

et à la règle 9 : `rechercher_mouvements`, `depenses_sante`.

Limites côté comptes : seules les dépenses classées « sante » sont vues, et l'historique lu à la première connexion est de
90 jours.

## 2. agent-manager : passer à la nouvelle version

Tout le reste du branchement est déjà en place et reste compatible : mêmes fonctions, mêmes clés, clés ajoutées seulement.

**`requirements.txt`** : remplacer le commit d'agent-mutuelle par le dernier de sa branche `main`, et celui d'agent-comptable
après le § 1. **Tant que ce n'est pas fait, la version en service reste l'ancienne.**

**`chef.py`**, à changer en même temps que le commit :

- le nom d'un relevé Ameli doit être masqué comme celui d'un décompte. Sans cela, il partirait au modèle et resterait dans la
  discussion (`(?!or)` évite « améliore mon CV ») :

```python
_DECOMPTE = re.compile(r"mutuelle|wtw|decompte|ameli(?!or)|cpam|releve|rembours|assurance maladie")
```

- dans `configurer_mutuelle`, remplacer l'appel à `mutuelle.configurer` :

```python
    mutuelle.configurer(valeurs, enregistrer=_enregistrer_mutuelle, analyser=_analyser_mutuelle,
                        rapprocher=_rapprocher_mutuelle if hasattr(comptable, "rechercher_mouvements") else None,
                        depenses_sante=_depenses_sante_mutuelle if hasattr(comptable, "depenses_sante") else None)
```

- et, au-dessus de `configurer_mutuelle` :

```python
def _depenses_sante_mutuelle(debut, fin):
    """Dépenses de santé vues sur les comptes, pour trouver celles qu'Ameli ne connaît pas : dates et montants seulement."""
    configurer_comptable()
    return comptable.depenses_sante(debut, fin)
```

- consigne `"mutuelle_deposer"` : « la pièce jointe est un décompte de remboursements santé en PDF (mutuelle, WTW) **ou un
  relevé mensuel Ameli (Assurance Maladie, CPAM)** qu'elle dépose ou veut faire analyser. » ;
- consigne `"mutuelle_consulter"` : ajouter « ou ce qu'il faut réclamer à WTW ou à la CPAM » ;
- réponse à une pièce jointe sans message : « le déposer comme décompte de mutuelle **ou relevé Ameli** (PDF) ».

**`consignes.py`** : dans l'expression de la famille `"mutuelle"`, ajouter `ameli(?!or)|cpam|assurance maladie|` ; dans
`"mutuelle_deposer"`, ajouter « ou un relevé mensuel Ameli ».

**`test_agent_mutuelle.py`** : deux tests de `RappelTest` fixent l'ancien rappel et échoueront avec la nouvelle version.

- `test_le_5_puis_trois_relances_au_plus`, texte attendu :

```python
        self.assertEqual(set(self.envois), {("mutuelle", "Agent mutuelle", "Dépose ton décompte WTW et ton relevé mensuel "
                                             "Ameli (site ameli : Mes paiements > Mes relevés mensuels)")})
```

- `test_arret_des_reception` : le décompte WTW seul n'arrête plus les relances, elles continuent pour le relevé Ameli.
  Remplacer sa dernière ligne :

```python
        self.assertTrue(self.le("2027-02-08"))         # le relevé Ameli manque encore
        self.assertTrue(self.envois[-1][2].startswith("Dépose ton relevé mensuel Ameli"))
        releve = fabriquer_pdf(["L'Assurance Maladie", "Relevé mensuel - janvier 2027", "Aucun paiement"])
        with mock.patch.object(chef, "_mois_mutuelle", lambda mois: "2027-02"):
            self.dire("Voici mon relevé Ameli", releve, action="mutuelle_deposer")
            self.dire("oui")
        self.assertFalse(self.le("2027-02-11"))
```

**Documentation** : `README.md` (section « Agent mutuelle »), `ARCHITECTURE.md` et `DECISIONS.md` parlent encore du seul
décompte WTW.

Rien d'autre à prévoir : les deux PDF se déposent l'un après l'autre (un par message), et les messages pour WTW ou la CPAM
arrivent dans le texte du bilan, à copier. **Aucun envoi n'est branché, à dessein.**

## 3. agent-dev

`depots.json` : ce dépôt y est déjà, mais son `CLAUDE.md` n'y est pas protégé (aucun `interdits`). Remplacer l'entrée par :

```json
  "agent-mutuelle": {
    "depot": "AnthonyStocko/agent-mutuelle",
    "nom": "Agent mutuelle",
    "interdits": [
      ".github/",
      "CLAUDE.md"
    ]
  }
```
