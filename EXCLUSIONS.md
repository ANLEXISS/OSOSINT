# Exclusions

1. Secrets de production et configurations d’authentification sous /etc/osint.
2. Bases, fichiers d’enquête, sauvegardes, sessions, historiques et pièces jointes.
3. Rapports, captures et journaux opérationnels.
4. Sources et modifications SpiderFoot dont le contenu actif est inaccessible ou dont la correspondance upstream reste inconnue.
5. Colonnes détaillées et traces du CSV fournisseurs. Seuls les effectifs par statut sont exportés.
6. État et rapports de la copie de préparation Board–Core, scripts de déploiement et essais d’exceptions directes. Les sources Board–Core exportées sont identifiées comme préparation.
7. Environnements virtuels, node_modules, wheels, binaires SQLCipher, builds et caches. Les polices sous licence OFL et le JS servi du Control Center sont conservés avec les sources nécessaires.
8. Adresses Tailscale spécifiques retirées du socket, du code Board et de la sonde de vérification. Chemin personnel de copie de mot de passe retiré.
9. Outils de qualification live et scripts de maintenance dépendant de l’installation active, sauf références réseau retenues.
10. Archives de démarrage privilégiées, identifiants matériels et configuration hôte hors OSOSINT.

Dix catégories recensées. Le nombre exact de fichiers exclus est indéterminé, certains répertoires étant volontairement non parcourus ou inaccessibles.
