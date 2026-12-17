# ResumeMatch AI v3.0 — Career Intelligence Workspace
Next.js frontend and FastAPI backend. Existing deterministic Python matching and public-source discovery modules are retained. No API key required. Scores are lexical similarity, not hiring probabilities. LinkedIn and other restricted sites may block access; upload a resume instead. No login bypass. Sample jobs are fictional.

## Windows setup (Node.js 20.9+ and Python 3.10+)
Open two terminals in this folder.

Terminal 1:
```
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn api:app --host 127.0.0.1 --port 8000
```
Terminal 2:
```
cd frontend
npm install
npm run dev
```
Open http://localhost:3000. Use Try offline sample analysis to test without external sites. The backend must be running. For production run npm run build then npm start; configure authentication, request limits and deployment networking before public exposure. No persistent accounts or history are implemented.

## Scope
Overview, Discover jobs, Candidate match and Recruiter hub. Unified resume/profile input, job discovery, score cards, skill details, search, sorting, CSV export for job matches. The design uses custom responsive CSS and Lucide icons, not Tailwind/Shadcn/Framer Motion. Legacy Streamlit UI tests are not applicable to this rewrite.
