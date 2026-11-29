# Sécurité Control Center

L’unité écoute en loopback, utilise TrustedHostMiddleware et un compte dédié. main.py contrôle session et origine pour les opérations modifiantes. Les credentials résolvent via le montage en lecture seule sous /run/osint-control-center-config. L’historique SQLite est distinct de la session applicative.
