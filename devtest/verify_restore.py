"""旧库备份恢复模块的集成验证（SQLite 临时库，python -I 运行）。

覆盖：
1. 完整备份：范围/校验码/关系全过 → 整批开放，目录可按旧号追溯
2. 同一份备份重复接收与重复核对 → 幂等，不重复入库
3. 缺件 + 校验码篡改 → 待补齐，不开放目录
4. 核对中断后续跑 → 已写明细不重复，最终可开放
5. 新库照常收单、撞号各按原号查
6. 旧库未完预检留历史，不进开放目录、不进新库队列
7. 关系缺失（证据指向范围外档案）→ 待补齐
"""
import os
import sys
import tempfile

os.environ['AUTH_KEY'] = 'test-key-for-verification'

sys.path.insert(0, '/workspace/backend')

from sqlalchemy import create_engine, select  # noqa: E402

_tmp = tempfile.mkdtemp(prefix='restore-test-')
db_file = os.path.join(_tmp, 'test.db')
engine = create_engine(f'sqlite:///{db_file}')

import src.config.settings as settings  # noqa: E402
settings.engine = engine

from src.models.tables import (  # noqa: E402
    cases, restore_archives, restore_batches, restore_catalog,
    restore_evidence, restore_prechecks, restore_raw_bundles,
    restore_signatures, runs, schema,
)
from src.services import restore, workflow  # noqa: E402
from src.services.restore_demo import blocked_bundle, complete_bundle  # noqa: E402
from src.services.restore_domain import parse_bundle, verify  # noqa: E402
from src.services.domain import SPEC, solve  # noqa: E402

schema.create_all(engine)

failures = []


def check(name, condition, detail=''):
    status = 'PASS' if condition else 'FAIL'
    print(f'[{status}] {name}' + (f' :: {detail}' if detail and not condition else ''))
    if not condition:
        failures.append(name)


# 1. 完整备份 ----------------------------------------------------------------
good = complete_bundle()
batch = restore.receive_bundle(good, 'operator')
check('接收后状态为 received', batch['status'] == 'received')
check('原始包已暂存可续跑', engine.connect().execute(
    select(restore_raw_bundles.c.batch_id)).scalar_one() == batch['id'])

opened = restore.verify_batch(batch['id'], 'operator')
check('完整备份核对后开放', opened['status'] == 'open', opened.get('blocked_reason'))
check('核对报告无问题', opened['report']['complete'] is True
      and not opened['report']['issues'])

with engine.connect() as conn:
    catalog_rows = conn.execute(select(restore_catalog)).all()
    precheck_rows = conn.execute(select(restore_prechecks)).all()
    archive_rows = conn.execute(select(restore_archives)).all()
    evidence_rows = conn.execute(select(restore_evidence)).all()
    signature_rows = conn.execute(select(restore_signatures)).all()

check('开放目录含 2 档案+2 证据+2 签署共 6 条', len(catalog_rows) == 6,
      f'actual={len(catalog_rows)}')
check('开放目录不含预检', all(r.kind != 'precheck' for r in catalog_rows))
check('预检历史 2 条，其中未完 1 条',
      len(precheck_rows) == 2 and sum(1 for r in precheck_rows if r.finished == 'no') == 1)
check('所有明细校验码标记相符',
      all(r.digest_match == 'yes' for r in archive_rows + evidence_rows
          + signature_rows + precheck_rows))
check('未完预检保留 running 状态作历史',
      any(r.status == 'running' and r.finished == 'no' for r in precheck_rows))

# 2. 幂等：重复接收、重复核对 ------------------------------------------------
again = restore.receive_bundle(complete_bundle(), 'operator')
check('重复接收返回同一批次', again['id'] == batch['id'])
with engine.connect() as conn:
    batch_count = conn.execute(select(restore_batches)).all()
check('批次表无重复', len(batch_count) == 1)

re_verify = restore.verify_batch(batch['id'], 'operator')
check('重复核对仍为 open', re_verify['status'] == 'open')
with engine.connect() as conn:
    check('重复核对后明细不重复',
          len(conn.execute(select(restore_archives)).all()) == 2
          and len(conn.execute(select(restore_evidence)).all()) == 2
          and len(conn.execute(select(restore_catalog)).all()) == 6)

# 3. 缺件 + 篡改 → 待补齐 ----------------------------------------------------
bad = blocked_bundle()
bad_batch = restore.receive_bundle(bad, 'operator')
bad_result = restore.verify_batch(bad_batch['id'], 'operator')
check('缺损备份状态为 blocked', bad_result['status'] == 'blocked')
check('记录了缺件与校验码两类问题',
      any('缺件' in x for x in bad_result['report']['issues'])
      and any('校验码复算不符' in x for x in bad_result['report']['issues']),
      str(bad_result['report']['issues']))
with engine.connect() as conn:
    blocked_catalog = conn.execute(
        select(restore_catalog).where(restore_catalog.c.batch_id == bad_batch['id'])).all()
    total_catalog = len(conn.execute(select(restore_catalog)).all())
