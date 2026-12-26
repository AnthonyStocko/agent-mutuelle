# Agent mutuelle (agent-mutuelle)

Lire `README.md` avant toute modification : il fixe la mission de l'agent et ses limites. Ce fichier est protégé :
agent-dev ne le modifie pas ; le changer est une décision d'Anthony.

Règles non négociables :

1. **Dépôt public.** Aucun secret, aucune clé (même de test : elles sont générées), aucun décompte réel, aucune donnée de
   santé ni personnelle dans le code, les tests ou la documentation. Les PDF de test sont fabriqués par les tests.
2. **Rien en clair sur le disque.** PDF et détail des soins ne sont gardés qu'ici, chiffrés (AES-256-GCM,
   `stockage.py`). Pas de clé, pas d'enregistrement. Ne jamais créer une nouvelle clé si des données existent.
3. **Ce qui sort vers l'agent chef et l'agent comptable** : dates, montants, statuts et actions. Jamais la nature d'un soin,
   un bénéficiaire, un numéro, un IBAN ou un nom de fichier, y compris dans un message d'erreur ou un doute de lecture.
4. **Aucune donnée de santé** dans GitHub, un journal, une notification ou la mémoire commune. Le paquet n'écrit dans aucun
   journal et ne reprend jamais le texte d'une exception venue d'ailleurs.
5. **Modèle externe** : seulement après `masquage.py`, qui garde une liste de mots connus et masque tout le reste. Ne pas le
   remplacer par une liste de choses à cacher. Le PDF n'est jamais envoyé.
6. **Ne jamais inventer.** Une valeur illisible reste vide et donne un doute. Une valeur donnée par le modèle doit être écrite
   sur la ligne citée. En cas d'hésitation entre deux colonnes, ne pas choisir.
7. **Vocabulaire** : une dépense sans remboursement après 30 jours est « à vérifier », jamais « refusée ». Un tiers payant sans
   virement n'est pas une anomalie. Sans réponse des comptes, un mouvement est « non vérifié », jamais « absent ».
8. **Aucune connexion à witiwi.fr ni à WTW**, aucun identifiant WTW. Le paquet ne fait aucun appel réseau lui-même.
9. **Confirmation avant écriture** : `preparer_depot` et `preparer_suppression` sont sans effet ; `deposer` et `supprimer`
   sont appelées après un accord. Seul l'envoi d'un rappel est noté sans confirmation.
10. **Configuration** : donnée par l'agent chef depuis son coffre (`configurer`), jamais par un `.env`.
11. **Bibliothèque seulement** : pas de serveur, imports absolus (`from agent_mutuelle import ...`), aucun module à la racine
    en dehors des tests. Toute dépendance doit être indispensable et déclarée dans `pyproject.toml` (et `requirements.txt`).
12. **Interface de l'agent chef**, à ne pas renommer ni changer de forme : les fonctions listées dans le README.

Avant de terminer : `python -m compileall -q .` puis `python -m unittest discover -p 'test_*.py'`.
