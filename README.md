# OSOSINT

Environnement local d'investigation OSINT réunissant supervision, gestion de dossiers, stockage chiffré et intégration SpiderFoot isolée par Tor.

> **Statut : export technique en développement.** Ce dépôt documente une configuration observée sur ROCK 5 ITX. Il ne constitue ni une appliance prête pour la production, ni une configuration réseau à appliquer sans qualification préalable.

## Vue d'ensemble

OSOSINT rassemble quatre blocs complémentaires :

- un **Control Center** pour la supervision locale ;
- un **Investigation Board** pour organiser les observations et les décisions ;
- un **Core** expérimental pour le traitement structuré des données ;
- une intégration **SpiderFoot** derrière une passerelle Tor dédiée.

```mermaid
flowchart LR
    Analyste --> CC[Control Center]
    Analyste --> Board[Investigation Board]
    Collecteur --> CC
    Collecteur --> Tor[Passerelle Tor]
    Board --> Vault[Coffre SQLCipher]
    SpiderFoot --> Tor
    Core -. intégration en préparation .-> Board
```

## Principes de sécurité

- Les tests utilisent uniquement des identités et des données synthétiques.
- Les secrets, bases, sessions, journaux et identités cryptographiques de production sont exclus.
- Les configurations réseau et systemd sont des références à examiner sur une VM isolée.
- Les opérations privilégiées, le filtrage réseau et la restauration de production ne sont pas qualifiés par cet export.
- L'usage d'outils OSINT doit respecter la loi, les conditions des services consultés et les autorisations applicables.

## Validation observée

Les validations documentées incluent 21 tests Core, 17 tests Control Center et 15 tests Investigation Board, ainsi qu'une compilation du frontend. Elles ont été réalisées sur l'export décrit dans [`VALIDATION.md`](VALIDATION.md) et ne prouvent pas l'aptitude à un déploiement de production.

## Commencer

Utilisez une VM Linux jetable avec Python 3.11, Node.js compatible avec les fichiers de verrouillage et SQLCipher. Ne lancez pas directement les scripts d'installation ou les fragments réseau sur une machine existante.

Le guide détaillé de reconstruction, de test et de qualification se trouve dans [`HANDOFF_TO_CODEX.md`](HANDOFF_TO_CODEX.md).

## Documentation

| Document | Contenu |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Architecture générale et liens vers les sous-systèmes |
| [`HANDOFF_TO_CODEX.md`](HANDOFF_TO_CODEX.md) | Préparation isolée, développement et tests |
| [`VALIDATION.md`](VALIDATION.md) | Résultats observés et limites de qualification |
| [`DEVELOPMENT_ROADMAP.md`](DEVELOPMENT_ROADMAP.md) | État, priorités et travaux restants |
| [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md) | Problèmes connus et points non qualifiés |
| [`MANIFEST.json`](MANIFEST.json) | Traçabilité de l'export |
| [`EXCLUSIONS.md`](EXCLUSIONS.md) | Données et ressources volontairement exclues |

## Licence

Le code original de ce dépôt est distribué sous la [PolyForm Noncommercial License 1.0.0](LICENSE). Toute utilisation commerciale, professionnelle rémunérée ou destinée à un avantage commercial nécessite une autorisation séparée du titulaire des droits.

Les dépendances, polices, outils intégrés et autres composants tiers restent soumis à leurs propres licences et notices. Des révisions historiques de `core/` ont été publiées sous MIT ; cette autorisation antérieure ne peut pas être retirée rétroactivement.
