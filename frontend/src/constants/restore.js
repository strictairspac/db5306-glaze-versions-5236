export const restoreStatusLabels = {
  received: '已收到',
  verifying: '核对中',
  open: '已开放查阅',
  blocked: '待补齐',
};

// 复用全局状态徽标配色：开放对齐完成、待补齐对齐失败。
export const restoreStatusState = {
  received: 'queued',
  verifying: 'running',
  open: 'complete',
  blocked: 'failed',
};

export const sectionLabels = {
  archives: '恢复档案',
  prechecks: '旧库预检（历史）',
  evidence: '已签证据',
  signatures: '签署记录',
};
