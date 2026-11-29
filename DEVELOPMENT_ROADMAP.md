# Feuille de route

| Priorité | Composant | État observé | Travail restant |
|---|---|---|---|
| P0 | Confinement | Services actifs, deux sondes en échec | Identifier la cause et valider les règles actives sans assouplir le filtrage |
| P0 | Système et sauvegarde | Racine NVMe, coffre Board installé | Identifier la chaîne d’amorçage et tester une restauration sur support séparé |
| P1 | SpiderFoot | Installation repérée, sources restreintes | Établir le commit upstream et le patchset déployé |
| P1 | Board | Code déployé et variante Core distincte | Vérifier import, provenance et sûreté des migrations de préparation |
| P1 | Core | Prototype versionné | Qualifier le contrat et le parcours observation → validation humaine |
| P2 | Orchestration | Conception et worker de préparation repérés | Qualifier l’intégration en environnement isolé |
| P2 | Control Center | Services actifs, API de supervision implémentée | Remonter les erreurs de qualification de manière actionnable |
| P3 | Interfaces | Code accessible | Tester la navigation et les opérations sur corpus synthétique |
