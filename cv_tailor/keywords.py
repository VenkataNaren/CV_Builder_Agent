"""Extract structured keywords from a job description.

Uses the LLM to parse job ads into categorized keywords for ATS matching.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from cv_tailor.schemas import JobDescriptionKeywords
from llm import get_client, parse_json_response, LLMError

PROMPTS_DIR = Path("prompts")


def _load_prompt(name: str) -> str:
    """Load a prompt rules file from ``prompts/``."""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def build_keyword_prompt(job_text: str) -> str:
    """Build the instruction prompt for keyword extraction."""
    return _load_prompt("extract_keywords").replace("{job_text}", job_text)


def extract_keywords(job_text: str) -> JobDescriptionKeywords:
    """Extract structured keywords from a job description using the LLM."""
    client = get_client()
    result = parse_json_response(
        client=client,
        messages=[{"role": "user", "content": build_keyword_prompt(job_text)}],
        schema=JobDescriptionKeywords,
        step="extract_keywords",
    )
    # Build flattened keyword list
    all_kw = set()
    for field in [
        "required_skills", "preferred_skills", "tools_technologies",
        "job_title_keywords", "certifications", "methodologies", "soft_skills"
    ]:
        all_kw.update(getattr(result, field, []))
    result.all_keywords = sorted(all_kw)
    return result


def normalize_keyword(kw: str) -> str:
    """Normalize a keyword for matching (lowercase, strip)."""
    return kw.strip().lower()


def expand_acronyms(keywords: list[str]) -> dict[str, list[str]]:
    """Expand common acronyms to full forms for matching.

    Returns a mapping from normalized keyword to list of variations.
    """
    acronym_map = {
        "ci/cd": ["ci/cd", "continuous integration", "continuous deployment", "continuous integration (ci)", "continuous deployment (cd)"],
        "ci": ["ci", "continuous integration"],
        "cd": ["cd", "continuous deployment", "continuous delivery"],
        "api": ["api", "application programming interface"],
        "rest": ["rest", "restful", "representational state transfer"],
        "sql": ["sql", "structured query language"],
        "nosql": ["nosql", "non-sql", "not only sql"],
        "aws": ["aws", "amazon web services"],
        "gcp": ["gcp", "google cloud platform"],
        "ai": ["ai", "artificial intelligence"],
        "ml": ["ml", "machine learning"],
        "nlp": ["nlp", "natural language processing"],
        "llm": ["llm", "large language model"],
        "ci": ["ci", "continuous integration"],
        "cd": ["cd", "continuous deployment"],
        "cicd": ["cicd", "ci/cd", "continuous integration continuous deployment"],
        "devops": ["devops", "dev ops"],
        "k8s": ["k8s", "kubernetes"],
        "kubernetes": ["kubernetes", "k8s"],
        "docker": ["docker", "containerization"],
        "microservices": ["microservices", "micro services", "micro-service"],
        "spring boot": ["spring boot", "springboot"],
        "spring": ["spring", "spring framework"],
        "rest api": ["rest api", "restful api", "restful", "rest apis"],
        "graphql": ["graphql", "graph ql"],
        "oauth": ["oauth", "oauth2", "open authorization"],
        "jwt": ["jwt", "json web token"],
        "tdd": ["tdd", "test driven development"],
        "bdd": ["bdd", "behavior driven development"],
        "agile": ["agile", "scrum", "kanban"],
        "jira": ["jira", "atlassian jira"],
        "confluence": ["confluence", "atlassian confluence"],
        "git": ["git", "version control"],
        "maven": ["maven", "apache maven"],
        "gradle": ["gradle"],
        "jenkins": ["jenkins", "ci server"],
        "github actions": ["github actions", "gh actions", "github ci"],
        "gitlab ci": ["gitlab ci", "gitlab ci/cd"],
        "terraform": ["terraform", "infrastructure as code", "iac"],
        "ansible": ["ansible", "configuration management"],
        "prometheus": ["prometheus", "monitoring"],
        "grafana": ["grafana", "visualization"],
        "elk": ["elk", "elasticsearch logstash kibana"],
        "datadog": ["datadog", "apm"],
        "new relic": ["new relic", "newrelic", "apm"],
        "splunk": ["splunk", "log management"],
        "kafka": ["kafka", "apache kafka", "event streaming"],
        "rabbitmq": ["rabbitmq", "message queue", "message broker"],
        "redis": ["redis", "in-memory store", "cache"],
        "postgresql": ["postgresql", "postgres", "psql"],
        "mysql": ["mysql"],
        "mongodb": ["mongodb", "mongo", "document database"],
        "dynamodb": ["dynamodb", "dynamo db"],
        "cassandra": ["cassandra", "apache cassandra"],
        "elasticsearch": ["elasticsearch", "elastic search"],
        "react": ["react", "react.js", "reactjs"],
        "angular": ["angular", "angularjs"],
        "vue": ["vue", "vue.js", "vuejs"],
        "typescript": ["typescript", "ts"],
        "javascript": ["javascript", "js", "ecmascript"],
        "python": ["python", "py"],
        "java": ["java", "jdk", "jvm"],
        "go": ["go", "golang"],
        "rust": ["rust"],
        "c++": ["c++", "cpp"],
        "c#": ["c#", "csharp", "dotnet"],
        ".net": [".net", "dotnet", "asp.net", "aspnetcore"],
    }

    result = {}
    for kw in keywords:
        norm = normalize_keyword(kw)
        variations = [norm]
        if norm in acronym_map:
            variations.extend(acronym_map[norm])
        # Also add the full form if keyword looks like an acronym
        for full, abbrevs in acronym_map.items():
            if norm in abbrevs and full not in variations:
                variations.append(full)
        result[norm] = list(set(variations))
    return result