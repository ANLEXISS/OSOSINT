# Validation de l’export

- Core — 21 tests réussis.
- Control Center — 17 tests unitaires et scénario de persistance et d’alertes réussi sur snapshot synthétique et SQLite temporaire.
- Investigation Board — 15 tests réussis après mise à disposition de SQLCipher. La première tentative ne trouvait pas sqlcipher3 dans le sous-processus. La suite a été rejouée dans une copie de test avec le vendor local et des données synthétiques.
- Frontend Board — compilation TypeScript et Vite réussie avec le Node de préparation et des dépendances correspondant au verrou. Avertissements de directives use client dans les dépendances. Aucun build ni vendor conservé.
- DDL — exécution en SQLite temporaire des schémas exportés, 2 tables pour Control Center, 15 pour Board (y compris les tables auxiliaires SQLite), 12 pour Core. Les tests Board ont également exercé SQLCipher.
- Licences — la licence actuelle du code original, les licences OFL des polices
  et les notices de dépendances Web sont conservées. Le verrou npm déclare MIT,
  ISC, MPL-2.0, Apache-2.0, BSD-3-Clause et 0BSD. La provenance des candidats
  SpiderFoot reste non vérifiée : ils ne constituent pas une publication
  qualifiée et sont soumis à la frontière décrite dans
  [`docs/PROVENANCE.md`](docs/PROVENANCE.md).
- Contrôle ciblé des formats usuels de secrets, des URL authentifiées, des adresses spécifiques au site et des types de données exclus sur les fichiers et les blobs indexés. Les deux URL à identifiants concernent des fixtures example.org. Les clés d’authentification de production, bases, sessions et journaux sont exclus. Ce contrôle ne qualifie pas une diffusion publique de la topologie.
- Contrôles réseau et amorçage — revue statique. nftables actif non inspectable avec le compte courant, sondes postboot et online en échec, aucune qualification active rejouée.
- Variante Board–Core — 22 tests réussis sur la copie avec superposition, dont les 15 déjà présents dans le Board, et compilation du frontend réussie. Les tests supplémentaires couvrent la mise en attente, les décisions, les archives, les tâches et le garde du collecteur. Les ressources de production n’ont pas été sollicitées.
- SpiderFoot — git apply --check réussi pour le candidat de diagnostic HTTP sur sflib.py du commit amont b9c345de5b085debc7444fc10e0e26e7745df5f2. La provenance du répertoire actif reste inconnue.
- Lanceur de développement Control Center — essai HTTP sur un port éphémère avec identité synthétique. Page d’accueil, accès sans session, contrôle d’origine, connexion, état inconnu sans collecteur, protection CSRF et déconnexion vérifiés.
