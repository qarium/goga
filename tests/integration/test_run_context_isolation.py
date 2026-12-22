"""Isolation guarantees of the shared in-container run-context scaffolding.

The ``in_container_pipeline_run_context`` fixture (``tests/integration/conftest.py``)
is the seam every end-to-end run-path suite of this zone opts into: it relocates the
fixed in-container home-path constants of the run chain into the pytest tmp tree so
no test writes the real home. A historically missed relocation once made the whole
zone pass on a machine with a writable ``/home/goga`` while failing on CI (whose
user home lives elsewhere). These tests pin the isolation property itself, so a
dropped relocation fails on ANY host, not only on the CI one.
"""

from __future__ import annotations

import sys
from pathlib import Path


class TestInContainerPipelineRunContext:
    def test_config_write_stays_in_tmp_tree(self, in_container_pipeline_run_context: Path) -> None:
        afm_config_module = sys.modules["goga.pipeline.afm_config"]

        written = afm_config_module.write_afm_config(None)

        config_path = afm_config_module._AFM_CONFIG_PATH

        assert config_path == in_container_pipeline_run_context / ".afm-home" / "config.yaml"
        assert written == config_path
        assert config_path.is_file()
