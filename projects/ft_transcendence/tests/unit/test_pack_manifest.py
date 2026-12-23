from uuid import UUID

from crewloom_core.contracts.shared_schemas import canonical_hash
from crewloom_core.db.packs import binding_manifest


def test_manifest_matches_canonical_v2_contract_fixture():
    manifest = binding_manifest(UUID("9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"), "TASK-01", 2, {"C-04": 2})
    assert manifest == {
        "schema_version": 2, "pool_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
        "task_node_id": "TASK-01", "requirements_revision": 2,
        "bindings": [{"node_id": "C-04", "revision": 2}],
    }
    assert canonical_hash(manifest) == "aca85da291ebc6b56eedafbbd25d1282439bc5667a427737dcabbde923eb9b22"
