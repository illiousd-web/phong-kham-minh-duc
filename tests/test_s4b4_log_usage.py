from pathlib import Path

from scripts import install_health


def test_log_usage_counts_each_group_once_and_excludes_data(tmp_path):
    data = tmp_path / 'data'
    postgres = tmp_path / 'postgres' / 'log'
    service = data / 'logs' / 'service'
    journal, updates = data / 'nhatky', data / 'capnhat'
    for folder in (postgres, service, journal, updates / 'ma-cu'):
        folder.mkdir(parents=True)
    for path, size in (
        (data / 'logs' / 'server.log.1', 10), (service / 'minhduc.err.log', 20),
        (postgres / 'minhduc-2026-12-11_120000.log', 30), (journal / 'cai-dat-20261211-120000.log', 40),
        (updates / 'cap-nhat-20261211-120010.log', 50), (updates / 'ma-cu' / 'old.log', 100),
        (updates / 'ket-qua-cap-nhat.json', 100), (data / 'logs' / '.access-reserve', 100),
    ):
        path.write_bytes(b'x' * size)
    facts = {'postgres_log_dir': str(postgres)}
    assert install_health.log_usage(facts, data) == {
        'ứng dụng': 10, 'dịch vụ': 20, 'PostgreSQL': 30, 'transcript': 90,
    }
    facts['log_usage'] = install_health.log_usage(facts, data)
    report = install_health.render([], facts)
    assert 'Dung lượng nhật ký: tổng 150 byte' in report
    assert str(tmp_path) not in report


def test_postgres_rotates_by_size_and_day_with_distinct_names():
    config = (Path(__file__).resolve().parents[1] / 'deploy/postgresql/minhduc-8gb.conf').read_text()
    assert "log_rotation_age = '1d'" in config
    assert "log_rotation_size = '10MB'" in config
    assert "log_filename = 'minhduc-%Y-%m-%d_%H%M%S.log'" in config
