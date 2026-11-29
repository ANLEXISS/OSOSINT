# Passerelle Tor

osint-tor-gateway lance Tor dédié avec un torrc sous /opt/osint/network. osint-tor-uplink fournit tap0 via slirp4netns avec DNS intégré et bouclage hôte désactivés. tor@default était aussi actif. Le modèle torrc active SafeSocks et ClientRejectInternalAddresses, utilise SOCKS isolé par authentification et TransPort isolé par IP cliente. Le drop-in Control Center ajoute l’accès de supervision au contrôle Tor.

Le [torrc déployé](../../configs/network/deployed/torrc) a été lu à son chemin effectif. Il ajoute au modèle historique le socket Unix de contrôle et l’authentification par cookie. Le fichier de cookie lui-même est exclu. Pour une reconstruction du Control Center, le chemin du socket, les groupes et le répertoire RuntimeDirectory doivent correspondre au drop-in de la passerelle.
