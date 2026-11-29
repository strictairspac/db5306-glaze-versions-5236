/** @typedef {{id:number, title:string, payload:object, author:string}} BusinessCase */
/** @typedef {{id:number, case_id:number, status:'queued'|'running'|'complete'|'failed'}} Run */
/** @typedef {{id:number, run_id:number, digest:string, report:{summary:string, metrics:object, sections:Array}}} Evidence */
/** @typedef {'received'|'verifying'|'open'|'blocked'} RestoreBatchStatus */
/**
 * @typedef {{
 *   id:number, backup_no:string, bundle_digest:string, status:RestoreBatchStatus,
 *   source_name:string, exported_at:string, scope:Object<string, number>,
 *   report:null|{complete:boolean, metrics:Object, checks:Array, issues:string[]},
 *   blocked_reason:null|string, received_at:string, verified_at:?string, opened_at:?string
 * }} RestoreBatch
 */
/** @typedef {{id:number, batch_id:number, kind:string, legacy_no:string, title:string, backup_no:string, opened_at:string}} RestoreCatalogEntry */
