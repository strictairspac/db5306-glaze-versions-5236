"""旧库备份演示样例。

提供两份备份：
- complete：档案、预检、已签证据、签署记录关系齐全且校验码相符，核对后开放。
- blocked：证据缺件且有一条校验码被篡改，核对后停留在待补齐，不开放目录。

样例中的旧库编号刻意与新库演示档案可能撞号，用于演示"撞号各按原号查"。
"""

from src.services.restore_domain import digest_of


def _archive(legacy_no, title, payload, created_at, deleted_at):
    return {
        'legacy_no': legacy_no, 'title': title, 'payload': payload,
        'digest': digest_of(payload), 'created_at': created_at,
        'deleted_at': deleted_at,
    }


def _evidence(evidence_no, archive_no, report, signed_at):
    return {
        'legacy_evidence_no': evidence_no, 'legacy_archive_no': archive_no,
        'report': report, 'digest': digest_of(report), 'signed_at': signed_at,
    }


def _signature(evidence_no, signer, note, signed_payload, signed_at):
    return {
        'legacy_evidence_no': evidence_no, 'signer': signer, 'note': note,
        'payload': signed_payload, 'digest': digest_of(signed_payload),
        'signed_at': signed_at,
    }


def _precheck(precheck_no, archive_no, status, finished, payload, created_at):
    return {
        'legacy_precheck_no': precheck_no, 'legacy_archive_no': archive_no,
        'status': status, 'finished': finished, 'payload': payload,
        'digest': digest_of(payload), 'created_at': created_at,
    }


def complete_bundle() -> dict:
    archives = [
        _archive('GL-Q01', '青岚釉档案（旧库误删）',
                 {'formula_id': 'GL-Q01', 'recipe': '长石 60 g、石英 30 g、高岭土 10 g',
                  'note': '试烧-称料水位 30 在用版次'},
                 '2026-10-02T08:15:00+08:00', '2026-11-20T17:40:00+08:00'),
        _archive('GL-H03', '褐砂釉档案（旧库误删）',
                 {'formula_id': 'GL-H03', 'recipe': '长石 62 g、石英 26 g、高岭土 12 g',
                  'note': '水位 45/65 仍需提交 36'},
                 '2026-09-28T10:05:00+08:00', '2026-11-21T09:10:00+08:00'),
    ]
    evidence_rows = [
        _evidence('EV-7001', 'GL-Q01',
                  {'formula_id': 'GL-Q01', 'hit_commit_seq': 30, 'verdict': '可见',
                   'recipe': '长石 60 g、石英 30 g、高岭土 10 g'},
                  '2026-11-18T15:20:00+08:00'),
        _evidence('EV-7002', 'GL-H03',
                  {'formula_id': 'GL-H03', 'hit_commit_seq': 36, 'verdict': '可见',
                   'recipe': '长石 62 g、石英 26 g、高岭土 12 g'},
                  '2026-11-19T11:00:00+08:00'),
    ]
    signatures = [
        _signature('EV-7001', 'reviewer', '旧库复核：水位读数与配方一致，同意签署。',
                   {'evidence_no': 'EV-7001', 'result': 'approved'},
                   '2026-11-18T15:30:00+08:00'),
        _signature('EV-7002', 'reviewer', '旧库复核：褐砂釉版次留存依据齐全。',
                   {'evidence_no': 'EV-7002', 'result': 'approved'},
                   '2026-11-19T11:10:00+08:00'),
    ]
    prechecks = [
        # 已完成的预检，作为历史记录留存。
        _precheck('PC-5001', 'GL-Q01', 'complete', True,
                  {'head_seq': 90, 'watermark': 30, 'candidates': 1},
                  '2026-11-10T14:05:00+08:00'),
        # 旧库未完成的预检：finished=False，恢复后只作历史，不被新库接续。
        _precheck('PC-5002', 'GL-H03', 'running', False,
                  {'head_seq': 90, 'watermark': 45, 'progress': '半程中断'},
                  '2026-11-21T08:30:00+08:00'),
    ]
    return {
        'backup_no': 'BAK-2026-1121-A',
        'source_name': '旧库釉料台账·质检备份',
        'exported_at': '2026-11-21T20:00:00+08:00',
        'scope': {'archives': 2, 'prechecks': 2, 'evidence': 2, 'signatures': 2},
        'archives': archives,
        'prechecks': prechecks,
        'evidence': evidence_rows,
        'signatures': signatures,
    }


def blocked_bundle() -> dict:
    base = complete_bundle()
    bundle = {
        'backup_no': 'BAK-2026-1122-B',
        'source_name': '旧库釉料台账·质检备份（传输缺损）',
        'exported_at': '2026-11-22T20:00:00+08:00',
        # scope 声称有 3 条证据，实际只到 2 条 → 缺件；并篡改一条校验码。
        'scope': {'archives': 2, 'prechecks': 2, 'evidence': 3, 'signatures': 2},
        'archives': [dict(row) for row in base['archives']],
        'prechecks': [dict(row) for row in base['prechecks']],
        'evidence': [dict(row) for row in base['evidence']],
        'signatures': [dict(row) for row in base['signatures']],
    }
    # 模拟传输过程中报告被改动但校验码未更新。
    bundle['evidence'][1]['report']['verdict'] = '已被篡改'
    return bundle
