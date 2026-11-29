# Architecture OSOSINT

```mermaid
flowchart LR
 A[Analyste] --> CC[Control Center]
 A --> B[Investigation Board]
 C[Collecteur métrique] --> CC
 C --> G[Passerelle Tor]
 B --> DB[Coffre SQLCipher]
 SF[SpiderFoot] --> G
 Core[Core prototype] -. échange en préparation .-> B
```

[Système](docs/system/SYSTEM_ARCHITECTURE.md) · [Réseau](docs/network/NETWORK_ARCHITECTURE.md) · [Sécurité](docs/security/THREAT_MODEL.md) · [Contrats](docs/api/INTEGRATION_MAP.md) · [Persistance](docs/database/ARCHITECTURE.md)
