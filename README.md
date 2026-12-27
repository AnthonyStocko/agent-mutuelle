# Agent mutuelle (agent-mutuelle)

## Mission

Dire chaque mois à Anthony, à partir de ses décomptes WTW et de ses relevés mensuels Ameli en PDF, ce qui a été remboursé
par la Sécu et par la mutuelle, ce qui reste à sa charge, ce qui manque et à qui le réclamer.

## Ce qu'il fait

- **Rappel** : le 5 du mois, il demande les deux PDF, le décompte WTW et le relevé Ameli (site ameli : Mes paiements > Mes
  relevés mensuels), puis une relance tous les 3 jours, 3 au plus. S'il n'en manque qu'un, il analyse l'autre et ne
  relance que pour celui-là. Il dit quand envoyer ; c'est l'agent chef qui notifie.
- **Type reconnu** : décompte WTW ou relevé Ameli, d'après l'émetteur et les colonnes. Un autre document est refusé.
- **Lecture du PDF en local** : pour chaque acte, date, bénéficiaire, type, dépense, part Sécu, part mutuelle, reste à
  charge, tiers payant, date et montant du virement. Les colonnes sont reconnues à leurs intitulés. Dans un relevé Ameli :
  aussi la base, le taux, et les participations forfaitaires et franchises retenues.
- **Contrôles** : chaque ligne doit s'additionner, et les sommes sont comparées aux totaux du PDF. Une valeur illisible ou
  douteuse est signalée, jamais inventée ; mieux vaut un signalement de trop.
- **Pas de double compte** : un acte ou un virement présent dans deux décomptes ne compte qu'une fois. Si le remboursement
  arrive dans un décompte suivant, l'acte passe dans le mois de ce décompte.
- **Rapprochement** : l'agent comptable cherche les virements et les dépenses dans les comptes. Un virement peut regrouper
  plusieurs actes ; un tiers payant n'attend aucun virement ; plusieurs actes du même jour ont pu être payés ensemble.
- **Croisement Ameli / WTW** par bénéficiaire, date de soin et montant. Un soin détaillé par l'un et regroupé par l'autre est
  relié par sa somme. Une correspondance qui n'est pas sûre est dite « à contrôler », jamais forcée.
- **Bilan** : « Tout est OK » ou « X points à vérifier », puis les totaux, le statut de chaque acte et, pour chaque point, le
  montant, la date, l'organisme à contacter et un message à relire. **Il n'envoie rien.** Un point ouvert d'un mois
  précédent est rappelé pendant 6 mois.
- **Secours par un modèle de langage**, si la présentation n'est pas reconnue : il ne reçoit qu'un texte masqué, et toute
  valeur qui n'est pas écrite dans le PDF est écartée.

Le « mois » est celui de la campagne pendant laquelle le PDF est déposé : du 5 au 4 du mois suivant. Un acte connu d'Ameli et
de WTW est rangé dans le mois du décompte WTW.

## Statut de chaque acte

| Statut | Quand |
|---|---|
| OK | Sécu et mutuelle ont payé, virements retrouvés ; ou rien à attendre (tiers payant, non pris en charge) |
| EN ATTENTE | payé par la Sécu depuis 30 jours au plus, pas encore par WTW ; ou virement annoncé depuis 10 jours au plus |
| À RÉCLAMER À WTW | payé par la Sécu, rien chez WTW après 30 jours, avec un décompte WTW assez récent pour le dire |
| À VÉRIFIER CÔTÉ SÉCU | dépense de santé absente d'Ameli après 30 jours, si les relevés déposés couvrent ces 30 jours |
| VIREMENT MANQUANT | remboursement annoncé, absent de la banque après 10 jours |
| À CONTRÔLER | montants différents, correspondance incertaine ou ligne mal lue |
| NON VÉRIFIÉ | payé, mais les comptes n'ont pas répondu ou le relevé Ameli manque : ce n'est pas une anomalie |

Ne sont **pas** des anomalies : un tiers payant sans virement ; une participation forfaitaire ou une franchise, même retenue
sur un remboursement suivant (écart multiple de 0,50 €, 50 € au plus) ; un acte non pris en charge par la Sécu ou par le
contrat ; un virement qui regroupe plusieurs actes ; un soin remboursé le mois suivant.

## Ce qu'il ne fait jamais

- Se connecter à witiwi.fr, à un site WTW, à ameli.fr ou à FranceConnect, demander ou garder un identifiant, ni lire un
  code reçu par mail.
