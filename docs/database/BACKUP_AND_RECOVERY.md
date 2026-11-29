# Sauvegarde

Le timer Board déclenche le backup via backup_trigger.py et la route interne. config.py fixe 7 sauvegardes par défaut. Restaurer en environnement isolé en vérifiant l’accès au coffre et les pièces jointes. Les archives de cet export excluent les dossiers, bases et secrets opérationnels.
