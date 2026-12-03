<!-- GT: 进面=是 | 必中=Python,RAG | 否决=无 | 风险=无 | 类型=edge | 理由=英文简历，硬性条件齐全：本科、Python、一个完整RAG项目、可读英文文档 -->

## Resume

### Education

Lu Zhiyao, 2021.09–2025.06, B.Eng. in Computer Science, a provincial public university. Coursework: data structures, databases, operating systems, information retrieval. GPA 3.5/4.0. CET-6: 531.

### Experience

**Nanyu Technology — Backend Intern** 2025.07–2025.10

- Built internal knowledge-base APIs with Python and FastAPI, including auth, pagination and error handling;
- Cleaned and chunked product documents by heading, loaded them into FAISS, and returned answers with source citations;
- Wrote 70 evaluation questions with assertions for citation accuracy, refusal on missing evidence and out-of-scope answers; pass rate rose from 61% to 84%;
- Packaged the retrieval service with Docker and ran tests in GitLab CI.

### Project

**Course Material QA (RAG)** 2024.09–2025.05

- Parsed 6,000 course pages with Python, removed duplicates and ads, chunked by section, indexed with FAISS;
- Compared fixed-size chunking against section-based chunking; section-based chunking improved citation accuracy by about 7 percentage points;
- Added a refusal path when the top-1 similarity was below a threshold, and documented 20 failure cases;
- Deployed with Docker on a lab server; the repository includes the evaluation script and a reproducible README.

### Skills

Python, FAISS, FastAPI, Docker, Git, Linux, SQL. Fluent in reading English technical documentation.

### Note

I am comfortable working in English; all project documentation and code comments are written in English.