- Envoyer un message à WTW ou à la CPAM : il le rédige, la personne le relit, le complète et l'envoie.
- Laisser sortir la nature d'un soin, un nom, un numéro de Sécu ou d'adhérent, un IBAN ou un PDF.
- Garder quoi que ce soit en clair sur le disque, ou enregistrer sans clé de chiffrement.
- Écrire dans un journal, notifier lui-même, écrire dans la mémoire commune.
- Dire qu'une dépense est « refusée », ou qu'un mouvement est « absent » quand les comptes n'ont pas pu être consultés.
- Enregistrer ou effacer un décompte sans l'étape « préparer », à confirmer.

Limites connues :

- La lecture n'a encore été essayée ni sur un vrai décompte WTW, ni sur un vrai relevé Ameli, seulement sur des PDF
  fabriqués. Un PDF non reconnu n'est pas enregistré ; `diagnostic(pdf)` en donne la structure, sans donnée personnelle,
  pour corriger la lecture.
- Un PDF scanné ou photographié n'est pas lu.
- Une dépense en banque absente d'Ameli n'est signalée que si l'agent comptable sait donner les dépenses de santé
  (`depenses_sante`), et une fois déposé le relevé qui couvre ses 30 jours, donc souvent le mois d'après.
- Un acte en tiers payant connu d'Ameli mais absent chez WTW n'est pas signalé.
- Le message laisse à compléter le nom, le numéro et le bénéficiaire : ces données ne sortent pas de l'agent.

## Qui l'appelle

L'agent chef ([agent-manager](https://github.com/AnthonyStocko/agent-manager)), et lui seul, dans son propre processus : il
n'y a ni serveur ni conteneur propre. Il fait aussi le lien avec l'agent comptable et le modèle. Le code à ajouter dans les
autres dépôts est dans [BRANCHEMENT.md](BRANCHEMENT.md).

## Interface

Chaque fonction renvoie un dictionnaire avec une clé `resume`, prête à afficher (`texte(resultat)` la renvoie). En cas de
refus, `ErreurMutuelle` est levée, avec un message prêt à afficher. Exemple complet dans `agent_mutuelle/__init__.py`.

| Fonction | Effet | Renvoie, en plus de `resume` |
|---|---|---|
| `configurer(valeurs, enregistrer, analyser, rapprocher, depenses_sante)` | mémoire seulement | `reglages` |
| `rappel()` | aucun | `a_envoyer`, `titre`, `texte`, `mois`, `manquants` |
| `noter_rappel()` | retient l'envoi dans ses données | `envoyes` |
| `preparer_depot(pdfs, mois)` | **aucun** ; PDF en mémoire 15 minutes | `depot`, `a_confirmer`, `mois`, `manquants` |
| `deposer(depot)` | enregistre, chiffré | `enregistres`, `mois`, `manquants` |
| `bilan(mois)` | aucun ; interroge l'agent comptable | `points`, `messages`, `actes`, `totaux`, `retenues`, `virements` (WTW), `virements_cpam`, `anomalies`, `doutes`, `actions`, `manquants`, `notification` |
| `etat()` | aucun | `recu` (décompte WTW), `manquants`, `decomptes` (identifiant, type, mois, date de dépôt) |
| `preparer_suppression(id)` | **aucun** | `decompte` |
| `supprimer(id)` | efface le décompte et son PDF | `decompte` |
| `diagnostic(pdf)` | aucun | |

`rapprocher` reçoit `[{"ref", "sens", "date", "centimes"}]` et renvoie `[{"ref", "statut", "centimes"}]`, avec pour statut
`trouve`, `absent`, `montant_different` ou `non_verifie`. `depenses_sante(debut, fin)`, facultatif, renvoie
`[{"date", "centimes"}]`. Voir `agent_mutuelle/rapprochement.py`.

Un point : `statut`, `date`, `montant` (centimes), `organisme` (« WTW », « CPAM » ou vide), `texte`, `message`, `mois`.

## Variables d'environnement

Lues dans le coffre de l'agent chef (`configurer`) ou, à défaut, dans l'environnement de son processus. Aucun `.env`.

| Variable | Rôle |
|---|---|
| `MUTUELLE_CLE` | Clé AES-256 des données. **Rien à saisir** : créée au premier besoin et rangée dans le coffre. L'effacer rend les décomptes déjà déposés illisibles. |
| `MUTUELLE_DIR` | Dossier des données chiffrées. Par défaut `DATA_DIR/mutuelle`. |
| `DATA_DIR` | Déjà réglée pour l'agent chef. |

## Développement

```bash
pip install -r requirements.txt
python -m compileall -q .
python -m unittest discover -p 'test_*.py'
```

Dépendances : `pdfminer.six` (texte et position des colonnes d'un PDF, en local) et `cryptography` (chiffrement).
