"""Run the meeting HTTP contract against only its required platform tables."""
import os
from pathlib import Path

import meeting_full_probe
import meeting_postgres_probe


class WriteContract(meeting_postgres_probe.StorageRehearsal):
    @classmethod
    def migrate(cls):
        cls.bin_dir = Path(os.environ["MEETING_PROBE_BIN"]).resolve(strict=True)
        super().migrate()

    test_go_http = meeting_full_probe.FullChain.test_go_http
