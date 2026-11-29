"""旧库备份恢复的入库与状态流转。

设计约束：
- 恢复期间新库照常收单，本模块只读写 restore_* 表，不触碰在用业务表。
- 同一份备份（backup_no 或整包摘要相同）重复提交返回原批次，不重复入库。
- 核对可中断续跑：明细按 (batch_id, 旧号) 幂等写入，重跑只补缺。
- 只有范围、校验码、关系全部相符才整批开放查阅目录；否则置待补齐。
- 旧库未完成预检写入历史表并标记，绝不进入新库执行队列。
"""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from src.config.settings import IS_MYSQL, engine
from src.constants.restore import OPEN_STATUS, RestoreStatus
from src.models.tables import (audit, cases, restore_archives, restore_batches,
                               restore_catalog, restore_evidence,
                               restore_prechecks, restore_raw_bundles,
                               restore_signatures)
from src.services import restore_domain
from src.services.restore_domain import CheckedRecord, VerificationResult
from src.utils.time import utc_time

DETAIL_TABLES = {
    'archives': restore_archives,
    'evidence': restore_evidence,
    'signatures': restore_signatures,
    'prechecks': restore_prechecks,
}


def log(conn, actor, action, reference):
    conn.execute(audit.insert().values(
        actor=actor, action=action, reference=str(reference), created_at=utc_time()))


def _keep_existing(conn, table, identity_cols, values):
    """跨方言幂等写入：唯一键已存在则跳过。"""
    if IS_MYSQL:
        stmt = mysql_insert(table).values(**values).on_duplicate_key_update(id=table.c.id)
        conn.execute(stmt)
        return
    if not IS_MYSQL and engine.dialect.name == 'postgresql':
        stmt = postgres_insert(table).values(**values).on_conflict_do_nothing(
            index_elements=identity_cols)
        conn.execute(stmt)
        return
    # SQLite 等本地验证方言：先查存在性再插入，保持幂等语义。
    conditions = [table.c[col] == values[col] for col in identity_cols]
    exists = conn.execute(select(table.c.id).where(*conditions)).first()
    if exists is None:
        conn.execute(table.insert().values(**values))


def receive_bundle(bundle: dict, actor: str) -> dict:
    """接收备份包；结构非法抛 422，重复备份幂等返回原批次。"""
    restore_domain.parse_bundle(bundle)
    backup_no = bundle['backup_no'].strip()
    digest = restore_domain.bundle_digest(bundle)

    with engine.begin() as conn:
        existing = conn.execute(
            select(restore_batches).where(
                (restore_batches.c.backup_no == backup_no)
                | (restore_batches.c.bundle_digest == digest))
        ).mappings().first()
        if existing is not None:
            log(conn, actor, 'restore_dedup', existing['id'])
            return dict(existing)

        batch_id = conn.execute(restore_batches.insert().values(
            backup_no=backup_no,
            bundle_digest=digest,
            status=RestoreStatus.RECEIVED,
            source_name=bundle['source_name'].strip(),
            exported_at=bundle['exported_at'].strip(),
            scope=dict(bundle['scope']),
            received_by=actor,
            received_at=utc_time(),
        )).inserted_primary_key[0]
        conn.execute(restore_raw_bundles.insert().values(
            batch_id=batch_id, bundle=bundle, stored_at=utc_time()))
        log(conn, actor, 'restore_receive', batch_id)
        return _get_batch(conn, batch_id)


def verify_batch(batch_id: int, actor: str) -> dict:
    """对已收到的批次执行核对，可安全重复调用（中断续跑/重试不重复入库）。"""
    with engine.begin() as conn:
        batch = _get_batch(conn, batch_id, lock=True)
        if batch['status'] == RestoreStatus.OPEN:
            # 已开放的批次核对结论不可变，直接返回现状。
            return batch

        # 标记核对中；崩溃中断后停留在 verifying，下次调用继续。
        conn.execute(restore_batches.update().where(restore_batches.c.id == batch_id)
                     .values(status=RestoreStatus.VERIFYING))
        bundle = _reload_bundle(conn, batch_id)

    # 纯函数核对，不在事务内持有长锁。
    result = restore_domain.verify(bundle)

    with engine.begin() as conn:
        _persist_records(conn, batch_id, result)
        target_status = RestoreStatus.OPEN if result.complete else RestoreStatus.BLOCKED
        report = _build_report(result)
        updates = dict(
            status=target_status,
            report=report,
            verified_at=utc_time(),
            blocked_reason=None if result.complete else '；'.join(result.issues)[:500],
        )
        if result.complete:
            updates['opened_at'] = utc_time()
            _open_catalog(conn, batch_id, result)
        else:
            # 重跑通过时清掉旧目录；待补齐批次不保留任何开放条目。
            conn.execute(restore_catalog.delete().where(restore_catalog.c.batch_id == batch_id))
        conn.execute(restore_batches.update().where(restore_batches.c.id == batch_id).values(**updates))
        log(conn, actor,
            'restore_open' if result.complete else 'restore_blocked', batch_id)
        return _get_batch(conn, batch_id)


