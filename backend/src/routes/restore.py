"""旧库备份恢复路由。

权限：
- 经办员 operator：接收备份、发起/续跑核对
- 复核员 reviewer、观察员 viewer：查阅批次、开放目录与按旧号追溯
"""

from fastapi import APIRouter, Depends, HTTPException

from src.schemas.workflow import LegacyLookupForm, RestoreBundleForm
from src.services import restore
from src.services.restore_demo import complete_bundle
from src.services.security import current_user, operator

router = APIRouter()


@router.get('/restore/sample')
def restore_sample(_=Depends(current_user)):
    return complete_bundle()


@router.get('/restore/batches')
def list_batches(_=Depends(current_user)):
    return restore.list_batches()


@router.post('/restore/batches', status_code=201)
def receive_bundle(form: RestoreBundleForm, actor=Depends(operator)):
    # 重复提交同一份备份在此幂等处理，返回既有批次而不重复入库。
    try:
        return restore.receive_bundle(form.bundle, actor)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from None


@router.post('/restore/batches/{batch_id}/verify')
def verify_batch(batch_id: int, actor=Depends(operator)):
    # 可安全重复调用：中断续跑与重试都不会产生重复明细。
    return restore.verify_batch(batch_id, actor)


@router.get('/restore/batches/{batch_id}')
def batch_detail(batch_id: int, _=Depends(current_user)):
    return restore.get_batch_detail(batch_id)


@router.get('/restore/catalog')
def open_catalog(_=Depends(current_user)):
    return restore.list_catalog()


@router.post('/restore/lookup')
def lookup(form: LegacyLookupForm, _=Depends(current_user)):
    return restore.lookup_legacy_no(form.legacy_no)
