import pytest
from scanproof.scan_progress.service import rescan_ScanStore


def test_scan_mark_is_idempotent_and_fingerprint_changes(tmp_path):
    store = rescan_ScanStore(tmp_path / 'scan.db')
    empty_fingerprint = store.fingerprint()
    mark, created = store.mark('SCA-00001', 1, 15, 1, '历史卷')
    assert created and mark.reference == 'SCA-00001'
    again, replayed = store.mark('SCA-00001', 1, 15, 1, '历史卷')
    assert not replayed and again == mark
    assert store.fingerprint() != empty_fingerprint

    second, _ = store.mark('SCA-00002', 1, 9, 2, '人事卷')
    assert [item.reference for item in store.list_marks()] == ['SCA-00001', 'SCA-00002']
    assert store.fingerprint() != empty_fingerprint
    assert second.public()['units'] == 9


def test_scan_mark_rejects_bad_controls(tmp_path):
    store = rescan_ScanStore(tmp_path / 'scan.db')
    with pytest.raises(ValueError, match='版本'):
        store.mark('SCA-00001', -1, 15, 1, '历史卷')
    with pytest.raises(ValueError, match='分钟'):
        store.mark('SCA-00001', 1, 0, 1, '历史卷')
    with pytest.raises(ValueError, match='序号'):
        store.mark('SCA-00001', 1, 15, 0, '历史卷')
    assert store.list_marks() == ()