def list_batches() -> list[dict]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(restore_batches).order_by(restore_batches.c.id.desc()).limit(100)
        ).mappings()
        return [dict(row) for row in rows]


def seed_demo_bundles(*bundles: dict) -> None:
    """启动演示用：幂等接收并立即核对每份备份，失败不影响主业务种子。"""
    for bundle in bundles:
        try:
            batch = receive_bundle(bundle, 'demo')
            verify_batch(batch['id'], 'demo')
        except Exception:
            # 演示种子失败不应阻断 API 启动；明细已幂等，下次启动会补齐。
            pass


def list_catalog() -> list[dict]:
    """只返回已开放批次的查阅目录，待补齐批次不出现。"""
    with engine.connect() as conn:
        rows = conn.execute(
            select(restore_catalog, restore_batches.c.backup_no)
            .join(restore_batches, restore_catalog.c.batch_id == restore_batches.c.id)
            .where(restore_batches.c.status == OPEN_STATUS)
            .order_by(restore_catalog.c.id.desc()).limit(500)
        ).mappings()
        return [dict(row) for row in rows]


def get_batch_detail(batch_id: int) -> dict:
    with engine.connect() as conn:
        batch = _get_batch(conn, batch_id)
        detail = {}
        for key, table in DETAIL_TABLES.items():
            detail[key] = [dict(row) for row in conn.execute(
                select(table).where(table.c.batch_id == batch_id).order_by(table.c.id)
            ).mappings()]
        detail['catalog'] = [dict(row) for row in conn.execute(
            select(restore_catalog).where(restore_catalog.c.batch_id == batch_id)
            .order_by(restore_catalog.c.id)
        ).mappings()]
        return {'batch': batch, 'detail': detail}


def lookup_legacy_no(legacy_no: str) -> dict:
    """按旧库编号追溯：同时给出新库在用情况与已开放的恢复件。

    撞号时两边都列出，由编号前缀区分来源；在用档案仍按原号在在用模块查，
    恢复件仅来自已开放批次的查阅目录。
    """
    legacy_no = legacy_no.strip()
    if not legacy_no:
        raise HTTPException(422, '旧库编号不能为空')
    with engine.connect() as conn:
        restored = [dict(row) for row in conn.execute(
            select(restore_catalog).where(
                restore_catalog.c.legacy_no == legacy_no,
                restore_catalog.c.batch_id.in_(
                    select(restore_batches.c.id).where(
                        restore_batches.c.status == OPEN_STATUS)))
            .order_by(restore_catalog.c.id)
        ).mappings()]

        # 新库在用档案按原号（title 中保留的旧编号）检索，仅作撞号提示。
        # 转义 LIKE 通配符，保证编号里的 _、% 按字面匹配。
        escaped = legacy_no.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        active = [dict(row) for row in conn.execute(
            select(cases.c.id, cases.c.title, cases.c.author, cases.c.created_at)
            .where(cases.c.title.like(f'%{escaped}%', escape='\\'))
            .order_by(cases.c.id)
        ).mappings()]
        return {
            'legacy_no': legacy_no,
            'active_cases': active,
            'restored_entries': restored,
            'collision': bool(active and restored),
        }


# --------------------------------------------------------------------------- #
# 内部辅助
# --------------------------------------------------------------------------- #
def _get_batch(conn, batch_id: int, lock: bool = False) -> dict:
    stmt = select(restore_batches).where(restore_batches.c.id == batch_id)
    if lock:
        stmt = stmt.with_for_update(skip_locked=IS_MYSQL)
    row = conn.execute(stmt).mappings().first()
    if row is None:
        if lock and IS_MYSQL:
            # skip_locked 未取到行，说明另一事务正在核对同一批次。
            raise HTTPException(409, '该备份批次正在核对中，请稍后重试')
        raise HTTPException(404, '找不到该恢复批次')
    return dict(row)


