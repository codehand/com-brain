#!/usr/bin/env python3
"""PoC-only guard against one API stopping graph servers used by another API.

Fail the image build if the pinned Cognee source changes: this patch is not a
general-purpose monkey patch for arbitrary upstream versions.
"""

from pathlib import Path


source = Path(
    "/app/cognee/infrastructure/databases/graph/neo4j_driver/neo4j_community_adapter.py"
)
code = source.read_text()
old_import = "from typing import Any\n"
old_close = (
    "    async def close(self) -> None:\n"
    "        await super().close()\n"
    "        await get_container_manager().stop_container_for_url(self._community_bolt_url)\n"
)
if code.count(old_import) != 1 or code.count(old_close) != 1:
    raise SystemExit("Pinned Cognee community adapter changed; review PoC patch")

code = code.replace(old_import, "import os\n\n" + old_import, 1)
code = code.replace(
    old_close,
    "    async def close(self) -> None:\n"
    "        await super().close()\n"
    "        if os.environ.get('NEO4J_COMMUNITY_STOP_ON_CLOSE', 'true').lower() != 'false':\n"
    "            await get_container_manager().stop_container_for_url(self._community_bolt_url)\n",
    1,
)
source.write_text(code)
