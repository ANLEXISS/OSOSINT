# Flux réseau

Le trajet ci-dessous est déduit des fragments effectifs systemd et de la [copie documentaire du réseau](../../configs/network/reference). La présence des deux namespaces est confirmée par ip netns list. Les règles actives ne sont pas vérifiées.

```mermaid
flowchart LR
 S[Module SpiderFoot] --> C[osint-collect]
 C -->|veth et SOCKS ou redirection TCP| G[osint-tor-gw]
 C -->|DNS configuré vers la passerelle| G
 G --> T[Tor dédié]
 T --> U[slirp4netns]
 U --> R[Réseau Tor]
 R --> D[Destination]
```

Quatre scripts installés lisibles ont été comparés octet pour octet aux références exportées : osint-net, collector-entry, osint-safe-stop et web-ready. Le torrc déployé est exporté séparément. Les autres fichiers restent des références historiques.
