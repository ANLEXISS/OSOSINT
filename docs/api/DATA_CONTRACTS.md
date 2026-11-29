# Contrats de données

Le Board reçoit les DTO Pydantic de board/schemas.py et les mutations dotées d’identifiants et de versions. Core valide un document d’échange dans exchange.py. Control Center lit un instantané métrique et stocke les réglages et événements dans SQLite.
