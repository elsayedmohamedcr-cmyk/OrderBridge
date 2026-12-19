# Independent practice and interview preparation

Work through each stage and reproduce it without looking at the solution. A runnable reference implementation is not evidence that every skill has been independently mastered.

1. Run the clean API; inspect page one and two in Postman. Explain why HTTP 200 is not enough.
2. Write a small HTTP client from scratch. Draw the pagination loop and prove that it terminates.
3. Implement validation using a table of valid, invalid and boundary inputs.
4. Write SQL to find duplicate IDs and missing IDs between two datasets.
5. Explain the difference between duplicate payloads and conflicting updates. Reimplement classification.
6. Build a SQLite transaction, reproduce a rollback, then implement an idempotent upsert.
7. Induce HTTP 503 and explain which errors are safe to retry, when to stop, and why timeouts matter.
8. Add a new failure scenario, test it without hints, and document the expected and observed behavior.

## Interview questions
- What happens if page 2 fails after page 1 succeeds?
- Why use integer minor currency units rather than float?
- Why is a primary key not sufficient for resolving conflicting data?
- How can a rerun avoid duplicated target orders?
- What is the difference between a missing ID and a stale source record?
- What is the difference between transactional integrity and end-to-end reconciliation?
- Which log fields would help an analyst troubleshoot a missing order?
- Which requirements would change when integrating a real authenticated ERP service?