def _reload_bundle(conn, batch_id: int) -> dict:
    """取接收时暂存的原始备份包，中断续跑不依赖调用方重传。"""
    raw = conn.execute(select(restore_raw_bundles.c.bundle).where(
        restore_raw_bundles.c.batch_id == batch_id)).scalar_one_or_none()
    if raw is None:
        raise HTTPException(409, '备份原始数据缺失，无法继续核对')
    return raw


def _persist_records(conn, batch_id: int, result: VerificationResult) -> None:
    for record in result.records['archives']:
        row = record.raw
        _keep_existing(conn, restore_archives,
                       ['batch_id', 'legacy_no'], {
            'batch_id': batch_id,
            'legacy_no': record.legacy_no,
            'title': str(row.get('title', '')),
            'payload': row.get('payload'),
            'record_digest': record.record_digest,
            'recomputed_digest': record.recomputed_digest,
            'digest_match': restore_domain.TRUE if record.digest_match else restore_domain.FALSE,
            'created_at': str(row.get('created_at', '')),
            'deleted_at': str(row.get('deleted_at', '')),
        })
    for record in result.records['evidence']:
        row = record.raw
        _keep_existing(conn, restore_evidence,
                       ['batch_id', 'legacy_evidence_no'], {
            'batch_id': batch_id,
            'legacy_evidence_no': record.legacy_no,
            'legacy_archive_no': str(row.get('legacy_archive_no', '')),
            'report': row.get('report'),
            'record_digest': record.record_digest,
            'recomputed_digest': record.recomputed_digest,
            'digest_match': restore_domain.TRUE if record.digest_match else restore_domain.FALSE,
            'signed_at': str(row.get('signed_at', '')),
        })
    for record in result.records['signatures']:
        row = record.raw
        _keep_existing(conn, restore_signatures,
                       ['batch_id', 'legacy_evidence_no'], {
            'batch_id': batch_id,
            'legacy_evidence_no': record.legacy_no,
            'signer': str(row.get('signer', '')),
            'note': str(row.get('note', '')),
            'payload': row.get('payload'),
            'record_digest': record.record_digest,
            'recomputed_digest': record.recomputed_digest,
            'digest_match': restore_domain.TRUE if record.digest_match else restore_domain.FALSE,
            'signed_at': str(row.get('signed_at', '')),
        })
    for record in result.records['prechecks']:
        row = record.raw
        _keep_existing(conn, restore_prechecks,
                       ['batch_id', 'legacy_precheck_no'], {
            'batch_id': batch_id,
            'legacy_precheck_no': record.legacy_no,
            'legacy_archive_no': str(row.get('legacy_archive_no', '')),
            'status': str(row.get('status', '')),
            'finished': restore_domain.TRUE if row.get('finished') else restore_domain.FALSE,
            'payload': row.get('payload'),
            'record_digest': record.record_digest,
            'recomputed_digest': record.recomputed_digest,
            'digest_match': restore_domain.TRUE if record.digest_match else restore_domain.FALSE,
            'created_at': str(row.get('created_at', '')),
        })


def _open_catalog(conn, batch_id: int, result: VerificationResult) -> None:
    opened_at = utc_time()
    entries = []
    for record in result.records['archives']:
        entries.append(('archive', record.legacy_no,
                        str(record.raw.get('title', record.legacy_no))))
    for record in result.records['evidence']:
        entries.append(('evidence', record.legacy_no,
                        f"证据 {record.legacy_no}"))
    for record in result.records['signatures']:
        entries.append(('signature', record.legacy_no,
                        f"签署 {record.legacy_no}"))
    # 预检只进历史，不进开放查阅目录，避免被新库当作待办接续。
    for kind, legacy_no, title in entries:
        _keep_existing(conn, restore_catalog,
                       ['batch_id', 'kind', 'legacy_no'], {
            'batch_id': batch_id, 'kind': kind, 'legacy_no': legacy_no,
            'title': title, 'detail_ref': batch_id, 'opened_at': opened_at,
        })


def _build_report(result: VerificationResult) -> dict:
    metrics = {key: result.metric(key) for key in restore_domain.SECTIONS}
    checks = []
    for section, rows in result.records.items():
        for row in rows:
            checks.append({
                '分区': section,
                '旧库编号': row.legacy_no,
                '备份校验码': row.record_digest,
                '复算校验码': row.recomputed_digest,
                '校验相符': '是' if row.digest_match else '否',
                '问题': '；'.join(row.issues) if row.issues else '',
            })
    return {
        'backup_no': result.backup_no,
        'bundle_digest': result.bundle_digest,
        'complete': result.complete,
        'metrics': metrics,
        'checks': checks,
        'issues': list(result.issues),
    }
