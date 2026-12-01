# Intégration

La version observée propose `/api/v1/cases/{case_id}/imports/observations`.
La variante reproductible publiée dans
[`apps/investigation-board-core-overlay`](../../apps/investigation-board-core-overlay/README.md)
contient l'adaptateur, les routes, les migrations et le worker préparés pour le
raccordement au Core. Elle doit être testée sur une copie jetable du Board ; sa
présence dans ce dépôt ne prouve pas son déploiement sur une installation réelle.

L’adaptateur préparatoire appelle validate_exchange et met les propositions en attente de décision explicite. Les imports d’observations du Board installé et les propositions Core de la variante préparatoire correspondent à deux interfaces distinctes.
