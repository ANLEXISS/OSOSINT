# Stockage

lsblk relève ext4 pour la racine, VFAT pour /config et /boot/efi. mmcblk1 possède trois partitions VFAT, VFAT, ext4, sans montage observé. /srv/osint distingue données, dossiers, rapports, sauvegardes et exports. Le compte d’audit ne peut pas parcourir ces répertoires.
