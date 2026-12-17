"""Curated skill vocabulary and exact, boundary-aware matching."""
import re
import unicodedata

# Names are case-insensitive; aliases cover common spellings and abbreviations.
SKILLS = {
    "Python": ["python"],
    "Java": ["java"],
    "JavaScript": ["javascript", "typescript/javascript", "js"],
    "TypeScript": ["typescript"],
    "C++": ["c++", "cpp"],
    "C#": ["c#", "c sharp"],
    ".NET": [".net", "dotnet", "asp.net"],
    "PHP": ["php"],
    "Ruby": ["ruby"],
    "SQL": ["sql", "structured query language"],
    "MySQL": ["mysql"],
    "PostgreSQL": ["postgresql", "postgres"],
    "SQLite": ["sqlite"],
    "MongoDB": ["mongodb"],
    "Redis": ["redis"],
    "HTML": ["html", "html5"],
    "CSS": ["css", "css3"],
    "React": ["react", "react.js", "reactjs"],
    "Next.js": ["next.js", "nextjs"],
    "Node.js": ["node.js", "nodejs"],
    "Express": ["express.js", "expressjs"],
    "Angular": ["angular", "angularjs"],
    "Vue.js": ["vue.js", "vuejs"],
    "Django": ["django"],
    "Flask": ["flask"],
    "FastAPI": ["fastapi"],
    "REST APIs": ["rest api", "rest apis", "restful api", "restful services"],
    "GraphQL": ["graphql"],
    "Git": ["git", "github", "gitlab"],
    "Docker": ["docker"],
    "Kubernetes": ["kubernetes", "k8s"],
    "CI/CD": ["ci/cd", "continuous integration", "continuous deployment"],
    "Linux": ["linux", "ubuntu"],
    "AWS": ["aws", "amazon web services"],
    "Azure": ["azure", "microsoft azure"],
    "Google Cloud": ["google cloud", "gcp"],
    "Machine Learning": ["machine learning", "ml"],
    "Deep Learning": ["deep learning"],
    "NLP": ["nlp", "natural language processing"],
    "Computer Vision": ["computer vision"],
    "Generative AI": ["generative ai", "genai"],
    "Large Language Models": ["large language models", "large language model", "llm", "llms"],
    "Scikit-learn": ["scikit-learn", "scikit learn", "sklearn"],
    "PyTorch": ["pytorch"],
    "TensorFlow": ["tensorflow"],
    "Keras": ["keras"],
    "Pandas": ["pandas"],
    "NumPy": ["numpy"],
    "Matplotlib": ["matplotlib"],
    "Data Analysis": ["data analysis", "data analytics", "analyze data", "analyse data", "analyzing data", "analysing data"],
    "Data Visualization": ["data visualization", "data visualisation"],
    "Data Engineering": ["data engineering"],
    "ETL": ["etl", "extract transform load"],
    "Statistics": ["statistics", "statistical analysis"],
    "Excel": ["excel", "microsoft excel", "ms excel"],
    "Power BI": ["power bi", "powerbi"],
    "Tableau": ["tableau"],
    "Apache Spark": ["apache spark", "pyspark"],
    "Hadoop": ["hadoop"],
    "A/B Testing": ["a/b testing", "ab testing", "split testing"],
    "Cybersecurity": ["cybersecurity", "cyber security"],
    "Networking": ["networking", "network administration"],
    "Software Testing": ["software testing", "unit testing", "test automation"],
    "Selenium": ["selenium"],
    "Agile": ["agile"],
    "Scrum": ["scrum"],
    "Project Management": ["project management"],
    "Product Management": ["product management"],
    "Business Analysis": ["business analysis"],
    "Communication": ["communication", "communication skills", "communicated", "communicating"],
    "Teamwork": ["teamwork", "collaboration"],
    "Leadership": ["leadership", "team leadership"],
    "Problem Solving": ["problem solving", "problem-solving"],
    "Customer Service": ["customer service", "customer support"],
    "Sales": ["sales", "business development"],
    "Negotiation": ["negotiation", "negotiating"],
    "Digital Marketing": ["digital marketing", "online marketing"],
    "SEO": ["seo", "search engine optimization", "search engine optimisation"],
    "Google Analytics": ["google analytics", "ga4"],
    "Content Writing": ["content writing", "copywriting"],
    "Social Media Marketing": ["social media marketing"],
    "Figma": ["figma"],
    "UI/UX Design": ["ui/ux", "ux design", "user experience design", "user interface design"],
    "Adobe Photoshop": ["photoshop", "adobe photoshop"],
    "Illustrator": ["adobe illustrator", "illustrator"],
    "Accounting": ["accounting", "bookkeeping"],
    "Financial Analysis": ["financial analysis", "financial modelling", "financial modeling"],
    "Budgeting": ["budgeting", "budget management"],
    "Supply Chain": ["supply chain", "logistics"],
    "Recruitment": ["recruitment", "talent acquisition"],
    "HR Management": ["human resources", "hr management"],
    "Research": ["research", "research methods"],
    "Technical Writing": ["technical writing", "technical documentation"],
    "Quality Assurance": ["quality assurance", "qa"],
    "SOP": ["standard operating procedure", "standard operating procedures", "sop", "sops"],
}


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).replace("–", "-").replace("—", "-").casefold()


def _contains(text: str, alias: str) -> bool:
    pattern = re.escape(_normalize(alias).strip()).replace(r"\ ", r"\s+")
    # Non-word boundaries avoid substring matches such as Java in JavaScript.
    return bool(re.search(r"(?<![\w+#])" + pattern + r"(?![\w+#])", text))


def skill_catalog(custom_skills: str = "") -> dict[str, list[str]]:
    """Add comma/newline separated job-specific skills to the vocabulary."""
    catalog = {key: list(values) for key, values in SKILLS.items()}
    known = {_normalize(alias) for aliases in catalog.values() for alias in aliases}
    for term in re.split(r"[,;\n]", custom_skills):
        term = term.strip()
        if 1 < len(term) <= 80 and _normalize(term) not in known and len(catalog) < len(SKILLS) + 50:
            catalog[term] = [term]
            known.add(_normalize(term))
    return catalog


def extract_skills(text: str, catalog: dict[str, list[str]]) -> list[str]:
    prepared = _normalize(text)
    return sorted((name for name, aliases in catalog.items()
                   if any(_contains(prepared, alias) for alias in aliases)), key=str.casefold)
