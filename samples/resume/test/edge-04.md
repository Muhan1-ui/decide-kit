<!-- GT: 进面=是 | 必中=Python,RAG,评测 | 否决=无 | 风险=无 | 类型=edge -->

## Resume

### Education

Ye Lan, B.Eng. in Computer Science, 2022.09–2026.06, a provincial public university. Coursework: Data Structures, Database Systems, Operating Systems, Information Retrieval, Machine Learning, Software Engineering. GPA equivalent: 3.6/4.0. CET-6: 548. Completed two team projects and one individual project.

### Projects

**Course Document Q&A (RAG)** 2025.03–2025.09

- Built a retrieval-augmented QA service in Python: cleaned about 12,000 course documents, removed headers and duplicate paragraphs, split them by heading level, and indexed the chunks in FAISS.
- Retrieved the top 5 chunks, reranked them by keyword overlap, and generated answers with source citations and section numbers.
- Created a 60-question evaluation set with per-item assertions (citation hit, correct refusal, answer grounded in the source), raising the pass rate from 61% to 84%.
- Compared fixed-size chunking with heading-based chunking; the latter improved retrieval hit rate by about 9 points. The evaluation set and scripts are public in my personal repository.
- Wrote a short design note comparing chunking strategies, including failure modes and trade-offs.
- Kept a weekly log of experiments and recorded why each change was made or reverted.

**Lab Document Assistant** 2025.10–2025.12

- Packaged the retrieval service with Docker, added health checks and logging, and deployed it on a lab server used by more than 20 students.
- Ran unit tests and image builds in GitHub Actions, blocking merges when interface regression tests failed.
- Documented deployment steps and trained two new members.

### Skills

Python, FAISS, LangChain, Docker, Git, Linux, SQL. Familiar with BM25 and common vector retrieval setups. Fluent in English: I read papers, API references, and open-source issues in English every day.

### About Me

I prefer writing evaluations before tuning parameters, and I am comfortable tracing failures through the retrieval pipeline. I work well with messy documents and ambiguous requirements, and I keep evaluation scripts in version control.
