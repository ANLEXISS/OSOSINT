# Intégration

La version déployée propose /api/v1/cases/{case_id}/imports/observations. Le chemin de préparation ~/investigation-board-build contient core_adapter.py, core_routes.py et core_collection.py, migrations 0002–0004 et unités worker. Cette variante est disponible sous apps/investigation-board-core-overlay et se superpose à la copie de développement.

L’adaptateur préparatoire appelle validate_exchange et met les propositions en attente de décision explicite. Les imports d’observations du Board installé et les propositions Core de la variante préparatoire correspondent à deux interfaces distinctes.
