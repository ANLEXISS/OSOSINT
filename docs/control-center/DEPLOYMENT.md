# Développement Control Center

Utiliser Python 3.11, FastAPI 0.92.0 et Uvicorn 0.17.6 observés sur Debian. Le frontend distribué est utilisable sans Node. Créer un compte, une identité de test et des répertoires d’état privés sur une VM. Voir les deux fragments systemd et ne lancer le collecteur privilégié qu’après revue de ses capacités.

Pour un essai local, lancer python3 -B apps/control-center/dev-server.py avec un utilisateur non privilégié. Saisir un mot de passe temporaire et ouvrir http://127.0.0.1:8877. Les paramètres, l’empreinte du mot de passe et l’historique sont créés sous un répertoire temporaire privé puis supprimés à l’arrêt normal. En l’absence de snapshot, le tableau affiche un état inconnu. Le lanceur ne démarre pas le collecteur. debian-packages.observed recense les versions constatées, à comparer aux paquets disponibles dans la VM de développement.
