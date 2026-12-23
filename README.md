# English Coach — votre professeur particulier d'anglais

Application Windows légère pour apprendre l'anglais : conversation avec un professeur IA (Google Gemini), exercices de grammaire corrigés, vocabulaire en répétition espacée, lecture, écoute, prononciation, parcours personnalisé et statistiques réelles.

- **Aucune dépendance à installer** : uniquement Python (bibliothèque standard) et Microsoft Edge (déjà présent sur Windows ; Google Chrome fonctionne aussi).
- **Léger** : ~600 Ko au total, ~35 Mo de mémoire pour le serveur local, aucun modèle d'IA local.
- **Vos données restent sur votre PC** (base SQLite locale, hors du dossier de l'application).
- **Fonctionne sans clé API** : seules la conversation, la génération de contenus et la correction des réponses libres nécessitent Gemini.

## Fonctionnalités

| Section | Contenu |
|---|---|
| Accueil | Plan du jour (révisions, nouveaux mots, point faible, compétence la moins travaillée, erreurs à corriger), objectif quotidien, série de jours |
| Test de niveau | Test adaptatif A1 → C2 (grammaire, vocabulaire, lecture, écoute) au premier lancement, refaisable à tout moment |
| Mon parcours | Étapes du niveau validées par vos résultats réels, objectifs quotidiens/hebdomadaires, points faibles |
| Mes cours | Importez les photos de vos propres leçons : Gemini lit le cours (tableaux, annotations manuscrites, attentes du professeur), vous le vérifiez, puis un parcours de 4 à 7 étapes adaptatives et une évaluation finale exigeante sont construits à partir de **votre** cours |
| Conversation IA | Mode naturel (bilan à la fin) ou professeur (corrections immédiates expliquées en français), 3 personnalités, 16 sujets et jeux de rôle, aide « que répondre ? », traduction, dictée vocale, lecture audio |
| Grammaire | 15 thèmes avec fiches de règles, ~120 exercices intégrés, exercices illimités générés par l'IA (8 formats), carnet d'erreurs |
| Vocabulaire | 8 catégories (200 mots avec API, exemples, synonymes), 88 verbes irréguliers, liste personnelle, flashcards en répétition espacée (SM-2) dans les deux sens |
| Lecture | Textes de A1 à C2 avec glossaire cliquable et questions corrigées ; textes générés par l'IA (article, nouvelle, dialogue, texte scientifique, documentaire, e-mail…) |
| Écoute & oral | Dictées corrigées mot à mot, dialogues à plusieurs voix, prononciation par reconnaissance vocale |
| Statistiques | Niveau, mots retenus, exercices, taux de réussite, temps d'étude actif, courbes sur 30 jours, compétences, historique — uniquement des données réelles |
| Paramètres | Profil, objectifs, thème clair/sombre, clé et modèle Gemini, voix, export/import des données |

### Mes cours (apprendre avec ses propres leçons)

1. **Importer** : photographiez la leçon avec votre téléphone, transférez les photos sur le PC, puis déposez-les dans l'application (JPG, PNG ou WEBP, 10 pages maximum, 15 Mo par fichier). Pages réordonnables, remplaçables, supprimables, pivotables. L'application est volontairement limitée au PC (`127.0.0.1`) : elle n'est pas accessible depuis le téléphone.
2. **Analyse** : les images sont redimensionnées et compressées **sur le PC** (2000 px au plus), puis envoyées **une seule fois à Gemini**. Les zones illisibles sont signalées, jamais inventées ; les compléments proposés par l'IA sont séparés du cours.
3. **Vérifier** : corrigez les règles, exemples, exceptions et attentes détectées. Seul ce cours validé sert ensuite (sous forme de texte : les images ne sont plus renvoyées, sauf réanalyse explicite d'une page).
4. **Objectif** : niveau de langue A1 → C2, objectif, consignes du professeur (oral, contenu du prochain contrôle, points sur lesquels il a insisté), temps disponible. Le niveau règle la langue des exercices (vocabulaire, longueur, complexité) ; **les règles du cours sont toujours exigées**, quel que soit le niveau.
5. **Parcours et exercices** : 11 formats choisis selon le cours (traduction, construction de phrases, correction d'erreurs, production libre, mise en situation…). Correction détaillée : une réponse différente mais correcte est acceptée, le type d'erreur est indiqué, une correction incertaine est signalée. Étapes de remédiation ajoutées automatiquement sur les notions fragiles.
6. **Bilan** : l'objectif n'est validé que si **tous** les critères sont remplis (score pondéré par la difficulté ≥ 75 %, chaque notion ≥ 60 %, toutes les notions évaluées, production ≥ 65 %, exercices difficiles ≥ 60 %, au moins 8 exercices). Sinon, un parcours de révision ciblé est proposé.

Les photos sont stockées dans `%LOCALAPPDATA%\EnglishLearning\lessons\` (jamais dans le dépôt) et supprimées avec la leçon. Évitez de photographier des informations personnelles.

**À propos de la prononciation** : la reconnaissance vocale du navigateur indique quels mots ont été compris, ce qui est un bon indicateur d'intelligibilité. Elle **n'évalue pas l'accent** et l'application ne prétend pas le faire. Dans Edge, l'audio du micro est traité par le service en ligne de reconnaissance vocale de Microsoft.

## Installation

Prérequis : Windows 10 ou 11, **Python 3.10 ou plus récent** ([python.org](https://www.python.org/downloads/) — cocher « Add python.exe to PATH » ; l'installeur peut aussi l'installer via `winget`).

1. Récupérez le projet :
   - `git clone <adresse du dépôt> EnglishCoach`, ou
   - sur GitHub : **Code → Download ZIP**, puis extrayez l'archive (clic droit → *Extraire tout*).
2. Double-cliquez sur **`Installer.bat`** : il vérifie Python, copie l'application dans `%LOCALAPPDATA%\Programs\EnglishCoach` et crée les raccourcis **English Coach** sur le Bureau et dans le menu Démarrer.
3. Lancez **English Coach**. Le dossier téléchargé peut ensuite être supprimé.

`Desinstaller.bat` retire l'application et ses raccourcis (vos données sont conservées).

## Lancer l'application

- **Raccourci** « English Coach » (Bureau ou menu Démarrer) — méthode recommandée ;
- ou double-clic sur `EnglishCoach.pyw` ;
- ou, en ligne de commande depuis le dossier du projet : `python -m app.main` (options : `--port`, `--data-dir`, `--no-browser`).

L'interface s'ouvre dans sa propre fenêtre (mode application d'Edge). Le serveur local écoute uniquement sur `127.0.0.1` et s'arrête tout seul peu après la fermeture de la fenêtre. Au premier lancement, le dossier de données est créé automatiquement et un test de niveau construit votre parcours.

## Configurer Gemini (clé API gratuite)

1. Créez votre propre clé sur **https://aistudio.google.com/apikey** (compte Google requis).
2. Dans l'application : **Paramètres → Intelligence artificielle**, collez la clé puis **Enregistrer**. Elle est vérifiée immédiatement.

Alternative : définir la variable d'environnement `GEMINI_API_KEY` (prioritaire sur la clé enregistrée).

**Aucune clé n'est fournie avec le projet et aucune ne doit jamais y être ajoutée** : chaque utilisateur saisit la sienne dans l'application.

### Limites de Gemini à connaître
- **Quotas** : l'offre gratuite limite le nombre de requêtes par minute et par jour. En cas de dépassement, l'application l'indique (avec le délai d'attente) et le reste continue de fonctionner.
- **Saturation** : les modèles Gemini sont parfois surchargés. L'application bascule alors automatiquement vers un autre modèle Flash disponible et évite le modèle saturé pendant 5 minutes. Les quotas gratuits étant comptés par modèle, cette bascule prolonge aussi l'utilisation quand un quota est atteint.
- **Modèles** : par défaut `gemini-flash-latest` (suit le dernier modèle Flash). Un autre modèle peut être choisi dans les paramètres.
- **Fiabilité** : l'IA peut se tromper ponctuellement. Les réponses des exercices intégrés sont vérifiées localement ; seules les réponses libres non prévues sont jugées par l'IA. Si l'IA est indisponible, la réponse est marquée « à vérifier » et vous pouvez la valider vous-même.
- **Confidentialité** : avec l'offre gratuite, Google peut utiliser les échanges pour améliorer ses modèles. N'écrivez pas d'informations personnelles sensibles dans les conversations.

## Sécurité et confidentialité

**Clé API**
- Chiffrée avec la protection des données de Windows (**DPAPI**) : seule votre session Windows, sur votre PC, peut la déchiffrer. Une copie du fichier de configuration est inutilisable ailleurs.
- Stockée dans le dossier de données de l'utilisateur, **jamais dans le dossier du projet** ; une clé saisie en clair dans `config.json` est chiffrée automatiquement au démarrage suivant.
- **Jamais envoyée au navigateur** (seule une version masquée est affichée), jamais incluse dans les exports, jamais écrite dans les journaux, jamais placée dans une URL.
- Envoyée uniquement à l'API officielle de Google (`generativelanguage.googleapis.com`), en HTTPS, dans un en-tête. Le client refuse toute autre adresse et ne suit aucune redirection.

**Serveur local**
- Écoute uniquement sur `127.0.0.1` (inaccessible depuis le réseau), vérifie l'en-tête `Host`.
- Requêtes d'écriture protégées contre les sites tiers (en-tête personnalisé + vérification de l'origine) ; politique de sécurité du contenu (CSP) sur l'interface.

**Données**
- Toutes vos données (progression, conversations, mots, photos de cours, configuration) sont dans `%LOCALAPPDATA%\EnglishLearning\`, **en dehors du dépôt Git**. Le `.gitignore` exclut en plus, par sécurité, bases SQLite, sauvegardes, exports, journaux, fichiers de configuration et de clés.

**Avant de publier une modification**, vérifiez que `git status` ne liste aucun fichier de données, de configuration ou de journal, et qu'aucune clé ne figure dans le code (`git grep -nE "AIza[0-9A-Za-z_-]{35}|AQ\.[0-9A-Za-z_-]{20,}"` ne doit rien trouver). Si une clé a été publiée par erreur, **révoquez-la immédiatement** sur aistudio.google.com : la supprimer du dépôt ne suffit pas.

## Données et sauvegardes

- Emplacement : `%LOCALAPPDATA%\EnglishLearning\` (`data.db`, `config.json`, `lessons\`, `backups\`, `app.log`). Ce dossier est créé automatiquement au premier lancement.
- Une copie de sauvegarde automatique est faite chaque jour (7 dernières conservées), ainsi qu'avant tout import ou réinitialisation.
- **Paramètres → Exporter mes données** produit un fichier JSON (sans la clé API) réimportable sur un autre PC.

## Mise à jour

Au démarrage, l'application compare sa version à celle de ce dépôt. S'il en existe une plus récente, un bouton **Mettre à jour** apparaît dans la barre latérale (aussi : **Paramètres → À propos → Rechercher une mise à jour**). Rien n'est installé sans votre accord. La nouvelle version est vérifiée avant de remplacer l'ancienne, puis l'application redémarre.

Cette vérification contacte uniquement GitHub (`raw.githubusercontent.com`, `codeload.github.com`) et n'envoie aucune donnée personnelle ; elle exige que le dépôt soit public. Sans Internet, elle est ignorée.

Mise à jour manuelle : téléchargez la nouvelle version, puis relancez `Installer.bat`.

**Publier une version** : augmentez `VERSION` dans `app/config.py` avant de pousser sur `main` ; sans cela, les applications installées ne proposent rien.

 Les données, stockées séparément, sont conservées ; la version du schéma de la base est enregistrée pour permettre les migrations futures.

## Architecture

```
EnglishCoach.pyw        lanceur sans console
Installer.bat           installation et raccourcis (appelle tools/install.ps1)
app/                    serveur local Python (bibliothèque standard uniquement)
  main.py               démarrage, instance unique, ouverture de la fenêtre
  server.py             HTTP sur 127.0.0.1 uniquement, protections Host/Origin/CSRF
  core.py               logique pédagogique (parcours, niveau, plan du jour, statistiques)
  lessons.py            « Mes cours » : pages, analyse, parcours adaptatif, évaluation finale
  lesson_prompts.py     consignes et schémas Gemini propres à « Mes cours »
  updater.py            mise à jour intégrée depuis GitHub
  gemini.py             client REST Gemini (JSON structuré, erreurs, bascule de modèle)
  prompts.py            consignes et schémas envoyés à Gemini
  evaluate.py, srs.py   correction locale des réponses, répétition espacée
  db.py, config.py      SQLite, configuration et chiffrement DPAPI de la clé
  content/              contenus intégrés (grammaire, vocabulaire, textes, dictées, test de niveau)
web/                    interface (HTML/CSS/JS sans framework ni compilation)
tests/                  tests automatiques (faux serveur Gemini : aucun appel réel, aucune vraie clé)
tools/                  script d'installation
```

Pourquoi pas Electron ? Une application Electron pèse 150 Mo ou plus et embarque un navigateur complet. Ici, Edge (déjà installé) affiche l'interface en mode application ; le serveur Python ne consomme presque rien.

## Tests

```powershell
python -m unittest discover -s tests -v                          # backend
powershell -ExecutionPolicy Bypass -File tests\run_e2e.ps1       # interface complète dans Edge (nécessite Node 22+)
```

Les tests utilisent un faux serveur Gemini local et des clés factices : ils ne consomment aucun quota et n'ont besoin d'aucune clé réelle.
