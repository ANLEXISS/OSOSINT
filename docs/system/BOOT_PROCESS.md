# Démarrage

findmnt place / sur nvme0n1p3 et /boot/efi sur nvme0n1p2. /config est sur nvme0n1p1. Aucun arbre EFI visible sous /sys/firmware. Le document /srv/osint/nvme-boot-test.md renvoie à un rapport privilégié contenant une sauvegarde de la microSD. L’origine du premier étage et du noyau au démarrage reste inconnue. Les montages NVMe ne suffisent pas à conclure à un amorçage autonome.

/proc/mtd expose une partition « loader » de 16 MiB. La présence de cette partition ne démontre pas son utilisation par le démarrage courant.

Le répertoire /boot se trouve sur le système racine NVMe dans la vue des montages. Il contient les images et initramfs 6.1.43-20-rk2312 et 6.1.84-9-rk2410. /boot/extlinux/extlinux.conf sélectionne par défaut l’entrée l0 qui pointe vers 6.1.84. Le noyau en cours est 6.1.43. L’écart rend nécessaire la vérification du menu ou du support réellement lu par le bootloader avant tout redémarrage planifié.
