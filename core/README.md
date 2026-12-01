# OSINT Core V0.1

Noyau Python et SQLite pour importer des données locales, conserver les sources et construire un graphe par dossier. Une assertion sourcée décrit ce qu'une source rapporte. Une hypothèse reste dans sa propre couche, quel que soit son statut de revue.

## Installation hors ligne sur Debian 12

Prérequis locaux : Python 3.11+, SQLite 3.37+, `python3-venv`, `python3-setuptools`, `python3-wheel` et `unshare` avec espaces de noms utilisateur et réseau autorisés. Les prérequis étaient déjà présents sur le ROCK 5 ITX. Le paquet installé ne dépend que de la bibliothèque standard.

Depuis la racine du dépôt, avec un environnement virtuel neuf :

```sh
python3 -m venv .venv
unshare -Urn env PYTHONPATH=/usr/lib/python3/dist-packages \
  .venv/bin/python -m pip wheel --disable-pip-version-check \
  --no-index --no-deps --no-build-isolation --wheel-dir dist .
unshare -Urn .venv/bin/python -m pip install --disable-pip-version-check \
  --no-index --no-deps dist/osint_core-0.1.0-py3-none-any.whl
./run-offline --help
```

`run-offline` exécute la CLI installée dans un nouvel espace de noms réseau, sans interface de sortie et sans repli. Le code ne collecte rien sur le réseau. Les URI sont des métadonnées. Le lanceur protège l'exécution du noyau sur cette machine. Il ne constitue pas un bac à sable pour exécuter des collecteurs tiers ou isoler leurs accès aux fichiers et sockets Unix.

## Démonstration reproductible

```sh
./examples/run-demo
unshare -Urn .venv/bin/python -m unittest discover -s tests -v
```

Le script repart du dossier fictif joint et crée un répertoire privé neuf sous `workspace/`. Il produit une base SQLite, un rapport d'analyse, un audit, un graphe JSON, un HTML autonome et deux exports hétérogènes séparés. Le jeu contient 14 enregistrements dont 4 assertions sourcées et 1 hypothèse. L'analyse signale une contradiction candidate sur la participation à la signature, avec une période de recouvrement inconnue.

## Utilisation

Placez `--db CHEMIN` avant la sous-commande. Le chemin par défaut est `workspace/osint-core.sqlite3`, relatif au répertoire courant.

```sh
./run-offline --db workspace/travail.sqlite3 init
./run-offline --db workspace/travail.sqlite3 case "Dossier local"
./run-offline --db workspace/travail.sqlite3 import-structured 1 examples/dossier.jsonl
./run-offline --db workspace/travail.sqlite3 analyze 1
./run-offline --db workspace/travail.sqlite3 review 1 a-registre-dirige accepted --reviewer analyste
./run-offline --db workspace/travail.sqlite3 export-pyg 1 workspace/sous-graphe.json --seed event:1 --hops 1
```

Pour mettre à niveau une base V1, créez d'abord une copie cohérente avec l'API de sauvegarde SQLite, puis exécutez `init` sur la copie et contrôlez-la avec `audit`. La migration conserve les lignes et identifiants existants et refuse les références incohérentes. Les octets absents de la V1 ne peuvent pas être reconstitués. L'installation de ce dépôt a utilisé uniquement des bases de qualification neuves ou temporaires.

- `import-normalized` conserve les types et les statuts explicitement fournis. Les dates ISO sont normalisées et une valeur d'identifiant normalisée explicite est conservée.
- `import-structured` applique un vocabulaire d'alias déterministe aux types d'entités et d'événements. Les autres types sont classés `unknown` dans ce mode. Les assertions commencent `unreviewed`.
- Les deux modes prennent du JSONL UTF-8 ordonné par dépendances. `local_file` désigne une pièce dans le répertoire du JSONL. L'import conserve les octets originaux, vérifie les SHA-256 fournis pour les pièces locales et annule le fichier entier en cas d'erreur.
- Une répétition exacte du JSONL dans le même mode et dossier renvoie `0`, même si les fichiers externes ont changé ou disparu depuis. Les octets conservés au premier import restent la référence. Un autre lot portant les mêmes clés rencontre les contraintes d'unicité. Utilisez de nouvelles clés pour déposer des versions distinctes.
- Les heures doivent comporter les secondes et un décalage explicite. Elles sont converties en UTC. Les dates seules gardent leur précision au jour. Pour une paire de bornes renseignées, utilisez la même granularité.
- `analyze` compare les identifiants normalisés et les assertions portant sur les mêmes sujet, prédicat et objet. Les résultats restent des candidats. Deux sources distinctes peuvent dépendre de la même origine. Une contradiction peut avoir une période inconnue.

Les exports et la base contiennent les données en clair. Voir
[l'architecture du Core](../docs/osint-core/ARCHITECTURE.md),
[la validation du dépôt](../VALIDATION.md) et
[les limites de publication](../docs/PROVENANCE.md).

## Interface de bureau

Sur le ROCK 5 ITX, ouvrez **OSINT Core** depuis le menu des applications (si le raccourci utilisateur est installé) ou exécutez `./open-osint-core` depuis une session graphique. Le lanceur utilise le paquet installé dans `.venv` et les composants GTK 3 et WebKitGTK 4.1 disponibles sur la machine (`python3-gi`, `gir1.2-gtk-3.0`, `gir1.2-webkit2-4.1`). La base par défaut est `workspace/osint-core.sqlite3`. Utilisez `./open-osint-core --db /chemin/vers/copiedossier.sqlite3` pour ouvrir une autre base.

L’interface reprend la feuille de style et la police locale Inter du Control Center. Dans **Dossiers et imports**, créez un dossier ou chargez l’exemple fictif, puis sélectionnez vos JSONL depuis le sélecteur de fichiers. Les pages **Sources et assertions**, **Recoupements** et **Graphe et exports** utilisent les mêmes opérations Python que la CLI. La fenêtre démarre dans un espace de noms réseau isolé et charge ses ressources depuis le paquet installé. Elle n’ouvre aucun port et respecte les permissions du compte de bureau courant.

## Échange avec Investigation Board

La commande `export-board ID sortie.json --producer UUID` produit un lot versionné destiné à la file de suggestions de la Board. Conservez un UUID de producteur propre à cette base entre les exports. Le lot conserve les identifiants natifs, la provenance, les identifiants normalisés, les dates, les revues, les paramètres d’inférence et les octets des pièces locales. Les objets reçoivent des UUID stables par dossier et genre. Le champ `revision` permet d’identifier un rejeu exact. Le raccordement de la Board est conservé dans [`apps/investigation-board-core-overlay`](../apps/investigation-board-core-overlay/README.md) et décrit dans [`docs/investigation-board/INTEGRATION.md`](../docs/investigation-board/INTEGRATION.md).
