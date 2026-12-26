# Branchement de l'agent mutuelle

Ce dépôt ne contient que la bibliothèque. Pour qu'elle serve depuis le téléphone, trois autres dépôts sont à compléter.
Le code ci-dessous a été essayé sur des copies d'agent-manager et d'agent-comptable (décembre 2026).

## 1. agent-comptable : chercher un mouvement

L'agent comptable n'a pas encore de fonction pour dire si un montant est passé sur les comptes. Ajouter à la fin de
`agent_comptable/suivi.py` :

```python
# ---------- recherche de mouvements, pour l'agent mutuelle ----------
FENETRES = {"credit": (1, 10), "debit": (2, 10)}      # jours acceptés avant et après la date demandée
ORGANISMES_SANTE = ("WTW", "GRAS SAVOYE", "WILLIS TOWERS")


def rechercher_mouvements(demandes):
    """Pour chaque demande {"ref", "sens" ("credit" ou "debit"), "date", "centimes"}, dit si le mouvement est dans la
    base locale : trouve, absent, montant_different (un seul candidat de santé, à un autre montant) ou non_verifie
    (comptes pas lus sur toute la période). Jamais un libellé, un compte ni un IBAN. Aucun appel à la banque."""
    lu_le = base.lire_meta("derniere_synchro")[:10]
    with base.connexion() as con:
        ops = [dict(r) for r in con.execute(
            "SELECT id, date, centimes, libelle, categorie FROM operations WHERE devise = 'EUR' ORDER BY date")]
    premiere, pris, reponses = ops[0]["date"] if ops else "", set(), []
    for d in list(demandes)[:500]:
        avant, apres = FENETRES[d["sens"]]
        jour, signe = dt.date.fromisoformat(d["date"]), 1 if d["sens"] == "credit" else -1
        debut, fin = (jour - dt.timedelta(days=avant)).isoformat(), (jour + dt.timedelta(days=apres)).isoformat()
        proches = [o for o in ops if debut <= o["date"] <= fin and o["centimes"] * signe > 0 and o["id"] not in pris]
        exactes = [o for o in proches if o["centimes"] * signe == d["centimes"]]
        if exactes:
            pris.add(exactes[0]["id"])      # une opération ne justifie qu'une demande
            reponses.append({"ref": d["ref"], "statut": "trouve"})
            continue
        if not premiere or debut < premiere or fin > lu_le:
            reponses.append({"ref": d["ref"], "statut": "non_verifie"})
            continue
        sante = [o for o in proches if (o["categorie"] == "sante" if signe < 0 else
                                        any(n in o["libelle"].upper() for n in ORGANISMES_SANTE))]
        if len(sante) == 1:
            reponses.append({"ref": d["ref"], "statut": "montant_different", "centimes": abs(sante[0]["centimes"])})
        else:
            reponses.append({"ref": d["ref"], "statut": "absent"})
    return reponses
```

Dans `agent_comptable/__init__.py`, ajouter `rechercher_mouvements` à l'import de `agent_comptable.suivi` et à
`__all__`. Le `CLAUDE.md` d'agent-comptable (règle 3 : seuls des agrégats sortent ; règle 9 : liste des fonctions) doit
autoriser cette fonction : il est protégé, c'est à Anthony de le modifier.

## 2. agent-manager : dépôt, bilan, rappels

