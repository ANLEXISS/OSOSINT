# Variante Board avec intégration Core

Cette arborescence contient les fichiers ajoutés ou modifiés dans la copie de préparation locale. Elle se superpose au Board exporté dans un répertoire de test. Les deux versions partagent les dépendances frontend verrouillées. Les migrations 0002 à 0004 s’appliquent aux bases de cette variante de développement.

Depuis la racine de l’export, avec Python 3.11, FastAPI, Uvicorn, la roue SQLCipher et leurs dépendances déjà préparés dans un environnement isolé :

```sh
core_source="$PWD/core"
board_dev="$(mktemp -d)"
cp -a apps/investigation-board/. "$board_dev/"
cp -a apps/investigation-board-core-overlay/{board,frontend,migrations,systemd,tests,tools} "$board_dev/"
(cd "$board_dev" && OSOSINT_CORE_SOURCE="$core_source" \
  PYTHONPATH="$core_source/src" python3 -B -m unittest discover -s tests -p 'test_core*.py')
(cd "$board_dev" && OSOSINT_CORE_SOURCE="$core_source" \
  PYTHONPATH="$core_source/src" python3 -B -m unittest discover -s tests -p test_collector_guard.py)
```

Les routes de la variante figurent dans board/core_routes.py. Le worker optionnel est séparé de la Board par un socket Unix. Son fichier de credentials sous /run/core-credentials/worker.json doit être fourni au déploiement. Les tests simulent le transport et les gardes. L’activation systemd et la collecte réelle restent à qualifier dans un environnement isolé avec les contrôles réseau requis.
