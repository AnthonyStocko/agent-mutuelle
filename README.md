# Agent mutuelle (agent-mutuelle)

## Mission

Dire chaque mois à Anthony, à partir de ses décomptes WTW en PDF, ce qui a été remboursé, ce qui reste à sa charge et ce
qui manque.

## Ce qu'il fait

- **Rappel** : le 5 du mois, « Dépose ton décompte WTW », puis une relance tous les 3 jours, 3 au plus, jusqu'à réception.
  Il dit quand envoyer ; c'est l'agent chef qui notifie.
- **Lecture du PDF en local** : pour chaque acte, date, bénéficiaire, type, dépense, part Sécu, part mutuelle, reste à
  charge, tiers payant, date et montant du virement. Les colonnes sont reconnues à leurs intitulés.
- **Contrôles** : chaque ligne doit s'additionner, et les sommes sont comparées aux totaux du PDF. Une valeur illisible ou
  douteuse est signalée, jamais inventée ; mieux vaut un signalement de trop.
- **Pas de double compte** : un acte ou un virement présent dans deux décomptes ne compte qu'une fois. Si le remboursement
  arrive dans un décompte suivant, l'acte passe dans le mois de ce décompte.
- **Rapprochement** : l'agent comptable cherche les virements et les dépenses dans les comptes. Un virement peut regrouper
  plusieurs actes ; un tiers payant n'attend aucun virement ; plusieurs actes du même jour ont pu être payés ensemble.
- **Bilan** : total dépensé, remboursé, reste à charge, anomalies, actions à faire. Une dépense sans remboursement est « en
  attente », puis « à vérifier » après 30 jours. Un point ouvert d'un mois précédent est rappelé pendant 6 mois.
- **Secours par un modèle de langage**, si la présentation n'est pas reconnue : il ne reçoit qu'un texte masqué, et toute
  valeur qui n'est pas écrite dans le PDF est écartée.

Le « mois » est celui de la campagne pendant laquelle le décompte est déposé : du 5 au 4 du mois suivant.

## Ce qu'il ne fait jamais

- Se connecter à witiwi.fr ou à un site WTW, ni demander un identifiant WTW.
- Laisser sortir la nature d'un soin, un nom, un numéro de Sécu ou d'adhérent, un IBAN ou un PDF.
- Garder quoi que ce soit en clair sur le disque, ou enregistrer sans clé de chiffrement.
- Écrire dans un journal, notifier lui-même, écrire dans la mémoire commune.
- Dire qu'une dépense est « refusée », ou qu'un mouvement est « absent » quand les comptes n'ont pas pu être consultés.
- Enregistrer ou effacer un décompte sans l'étape « préparer », à confirmer.

Limites connues :

- La lecture n'a pas encore été essayée sur un vrai décompte WTW, seulement sur des décomptes fabriqués. Un PDF non reconnu
  n'est pas enregistré ; `diagnostic(pdf)` en donne la structure, sans donnée personnelle, pour corriger la lecture.
- Un PDF scanné ou photographié n'est pas lu.
- Une dépense de santé qui ne figure dans aucun décompte n'est pas détectée : seules celles des décomptes sont suivies.

## Qui l'appelle

L'agent chef ([agent-manager](https://github.com/AnthonyStocko/agent-manager)), et lui seul, dans son propre processus : il
n'y a ni serveur ni conteneur propre. Il fait aussi le lien avec l'agent comptable et le modèle. Le code à ajouter dans les
autres dépôts est dans [BRANCHEMENT.md](BRANCHEMENT.md).

## Interface

Chaque fonction renvoie un dictionnaire avec une clé `resume`, prête à afficher (`texte(resultat)` la renvoie). En cas de
refus, `ErreurMutuelle` est levée, avec un message prêt à afficher. Exemple complet dans `agent_mutuelle/__init__.py`.

| Fonction | Effet | Renvoie, en plus de `resume` |
|---|---|---|
| `configurer(valeurs, enregistrer, analyser, rapprocher)` | mémoire seulement | `reglages` |
| `rappel()` | aucun | `a_envoyer`, `titre`, `texte`, `mois` |
| `noter_rappel()` | retient l'envoi dans ses données | `envoyes` |
| `preparer_depot(pdfs, mois)` | **aucun** ; PDF en mémoire 15 minutes | `depot`, `a_confirmer`, `mois` |
| `deposer(depot)` | enregistre, chiffré | `enregistres`, `mois` |
| `bilan(mois)` | aucun ; interroge l'agent comptable | `totaux`, `virements`, `anomalies`, `doutes`, `actions`, `notification` |
| `etat()` | aucun | `recu`, `decomptes` (identifiant, mois, date de dépôt) |
| `preparer_suppression(id)` | **aucun** | `decompte` |
| `supprimer(id)` | efface le décompte et son PDF | `decompte` |
| `diagnostic(pdf)` | aucun | |

`rapprocher` reçoit `[{"ref", "sens", "date", "centimes"}]` et renvoie `[{"ref", "statut", "centimes"}]`, avec pour statut
`trouve`, `absent`, `montant_different` ou `non_verifie` (voir `agent_mutuelle/rapprochement.py`).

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