**`requirements.txt`** (remplacer le commit par le dernier de la branche main ; mettre aussi à jour celui d'agent-comptable) :

    agent-mutuelle @ git+https://github.com/AnthonyStocko/agent-mutuelle.git@<commit>

**`configuration.py`**, dans `AGENTS` :

```python
    "mutuelle": {"nom": "Agent mutuelle", "url_env": "", "mode": "bibliotheque", "jeton": False,
                 "rechargement": "appel", "paquet": "agent_mutuelle"},
```

**`chef.py`**, `import agent_mutuelle as mutuelle` et `import notifications` en tête, puis :

```python
# ---------- agent mutuelle : remboursements santé (décomptes WTW) ----------
# Page /mutuelle seulement : ni le PDF, ni son nom, ni le bilan ne passent par la discussion, le modèle ou la mémoire.
def _enregistrer_mutuelle(nom, valeur):
    if nom != "MUTUELLE_CLE":
        raise configuration.ErreurConfiguration("Seule sa clé de chiffrement peut être enregistrée par l'agent mutuelle.")
    configuration.ecrire("mutuelle", nom, valeur)


def _analyser_mutuelle(consigne):
    """Texte déjà masqué par l'agent mutuelle (dates, montants, intitulés de colonnes)."""
    with llm.suivi("mutuelle"):
        return llm.ask_json(consigne)


def _rapprocher_mutuelle(demandes):
    configurer_comptable()
    return comptable.rechercher_mouvements(demandes)


def mutuelle_action(action, corps=None):
    """Dépôt, bilan et état. Le PDF n'est gardé ni ici ni dans un journal ; une erreur inattendue ne dit que son type."""
    corps = corps or {}
    try:
        if not configuration.active():
            raise mutuelle.ErreurMutuelle("Le coffre de configuration est fermé : l'agent mutuelle ne peut pas chiffrer.")
        mutuelle.configurer(configuration.valeurs("mutuelle"), enregistrer=_enregistrer_mutuelle,
                            analyser=_analyser_mutuelle, rapprocher=_rapprocher_mutuelle)
        if action == "preparer":
            return mutuelle.preparer_depot([files.decode(f) or {} for f in corps.get("fichiers") or []], corps.get("mois"))
        if action == "deposer":
            fait = mutuelle.deposer(corps.get("depot"))
            if fait["enregistres"]:
                try:
                    notifications.envoyer("Agent mutuelle", mutuelle.bilan(fait["mois"])["notification"], url="/mutuelle")
                except Exception as e:      # le dépôt est fait : une notification ratée ne doit pas dire le contraire
                    print(f"Agent mutuelle : bilan non notifié ({type(e).__name__})", flush=True)
            return fait
        if action == "rappel":
            r = mutuelle.rappel()
            if r["a_envoyer"] and notifications.envoyer(r["titre"], r["texte"], url="/mutuelle"):
                mutuelle.noter_rappel()
            return {"ok": True}
        return mutuelle.bilan(corps.get("mois")) if action == "bilan" else mutuelle.etat()
    except (mutuelle.ErreurMutuelle, files.ImportError_, configuration.ErreurConfiguration) as e:
        raise ValueError(str(e)) from None
    except Exception as e:
        print(f"Agent mutuelle : erreur inattendue ({type(e).__name__})", flush=True)
        raise ValueError("L'agent mutuelle a rencontré une erreur inattendue : réessaie plus tard.") from None


def mutuelle_rappel():
    """Une fois par passage du cron ; une panne ne bloque pas la surveillance."""
    try:
        mutuelle_action("rappel")
    except ValueError as e:
        print(f"Agent mutuelle : rappel non envoyé ({e})", flush=True)
```

**`app.py`** :

- dans `api_get`, avant la dernière ligne :

```python
    if path in ("/api/mutuelle/bilan", "/api/mutuelle/etat"):
        return chef.mutuelle_action(path.rsplit("/", 1)[1], {"mois": (query.get("mois") or [""])[0]})
```

- dans `api_post`, au début :

```python
    if path in ("/api/mutuelle/preparer", "/api/mutuelle/deposer"):   # page /mutuelle : ton second appui vaut confirmation
        return chef.mutuelle_action(path.rsplit("/", 1)[1], body)
```

- dans `_machine`, route `/cron/actions`, à côté de `sites.tick_en_fond()` (premier passage à 8 h 17) :

```python
                chef.mutuelle_rappel()   # « Dépose ton décompte WTW » : le 5, puis 3 relances au plus
```

- dans `do_GET`, compléter la table des pages : `"/mutuelle": "mutuelle.html"`.

**`static/mutuelle.html`** (page pour le téléphone) :

```html
<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mutuelle</title>
<style>
body{font-family:system-ui,sans-serif;max-width:560px;margin:24px auto;padding:0 16px;line-height:1.5}
button,input,label.pdf{font:inherit;display:block;width:100%;box-sizing:border-box;padding:14px;margin:10px 0;border-radius:10px;border:1px solid #888}
button{background:#4f5bd5;color:#fff;border:0}button:disabled{opacity:.5}pre{white-space:pre-wrap;font:inherit}
</style></head><body>
<h1>Mutuelle</h1>
<label class="pdf">Choisir le ou les décomptes PDF<input id="pdf" type="file" accept="application/pdf" multiple></label>
<button id="ok" hidden>Enregistrer</button>
<label>Mois du bilan<input id="mois" type="month"></label>
<button id="bilan">Voir le bilan</button>
<pre id="texte" aria-live="polite"></pre>
<p><a href="/">Retour à l'agent chef</a></p>
<script>
const $ = (id) => document.getElementById(id);
let depot = null;
const dire = (t) => { $("texte").textContent = String(t).replace(/\*\*/g, ""); };
async function api(chemin, corps) {
  const r = await fetch("/api/mutuelle/" + chemin, corps ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps) } : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || "Erreur");
  return j;
}
const lire = (f) => new Promise((ok, ko) => { const l = new FileReader(); l.onload = () => ok({ name: "decompte.pdf", mime: f.type, data: l.result.split(",")[1] }); l.onerror = ko; l.readAsDataURL(f); });
async function essayer(f) { try { await f(); } catch (e) { dire(e.message); } }
async function bilan(avant = "") { const b = await api("bilan?mois=" + encodeURIComponent($("mois").value)); dire(avant + b.resume); }
$("pdf").onchange = () => essayer(async () => {
  depot = null; $("ok").hidden = true; dire("Lecture…");
  const r = await api("preparer", { fichiers: await Promise.all([...$("pdf").files].map(lire)) });
  depot = r.depot; $("ok").hidden = !r.a_confirmer; dire(r.resume);
});
$("ok").onclick = () => essayer(async () => {
  $("ok").hidden = true; dire("Enregistrement…");
  const r = await api("deposer", { depot }); $("pdf").value = ""; $("mois").value = r.mois;
  await bilan(r.resume + "\n\n");
});
$("bilan").onclick = () => essayer(() => bilan());
</script></body></html>
```

Une requête est limitée à 15 Mo par `app.py`, soit environ 11 Mo de PDF déposés à la fois.

## 3. serveur-agents et agent-dev

- **serveur-agents** : rien à changer. La bibliothèque tourne dans le conteneur `agent-manager`, déjà joignable par
  Tailscale (port 8443) et déjà suivi par l'agent devops ; ses données vont dans `donnees/agent-manager/mutuelle/`.
- **agent-dev**, `depots.json` : le dépôt est déjà dans la liste, mais son `CLAUDE.md` n'y est pas encore protégé.
  Remplacer l'entrée par :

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
