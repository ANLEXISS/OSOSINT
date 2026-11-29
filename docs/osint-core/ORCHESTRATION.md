# Orchestration

/srv/osint/orchestrator-design.md constitue un élément de conception. ~/investigation-board-build contient un worker et une unité socket en préparation, exportés dans apps/investigation-board-core-overlay. Le worker obtient ses tâches par socket Unix, utilise des baux et rend des résultats soumis à validation humaine. Aucun osint-core-worker actif ou installé n’apparaît dans le relevé systemctl.
