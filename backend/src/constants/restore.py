from enum import StrEnum


class RestoreStatus(StrEnum):
    """旧库备份恢复批次的生命周期状态。"""

    RECEIVED = 'received'      # 已收到备份，尚未完成核对
    VERIFYING = 'verifying'    # 核对进行中（中断后可继续）
    OPEN = 'open'              # 全部核对通过，已在页面开放查阅
    BLOCKED = 'blocked'        # 缺件或校验码对不上，留待补齐


# 已开放查阅的终态，其余状态对查阅接口不可见。
OPEN_STATUS = RestoreStatus.OPEN


def status_label(status: str) -> str:
    return {
        RestoreStatus.RECEIVED: '已收到',
        RestoreStatus.VERIFYING: '核对中',
        RestoreStatus.OPEN: '已开放查阅',
        RestoreStatus.BLOCKED: '待补齐',
    }.get(status, status)
