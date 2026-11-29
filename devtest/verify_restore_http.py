"""恢复模块的 HTTP 端到端验证（FastAPI TestClient + SQLite 临时库）。"""
import os
import sys
import tempfile

os.environ['AUTH_KEY'] = 'test-key-for-http'
os.environ['SEED_DEMO'] = 'false'
os.environ['REDIS_URL'] = 'redis://127.0.0.1:6390/0'  # 不可达也不影响同步接口

sys.path.insert(0, '/workspace/backend')

from sqlalchemy import create_engine  # noqa: E402

_tmp = tempfile.mkdtemp(prefix='restore-http-')
engine = create_engine(f'sqlite:///{os.path.join(_tmp, "http.db")}')

import src.config.settings as settings  # noqa: E402
settings.engine = engine
# 隔离 Redis：用内存假对象，仅 ping/lpush 等被调用。
from src.services import security as security_mod  # noqa: E402


class _FakeCache:
    def ping(self):
        return True

    def lpush(self, *a, **k):
        return 1

    def ltrim(self, *a, **k):
        return True

    def brpop(self, *a, **k):
        return None


settings.cache = _FakeCache()
# 路由模块在导入时绑定了 settings.cache，需要替换其引用。
import src.routes.workflow as workflow_routes  # noqa: E402
workflow_routes.cache = _FakeCache()

from fastapi.testclient import TestClient  # noqa: E402
from src.main import app  # noqa: E402
from src.models.tables import schema  # noqa: E402
from src.services.security import hash_password  # noqa: E402
from src.constants.workflow import Role  # noqa: E402
from src.models.tables import users  # noqa: E402
from src.utils.time import utc_time  # noqa: E402

schema.create_all(engine)
with engine.begin() as conn:
    for role in Role:
        conn.execute(users.insert().values(
            username=role.value, role=role.value,
            password_hash=hash_password('Demo-Walkthrough-2026')))

client = TestClient(app)
failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' :: {detail}' if detail and not condition else ''))
    if not condition:
        failures.append(name)


def login(role):
    resp = client.post('/login', json={'username': role, 'password': 'Demo-Walkthrough-2026'})
    assert resp.status_code == 200, resp.text
    return {'Authorization': f"Bearer {resp.json()['token']}"}


operator_h = login('operator')
reviewer_h = login('reviewer')
viewer_h = login('viewer')

# 未认证拒绝
check('未认证访问恢复列表被拒', client.get('/restore/batches').status_code == 401)

# 样例接口
sample = client.get('/restore/sample', headers=viewer_h)
check('样例备份可读取', sample.status_code == 200 and sample.json()['backup_no'])

# viewer 不能接收
check('观察员无权接收备份',
      client.post('/restore/batches', headers=viewer_h, json={'bundle': sample.json()}).status_code == 403)

# 结构非法 → 422，不产生批次
check('结构非法备份返回 422',
      client.post('/restore/batches', headers=operator_h, json={'bundle': {}}).status_code == 422)

# 接收完整备份
resp = client.post('/restore/batches', headers=operator_h, json={'bundle': sample.json()})
check('接收备份返回 201', resp.status_code == 201, resp.text)
batch = resp.json()
bid = batch['id']
check('初始状态 received', batch['status'] == 'received')

# 重复接收同一份 → 幂等，返回同 id，不新增
dup = client.post('/restore/batches', headers=operator_h, json={'bundle': sample.json()})
check('重复备份幂等返回同批次', dup.status_code == 201 and dup.json()['id'] == bid)
listing = client.get('/restore/batches', headers=operator_h).json()
check('批次列表只有 1 条', len(listing) == 1)

# reviewer 无权发起核对
check('复核员无权发起核对',
      client.post(f'/restore/batches/{bid}/verify', headers=reviewer_h).status_code == 403)

# 发起核对 → 开放
ver = client.post(f'/restore/batches/{bid}/verify', headers=operator_h)
check('核对成功状态 open', ver.status_code == 200 and ver.json()['status'] == 'open', ver.text)
check('核对报告标记完成', ver.json()['report']['complete'] is True)

# 再次核对（重试）保持 open，无重复
ver2 = client.post(f'/restore/batches/{bid}/verify', headers=operator_h)
check('重试核对保持 open', ver2.json()['status'] == 'open')
detail = client.get(f'/restore/batches/{bid}', headers=viewer_h).json()
check('明细含 2 档案 2 证据 2 签署 2 预检',
      len(detail['detail']['archives']) == 2
      and len(detail['detail']['evidence']) == 2
      and len(detail['detail']['signatures']) == 2
      and len(detail['detail']['prechecks']) == 2)
check('开放目录 6 条且不含预检',
      len(detail['detail']['catalog']) == 6
      and all(x['kind'] != 'precheck' for x in detail['detail']['catalog']))

# 开放目录全局接口
catalog = client.get('/restore/catalog', headers=viewer_h).json()
check('全局开放目录 6 条', len(catalog) == 6)

# 按旧号追溯：先造一个撞号的新库在用档案（标题保留旧库编号）
from src.services.domain import SPEC  # noqa: E402
case_resp = client.post('/cases', headers=operator_h,
                        json={'title': '在用档案 GL-Q01', 'payload': SPEC['sample']})
check('新库照常收单（与恢复并行）', case_resp.status_code == 201, case_resp.text)
lookup = client.post('/restore/lookup', headers=viewer_h, json={'legacy_no': 'GL-Q01'}).json()
check('追溯到已开放恢复档案',
      any(e['legacy_no'] == 'GL-Q01' and e['kind'] == 'archive' for e in lookup['restored_entries']))
check('撞号并列新库在用档案', lookup['collision'] is True and len(lookup['active_cases']) == 1)

# 缺损备份 → blocked，不进目录
from src.services.restore_demo import blocked_bundle  # noqa: E402
bad = blocked_bundle()
bad_resp = client.post('/restore/batches', headers=operator_h, json={'bundle': bad})
bad_id = bad_resp.json()['id']
bad_ver = client.post(f'/restore/batches/{bad_id}/verify', headers=operator_h).json()
check('缺损备份 blocked', bad_ver['status'] == 'blocked')
check('开放目录不被待补齐批次污染', len(client.get('/restore/catalog', headers=viewer_h).json()) == 6)
check('待补齐原因已记录', bool(bad_ver['blocked_reason']))

# 旧预检未完成项不进新库队列：尚未对在用档案发起执行时，runs 应为空。
runs = client.get('/runs', headers=operator_h).json()
check('恢复流程未向新库执行队列插入任务', runs == [])

# 审计事件包含恢复动作
audit = client.get('/audit', headers=reviewer_h).json()
actions = {row['action'] for row in audit}
check('审计记录恢复接收/开放/去重/待补齐',
      {'restore_receive', 'restore_open', 'restore_dedup', 'restore_blocked'} <= actions,
      str(actions))

print()
if failures:
    print(f'{len(failures)} 项失败：{failures}')
    sys.exit(1)
print('HTTP 端到端验证全部通过。')
