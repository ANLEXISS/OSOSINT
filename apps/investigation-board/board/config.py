"""Local installation settings and bounded input sizes."""
import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    config_file: Path
    frontend_dir: Path
    upload_limit: int = 100 * 1024 * 1024
    archive_limit: int = 1024 * 1024 * 1024
    archive_expanded_limit: int = 2 * 1024 * 1024 * 1024
    backup_retention: int = 7

    @property
    def work_dir(self):
        return Path(os.environ.get("OIB_WORK_DIR", "/dev/shm/oib-" + str(os.getuid()) + "-" + str(os.getpid())))

    @property
    def store(self):
        return self.data_dir / 'store'

    @property
    def database(self):
        return self.store / 'board.sqlite3'

    @property
    def documents(self):
        return self.store / 'documents'

    def authentication(self):
        return json.loads(self.config_file.read_text())


def load_settings():
    root = Path(__file__).resolve().parent.parent
    return Settings(
        data_dir=Path(os.environ.get('OIB_DATA_DIR', '/srv/osint/investigation-board')),
        config_file=Path(os.environ.get('OIB_CONFIG_FILE', '/run/investigation-board-config/auth.json')),
        frontend_dir=Path(os.environ.get('OIB_FRONTEND_DIR', str(root / 'frontend' / 'dist'))),
        upload_limit=int(os.environ.get('OIB_UPLOAD_LIMIT', 100 * 1024 * 1024)),
        archive_limit=int(os.environ.get('OIB_ARCHIVE_LIMIT', 1024 * 1024 * 1024)),
        archive_expanded_limit=int(os.environ.get('OIB_ARCHIVE_EXPANDED_LIMIT', 2 * 1024 * 1024 * 1024)),
    )


settings = load_settings()
