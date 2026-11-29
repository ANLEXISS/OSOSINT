# Reprise du développement

Le code du Control Center et du Board provient de /opt/osint. Core provient du dépôt local identifié dans le manifeste. Les références réseau proviennent du sous-répertoire documentaire tor-confinement. Les fragments systemd proviennent de /etc/systemd/system.

## Préparation isolée

1. Créer une VM Linux de développement avec Python 3.11 et des comptes de test. Pour le Board fournir FastAPI, Uvicorn, python-multipart, les dépendances de chiffrement utilisées dans board/vault.py et SQLCipher. Le manifeste tools/sqlcipher-package.json fixe la roue observée pour aarch64. Utiliser Node compatible avec le manifeste node-toolchain et le verrou npm pour le frontend.
2. Dans le frontend Board, exécuter npm ci puis npm run build. Le script prépare les ressources PDF et les mentions tierces. Pour le Control Center, le JS servi accompagne le TypeScript.
3. Instancier des bases vides via le démarrage applicatif, la migration Board 0001 et le schéma Core. Initialiser un coffre synthétique dans un répertoire privé. Le compte Board doit posséder son stockage et les fichiers d’authentification requièrent une protection distincte. La socket et les comptes de service sont décrits dans les fragments.
4. Exécuter les tests depuis chaque composant avec unittest. Pour Core, définir PYTHONPATH=src et utiliser python3 -B -m unittest discover -s tests. Pour Control Center lancer avec PYTHONPATH=app. Pour Board mettre SQLCipher à disposition du runtime de test. Consulter VALIDATION.md pour le résultat observé.
5. Faire qualifier les références réseau par un opérateur habilité avant de configurer sur la VM les namespaces, Tor, nftables, le proxy et les services. Générer localement les secrets. Valider les verdicts de filtrage, DNS et les erreurs en panne avant une migration.

La restauration de production nécessite une qualification de l’amorçage et les sauvegardes assorties des secrets opératoires. Les identités cryptographiques doivent être restaurées depuis leur dépôt sécurisé. Les scripts administratifs doivent être relus sur VM avant exécution.

Le script tools/install.py est réservé à une VM de reconstruction. Construire le frontend, installer la roue SQLCipher vérifiée dans apps/investigation-board/vendor et conserver configs/systemd dans l’arborescence du monorepo. Le script crée le compte, le coffre et le socket locaux. Une instance déjà existante exige une revue manuelle avant d’utiliser ce script. Respecter 0700 pour les données, 0750 pour le répertoire de configuration du coffre, 0640 pour son fichier d’authentification et 0600 pour la socket.

Les configurations réseau sont des références à transposer sous /opt/osint/network après examen. Leur validation dépend des scripts et chemins effectifs ainsi que des preuves privilégiées énumérées dans les problèmes connus. Le script de vérification réseau ne contient plus de sonde vers le poste d’administration original.

La variante de développement [Board–Core](apps/investigation-board-core-overlay/README.md) inclut l’adaptateur, les routes et écrans de revue, les migrations et le worker. La superposer à une copie jetable du Board pour les tests. L’export SpiderFoot comprend un candidat de diagnostic sous integrations/spiderfoot/candidates dont l’application au tag de départ a été vérifiée.

Pour vérifier l’export depuis les archives, comparer d’abord les empreintes avec INTEGRITY.sha256, extraire les deux archives dans le même répertoire temporaire, puis lancer python3 -B OSOSINT/tools/verify-export.py. Le script compare les imports aux empreintes du manifeste sans démarrer de service.
