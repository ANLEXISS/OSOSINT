# Contrôles

Les fragments exposent CapabilityBoundingSet, protections de fichiers, restriction de familles d’adresses et namespaces. Le service Web Control Center ne demande aucune capacité. Son collecteur possède CAP_SYS_ADMIN, CAP_NET_ADMIN, CAP_DAC_READ_SEARCH et CAP_SYS_PTRACE. Le socket Board a un accès Unix en 0600. La liaison Tailscale du site a été retirée de cet export.
