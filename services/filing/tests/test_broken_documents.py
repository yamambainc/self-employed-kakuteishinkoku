"""確定した年分の控えが壊れたときの、バックアップと直し方。"""

import shutil
from typing import Any

BROKEN = "/backups/broken-documents"


def test_report_is_repaired_or_recorded_as_lost(filled: Any) -> None:
    filled.post("/filing-years/2026/finalize", {"acknowledged": []})
    [report, *_] = filled.get("/filing-years/2026/reports")["reports"]
    file = next(f for f in filled.services.documents() if f.key == report["document_id"])
    content = filled.store.objects.pop(file.object_key)
    # 確定のときに自動で取ったものから、保管場所を直す
    assert filled.post("/backups", {"name": "20990101-000000"})["problems"] == []
    assert filled.store.objects[file.object_key] == content

    shutil.rmtree(filled.settings.backup_dir)
    filled.store.objects[file.object_key] = b"x"
    assert filled.post("/backups/monthly")["excluded_count"] == 1
    [item] = filled.get(BROKEN)["items"]
    assert (item["document_id"], item["reason"]) == (file.key, "DAMAGED")
    assert filled.post(f"{BROKEN}/{file.key}/lost")["items"] == []
    lost = [f.key for f in filled.services.documents() if f.lost_at]
    assert lost == [file.key]

    filled.call("POST", BROKEN, files={"file": (file.file_name, content)})
    assert filled.store.objects[file.object_key] == content
    assert not [f for f in filled.services.documents() if f.lost_at]
    # 確定した年分の書類は、そのまま開ける
    response = filled.client.get(
        f"{filled.prefix}/filing-years/2026/reports/{report['report']}.pdf"
    )
    assert response.status_code == 200
