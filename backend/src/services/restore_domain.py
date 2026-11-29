"""旧库釉料档案备份包的解析与确定性核对。

备份包是来自旧库的不可信数据，结构为::

    {
      "backup_no", "source_name", "exported_at",
      "scope": {"archives": n, "prechecks": n, "evidence": n, "signatures": n},
      "archives":   [ {legacy_no, title, payload, digest, created_at, deleted_at} ],
      "prechecks":  [ {legacy_precheck_no, legacy_archive_no, status, finished,
                       payload, digest, created_at} ],
      "evidence":   [ {legacy_evidence_no, legacy_archive_no, report,
                       digest, signed_at} ],
      "signatures": [ {legacy_evidence_no, signer, note, payload,
                       digest, signed_at} ]
    }

校验码口径与新库证据一致：业务 JSON 按 UTF-8、键排序且省略多余空格
规范化序列化后取 SHA-256。每条记录都按其业务负载现场复算，并与备份
记载的 digest 比对。
"""

from dataclasses import dataclass, field

from src.utils.encoding import canonical
import hashlib

SECTIONS = ('archives', 'prechecks', 'evidence', 'signatures')
# scope 的键与备份包数组键一一对应。
SCOPE_KEYS = {
    'archives': 'archives',
    'prechecks': 'prechecks',
    'evidence': 'evidence',
    'signatures': 'signatures',
}
TRUE = 'yes'
FALSE = 'no'


def digest_of(payload) -> str:
    return hashlib.sha256(canonical(payload)).hexdigest()


@dataclass(frozen=True, slots=True)
class CheckedRecord:
    section: str
    legacy_no: str
    record_digest: str
    recomputed_digest: str
    digest_match: bool
    raw: dict
    issues: tuple[str, ...] = ()


@dataclass(slots=True)
class VerificationResult:
    backup_no: str
    bundle_digest: str
    scope: dict
    records: dict[str, list[CheckedRecord]] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.issues

    def metric(self, key: str) -> dict:
        rows = self.records.get(key, ())
        return {
            '应到': self.scope.get(key, 0),
            '实到': len(rows),
            '校验相符': sum(1 for row in rows if row.digest_match),
            '校验不符': sum(1 for row in rows if not row.digest_match),
        }


def bundle_digest(bundle: dict) -> str:
    """整包摘要：剔除包级自摘要后规范化，供重复备份去重。"""
    material = {key: value for key, value in bundle.items() if key != 'bundle_digest'}
    return digest_of(material)


def parse_bundle(bundle: object) -> dict:
    """结构性校验，结构不合法直接报错（HTTP 422），不产生批次。"""
    if not isinstance(bundle, dict):
        raise ValueError('备份包必须是 JSON 对象')
    for key in ('backup_no', 'source_name', 'exported_at'):
        value = bundle.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'备份包缺少必填文本字段：{key}')
    scope = bundle.get('scope')
    if not isinstance(scope, dict):
        raise ValueError('备份包的 scope 必须是对象')
    for key in SCOPE_KEYS:
        value = scope.get(key)
        if type(value) is not int or value < 0:
            raise ValueError(f'scope.{key} 须为非负整数')
    for section in SECTIONS:
        rows = bundle.get(section)
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f'备份包的 {section} 必须是对象数组')
    return bundle


def verify(bundle: dict) -> VerificationResult:
    """对已通过结构校验的备份包执行范围、校验码与关系核对（纯函数）。"""
    parse_bundle(bundle)
    result = VerificationResult(
        backup_no=bundle['backup_no'].strip(),
        bundle_digest=bundle_digest(bundle),
        scope=dict(bundle['scope']),
    )
    for section in SECTIONS:
        result.records[section] = [
            _check_record(section, row) for row in bundle[section]
        ]

    _check_scope(result)
    _check_uniqueness(result)
    _check_relationships(result)
    return result


