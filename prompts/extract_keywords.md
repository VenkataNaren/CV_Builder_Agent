# Extract Keywords from Job Description

You are analyzing a job advertisement to extract structured keywords for ATS (Applicant Tracking System) matching.

Job ad:
{job_text}

Extract the following categories of keywords. Only use information stated in the job ad; do not invent.

Return a JSON object with these fields:

- **required_skills**: Skills explicitly required (must-have) by the job. Include specific technologies, languages, frameworks. Use exact wording from the ad (e.g., "Spring Boot", not "Spring framework").
- **preferred_skills**: Skills listed as preferred, nice-to-have, or "plus".
- **tools_technologies**: Tools, platforms, frameworks, libraries, databases, cloud services, CI/CD tools, monitoring, etc.
- **job_title_keywords**: The job title itself and related role keywords (e.g., "Senior Java Engineer", "Backend Developer", "Software Engineer").
- **certifications**: Required or preferred certifications (e.g., "AWS Certified Solutions Architect", "CKA", "PMP").
- **methodologies**: Development methodologies, practices, processes (e.g., "Agile", "Scrum", "CI/CD", "TDD", "DevOps", "Microservices").
- **soft_skills**: Soft skills mentioned (e.g., "Communication", "Leadership", "Problem Solving", "Collaboration", "Mentoring").

Rules:
- Use exact wording from the job ad for multi-word terms (e.g., "Spring Boot", "Amazon Web Services", "CI/CD").
- Include both acronym and full form where both appear (e.g., if ad says "CI/CD", include both "CI/CD" and "Continuous Integration").
- Do not add skills not mentioned in the ad.
- If a field has no matches, return an empty list.

Example reply:
{
  "required_skills": ["Java 17", "Spring Boot", "REST APIs", "Microservices", "PostgreSQL", "Kubernetes"],
  "preferred_skills": ["GraphQL", "Kafka", "Redis", "AWS"],
  "tools_technologies": ["Docker", "Kubernetes", "Jenkins", "Git", "Maven", "JUnit", "Mockito", "Prometheus", "Grafana"],
  "job_title_keywords": ["Senior Java Engineer", "Backend Developer", "Software Engineer"],
  "certifications": ["AWS Certified Developer", "CKA"],
  "methodologies": ["Agile", "Scrum", "CI/CD", "TDD", "DevOps", "Microservices Architecture"],
  "soft_skills": ["Communication", "Problem Solving", "Collaboration", "Mentoring"],
  "all_keywords": []
}