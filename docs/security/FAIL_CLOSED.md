# Confinement en échec

Le code de référence prévoit filtrage et garde hôte. systemctl show rapporte exit-code et ExecMainStatus=1 pour le postboot et la sonde online, sans diagnostic causal accessible dans le journal de cette session. Classer la qualification live comme partielle. Reproduire sur machine isolée et vérifier les verdicts avant toute migration.