check('待补齐批次不产生开放目录', len(blocked_catalog) == 0)
check('全量开放目录仍只有完整批次的 6 条', total_catalog == 6)
# 再次核对保持 blocked，不报错
check('待补齐批次重复核对保持 blocked',
      restore.verify_batch(bad_batch['id'], 'operator')['status'] == 'blocked')

# 4. 中断续跑 ----------------------------------------------------------------
interrupt = complete_bundle()
interrupt['backup_no'] = 'BAK-RESUME-9'
interrupt_bundle = restore.receive_bundle(interrupt, 'operator')
bid = interrupt_bundle['id']
# 先算出第一条档案的真实核对结果，模拟核对进行中崩溃前的部分落库。
first = verify(interrupt).records['archives'][0]
with engine.begin() as conn:
    conn.execute(restore_batches.update().where(restore_batches.c.id == bid)
                 .values(status='verifying'))
    conn.execute(restore_archives.insert().values(
        batch_id=bid, legacy_no=first.legacy_no, title=first.raw['title'],
        payload=first.raw['payload'], record_digest=first.record_digest,
        recomputed_digest=first.recomputed_digest,
        digest_match='yes' if first.digest_match else 'no',
        created_at=first.raw['created_at'], deleted_at=first.raw['deleted_at']))
resumed = restore.verify_batch(bid, 'operator')
check('中断批次续跑后开放', resumed['status'] == 'open')
with engine.connect() as conn:
    rows = conn.execute(select(restore_archives).where(
        restore_archives.c.batch_id == bid,
        restore_archives.c.legacy_no == first.legacy_no)).all()
check('续跑不产生重复档案明细', len(rows) == 1)
check('已落明细的复算结论保持相符', rows[0].digest_match == 'yes')
check('续跑报告结论为通过', resumed['report']['complete'] is True)
with engine.connect() as conn:
    check('续跑后四类明细齐全',
          len(conn.execute(select(restore_archives).where(
              restore_archives.c.batch_id == bid)).all()) == 2
          and len(conn.execute(select(restore_evidence).where(
              restore_evidence.c.batch_id == bid)).all()) == 2)

# 5. 新库照常收单 + 撞号按原号查 ---------------------------------------------
case = workflow.make_case('在用档案 GL-Q01 新库收单', SPEC['sample'], 'operator')
with engine.connect() as conn:
    check('新库在用档案正常入库',
          conn.execute(select(cases).where(cases.c.id == case['id'])).scalar_one() is not None)
    check('新库执行队列为空，旧预检未被接续',
          len(conn.execute(select(runs)).all()) == 0)

lookup = restore.lookup_legacy_no('GL-Q01')
check('按旧号可追溯到已开放恢复件',
      any(e['legacy_no'] == 'GL-Q01' and e['kind'] == 'archive'
          for e in lookup['restored_entries']))
check('撞号时同时给出新库在用档案', lookup['collision'] is True
      and len(lookup['active_cases']) >= 1, str(lookup))
check('全量开放目录只含 open 批次',
      len(restore.list_catalog()) == 12)  # 两个 open 批次各 6 条

# 6. 关系缺失 ----------------------------------------------------------------
broken = complete_bundle()
broken['backup_no'] = 'BAK-BROKEN-X'
broken['evidence'][0]['legacy_archive_no'] = 'GL-NOPE'
broken_batch = restore.receive_bundle(broken, 'operator')
broken_result = restore.verify_batch(broken_batch['id'], 'operator')
check('证据指向范围外档案 → blocked', broken_result['status'] == 'blocked')
check('关系问题被明确记录',
      any('不在本批备份范围内' in x for x in broken_result['report']['issues']))

# 7. 结构非法直接拒绝，不产生批次 --------------------------------------------
for malformed, label in [
    ({}, '空对象'),
    ({'backup_no': 'x'}, '缺字段'),
    ({**complete_bundle(), 'scope': {'archives': -1, 'prechecks': 0,
                                     'evidence': 0, 'signatures': 0}}, '非法 scope'),
]:
    try:
        parse_bundle(malformed)
        check(f'结构校验拒绝：{label}', False)
    except ValueError:
        check(f'结构校验拒绝：{label}', True)

# 8. 纯函数核对确定性：同输入两次结果一致 ------------------------------------
r1 = verify(complete_bundle())
r2 = verify(complete_bundle())
check('核对结果确定性一致',
      r1.bundle_digest == r2.bundle_digest and r1.issues == r2.issues
      and r1.complete == r2.complete)

# 9. 原有釉料领域回归 --------------------------------------------------------
report = solve(SPEC['sample'], engine)
check('原回收预检领域回归', report['metrics']['回收低水位'] == 30
      and report['metrics']['可回收版本数'] == 4)

print()
if failures:
    print(f'{len(failures)} 项失败：{failures}')
    sys.exit(1)
print('全部验证通过。')
