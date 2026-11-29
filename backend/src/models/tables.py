from sqlalchemy import (JSON, Column, ForeignKey, Integer, MetaData, String,
                        Table, Text, UniqueConstraint)

schema = MetaData()
users = Table('accounts', schema,
    Column('id', Integer, primary_key=True),
    Column('username', String(40), nullable=False, unique=True),
    Column('password_hash', String(200), nullable=False),
    Column('role', String(20), nullable=False))
cases = Table('business_cases', schema,
    Column('id', Integer, primary_key=True),
    Column('slug', String(64), nullable=False, unique=True),
    Column('title', String(120), nullable=False),
    Column('payload', JSON, nullable=False),
    Column('author', String(40), nullable=False),
    Column('created_at', String(32), nullable=False))
runs = Table('business_runs', schema,
    Column('id', Integer, primary_key=True),
    Column('case_id', ForeignKey('business_cases.id'), nullable=False, index=True),
    Column('status', String(20), nullable=False, index=True),
    Column('owner', String(40), nullable=False),
    Column('attempt_token', String(36)),
    Column('started_at', String(32)),
    Column('finished_at', String(32)),
    Column('created_at', String(32), nullable=False),
    Column('error', Text))
evidence = Table('business_evidence', schema,
    Column('id', Integer, primary_key=True),
    Column('run_id', ForeignKey('business_runs.id'), nullable=False, unique=True),
    Column('report', JSON, nullable=False),
    Column('digest', String(64), nullable=False),
    Column('reviewer', String(40)),
    Column('review_note', String(500)),
    Column('reviewed_at', String(32)))
audit = Table('audit_events', schema,
    Column('id', Integer, primary_key=True),
    Column('actor', String(40), nullable=False),
    Column('action', String(32), nullable=False),
    Column('reference', String(50), nullable=False),
    Column('created_at', String(32), nullable=False))

# ---------------------------------------------------------------------------
# 旧库备份恢复模块
#
# 恢复数据与新库在用业务表物理隔离：恢复期间新库照常收单，撞号的在用档案
# 和证据仍按原号在 business_* 表中查。恢复件只保留旧库编号 legacy_no，开放
# 后经 restore_catalog 查阅，绝不写回在用表。
# ---------------------------------------------------------------------------
restore_batches = Table('restore_batches', schema,
    Column('id', Integer, primary_key=True),
    # 备份自带的唯一编号，重复提交同一份备份据此幂等识别。
    Column('backup_no', String(80), nullable=False, unique=True),
    # 备份包整体摘要（canonical 后 SHA-256），与 backup_no 双重去重。
    Column('bundle_digest', String(64), nullable=False, unique=True),
    Column('status', String(20), nullable=False, index=True),
    Column('source_name', String(160), nullable=False),
    Column('exported_at', String(32), nullable=False),
    # 备份记载的范围：四类记录各自的应到数量。
    Column('scope', JSON, nullable=False),
    # 核对结论，含逐记录校验结果与待补齐原因。
    Column('report', JSON),
    Column('blocked_reason', String(500)),
    Column('received_by', String(40), nullable=False),
    Column('received_at', String(32), nullable=False),
    Column('verified_at', String(32)),
    Column('opened_at', String(32)))

# 原始备份包暂存：核对中断后仅凭已收到的备份即可续跑，不要求调用方重传。
restore_raw_bundles = Table('restore_raw_bundles', schema,
    Column('batch_id', ForeignKey('restore_batches.id'), primary_key=True),
    Column('bundle', JSON, nullable=False),
    Column('stored_at', String(32), nullable=False))

# 恢复档案：来自旧库、已被误删的釉料档案。
restore_archives = Table('restore_archives', schema,
    Column('id', Integer, primary_key=True),
    Column('batch_id', ForeignKey('restore_batches.id'), nullable=False, index=True),
    # 旧库编号，批次内唯一；开放后据此追溯。
    Column('legacy_no', String(64), nullable=False),
    Column('title', String(160), nullable=False),
    Column('payload', JSON, nullable=False),
    Column('record_digest', String(64), nullable=False),
    Column('recomputed_digest', String(64), nullable=False),
    Column('digest_match', String(8), nullable=False),
    Column('created_at', String(32), nullable=False),
    Column('deleted_at', String(32), nullable=False),
    UniqueConstraint('batch_id', 'legacy_no', name='uq_restore_archives_no'))

# 恢复证据：旧库已签署的证据，关联旧档案编号。
restore_evidence = Table('restore_evidence', schema,
    Column('id', Integer, primary_key=True),
    Column('batch_id', ForeignKey('restore_batches.id'), nullable=False, index=True),
    Column('legacy_evidence_no', String(64), nullable=False),
    Column('legacy_archive_no', String(64), nullable=False),
    Column('report', JSON, nullable=False),
    Column('record_digest', String(64), nullable=False),
    Column('recomputed_digest', String(64), nullable=False),
    Column('digest_match', String(8), nullable=False),
    Column('signed_at', String(32), nullable=False),
    UniqueConstraint('batch_id', 'legacy_evidence_no', name='uq_restore_evidence_no'))

# 恢复签署记录：旧库对证据的复核签署。
restore_signatures = Table('restore_signatures', schema,
    Column('id', Integer, primary_key=True),
    Column('batch_id', ForeignKey('restore_batches.id'), nullable=False, index=True),
    Column('legacy_evidence_no', String(64), nullable=False),
    Column('signer', String(40), nullable=False),
    Column('note', String(500), nullable=False),
    Column('payload', JSON, nullable=False),
    Column('record_digest', String(64), nullable=False),
    Column('recomputed_digest', String(64), nullable=False),
    Column('digest_match', String(8), nullable=False),
    Column('signed_at', String(32), nullable=False),
    UniqueConstraint('batch_id', 'legacy_evidence_no', name='uq_restore_signatures_no'))

# 旧库未完成的预检：仅作历史留存，标记后不接入新库执行队列。
restore_prechecks = Table('restore_prechecks', schema,
    Column('id', Integer, primary_key=True),
    Column('batch_id', ForeignKey('restore_batches.id'), nullable=False, index=True),
    Column('legacy_precheck_no', String(64), nullable=False),
    Column('legacy_archive_no', String(64), nullable=False),
    Column('status', String(20), nullable=False),
    Column('finished', String(8), nullable=False),
    Column('payload', JSON, nullable=False),
    Column('record_digest', String(64), nullable=False),
    Column('recomputed_digest', String(64), nullable=False),
    Column('digest_match', String(8), nullable=False),
    Column('created_at', String(32), nullable=False),
    UniqueConstraint('batch_id', 'legacy_precheck_no', name='uq_restore_prechecks_no'))

# 开放查阅目录：仅整批核对通过后写入，按旧库编号可追溯。
restore_catalog = Table('restore_catalog', schema,
    Column('id', Integer, primary_key=True),
    Column('batch_id', ForeignKey('restore_batches.id'), nullable=False, index=True),
    Column('kind', String(20), nullable=False),
    Column('legacy_no', String(64), nullable=False, index=True),
    Column('title', String(160), nullable=False),
    Column('detail_ref', Integer, nullable=False),
    Column('opened_at', String(32), nullable=False),
    UniqueConstraint('batch_id', 'kind', 'legacy_no', name='uq_restore_catalog_no'))