def _check_record(section: str, row: dict) -> CheckedRecord:
    legacy_no = _legacy_identity(section, row)
    payload = row.get('payload', row.get('report'))
    recorded = row.get('digest')
    issues: list[str] = []
    if not isinstance(recorded, str) or len(recorded) != 64:
        issues.append('备份记载的校验码缺失或不是 64 位十六进制')
        recorded = recorded if isinstance(recorded, str) else ''
    recomputed = digest_of(payload)
    match = bool(recorded) and recorded == recomputed
    if not match and not issues:
        issues.append('校验码复算不符')
    return CheckedRecord(
        section=section,
        legacy_no=legacy_no,
        record_digest=recorded,
        recomputed_digest=recomputed,
        digest_match=match,
        raw=row,
        issues=tuple(issues),
    )


def _legacy_identity(section: str, row: dict) -> str:
    key = {
        'archives': 'legacy_no',
        'prechecks': 'legacy_precheck_no',
        'evidence': 'legacy_evidence_no',
        'signatures': 'legacy_evidence_no',
    }[section]
    value = row.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else f'<非法{key}>'


def _check_scope(result: VerificationResult) -> None:
    for scope_key, section in SCOPE_KEYS.items():
        expected = result.scope[scope_key]
        actual = len(result.records[section])
        if expected != actual:
            result.issues.append(
                f'{section} 缺件：备份范围记载 {expected} 条，实际收到 {actual} 条'
            )
    for section, rows in result.records.items():
        for row in rows:
            if not row.digest_match:
                result.issues.append(
                    f'{section} 记录 {row.legacy_no} 校验码复算不符'
                )


def _check_uniqueness(result: VerificationResult) -> None:
    archive_nos = [row.legacy_no for row in result.records['archives']]
    _flag_duplicates(result, 'archives', archive_nos, '旧库档案编号')
    evidence_nos = [row.legacy_no for row in result.records['evidence']]
    _flag_duplicates(result, 'evidence', evidence_nos, '旧库证据编号')
    precheck_nos = [row.legacy_no for row in result.records['prechecks']]
    _flag_duplicates(result, 'prechecks', precheck_nos, '旧库预检编号')


def _flag_duplicates(result: VerificationResult, section: str,
                     values: list[str], label: str) -> None:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            result.issues.append(f'{section} 中{label}重复：{value}')
        seen.add(value)


def _check_relationships(result: VerificationResult) -> None:
    archive_nos = {row.legacy_no for row in result.records['archives']}
    evidence_nos = {row.legacy_no for row in result.records['evidence']}
    evidence_archive: dict[str, str] = {}

    for row in result.records['evidence']:
        archive_no = row.raw.get('legacy_archive_no')
        if not isinstance(archive_no, str) or not archive_no.strip():
            result.issues.append(f'证据 {row.legacy_no} 缺少关联旧档案编号')
            continue
        evidence_archive[row.legacy_no] = archive_no.strip()
        if archive_no.strip() not in archive_nos:
            result.issues.append(
                f'证据 {row.legacy_no} 关联的档案 {archive_no.strip()} 不在本批备份范围内'
            )

    for row in result.records['signatures']:
        if row.legacy_no not in evidence_nos:
            result.issues.append(
                f'签署记录对应的证据 {row.legacy_no} 不在本批备份范围内'
            )
        signer = row.raw.get('signer')
        if not isinstance(signer, str) or not signer.strip():
            result.issues.append(f'证据 {row.legacy_no} 的签署记录缺少签署人')

    for row in result.records['prechecks']:
        archive_no = row.raw.get('legacy_archive_no')
        if not isinstance(archive_no, str) or not archive_no.strip():
            result.issues.append(f'预检 {row.legacy_no} 缺少关联旧档案编号')
        elif archive_no.strip() not in archive_nos:
            result.issues.append(
                f'预检 {row.legacy_no} 关联的档案 {archive_no.strip()} 不在本批备份范围内'
            )
        # 旧库未完成的预检必须能被识别，留作历史而不被新库接续执行。
        if not isinstance(row.raw.get('finished'), bool):
            result.issues.append(f'预检 {row.legacy_no} 缺少布尔 finished 标记')
