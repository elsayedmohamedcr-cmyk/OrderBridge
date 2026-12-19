# Design decisions

**Why validate before database writes?** Completing the fetch and data checks before starting the transaction prevents an interrupted page sequence from leaving a partial batch in the target.

**Why distinguish duplicates and conflicts?** Repeated identical data is common when clients retry. Contradictory content for one identifier needs an explicit resolution policy; the demo rejects the entire conflicting group.

**Why SQLite?** A primary key plus transactional upsert is sufficient for this reference workflow. The database holds order state, run metadata and quarantined records. The API server and target are separate processes/storage.

**Why not delete missing target rows?** The source contract does not promise a full authoritative snapshot with deletion semantics. An absent ID is not a deletion instruction.

**Why structured events?** Machine-readable page, retry and completion events make a failed integration easier to investigate without logging each row. Audit rows can be queried by run ID.

## Limitations
- Authentication and real service secrets are out of scope.
- Retries use bounded exponential delays; no jitter or Retry-After support.
- Fetching is synchronous and in memory; no distributed job queue or guaranteed snapshot isolation across API pages.
- A failed report export does not roll back a committed database transaction; the SQLite audit record remains authoritative.
- Unexpected storage failures or interruption may prevent a run audit record from being written.
- Source records are synthetic, so quarantine is allowed to store raw payloads. Real deployments need redaction and retention controls.
- No production throughput or availability claims are made.
