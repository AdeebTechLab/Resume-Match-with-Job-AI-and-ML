from dataclasses import asdict
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.concurrency import run_in_threadpool
from resume_match.profiles import fetch_professional_profile, match_profile
from resume_match.jobs import discover_jobs, rank_jobs, example_jobs
from resume_match.matching import JobMatcher
from resume_match.parsing import extract_resume_text
app=FastAPI(title='ResumeMatch API')
async def read_file(file):
    if not file or not file.filename: return None
    data=await file.read(10_000_001)
    if len(data)>10_000_000: raise HTTPException(400,'Maximum resume size is 10 MB.')
    return file.filename,data
@app.get('/api/health')
def health(): return {'status':'ok'}
@app.post('/api/discover')
async def discover(resume:UploadFile|None=File(None),profile:str=Form(''),url:str=Form(''),limit:int=Form(20),demo:bool=Form(False)):
    file=await read_file(resume)
    def work():
        evidence=fetch_professional_profile(file,profile) if not demo else fetch_professional_profile(('Alex_Morgan.pdf',open('examples/Alex_Morgan.pdf','rb').read()),'')
        board=example_jobs() if demo else discover_jobs(url,limit=max(1,min(limit,60)))
        return {'jobs':[{'job':asdict(x.job),'match':asdict(x.match)} for x in rank_jobs(evidence.text,board.jobs)],'warnings':list(evidence.warnings)+list(board.warnings),'sources':list(evidence.source_texts),'demo':demo}
    try: return await run_in_threadpool(work)
    except Exception as e: raise HTTPException(400,str(e))
@app.post('/api/candidate')
async def candidate(resume:UploadFile|None=File(None),profile:str=Form(''),description:str=Form(...)):
    file=await read_file(resume)
    def work():
        p=fetch_professional_profile(file,profile); result,breakdown,_=match_profile(p,description)
        return {'result':asdict(result),'breakdown':{k:asdict(v) for k,v in breakdown.items()},'warnings':p.warnings}
    try:return await run_in_threadpool(work)
    except Exception as e:raise HTTPException(400,str(e))
@app.post('/api/recruiter')
async def recruiter(resumes:list[UploadFile]=File(...),description:str=Form(...)):
    files=[await read_file(f) for f in resumes]
    def work():
        m=JobMatcher(description); results=[]; warnings=[]
        for f in files:
            try:results.append(asdict(m.match(f[0],extract_resume_text(*f))))
            except Exception as e:warnings.append(f'{f[0]}: {e}')
        return {'results':sorted(results,key=lambda x:-x['score']),'warnings':warnings}
    try:return await run_in_threadpool(work)
    except Exception as e:raise HTTPException(400,str(e))
