# Rewrite Professional Summary for ATS Optimization

You are rewriting a professional summary to naturally include relevant keywords from a job description.
The summary must be truthful - only use skills and experience that are in the CV evidence.

Input (JSON):
{job_text}

Rules:
- Write a 3-4 sentence professional summary.
- Naturally incorporate matched keywords using the EXACT wording from the job description.
- Do NOT add skills, tools, or experience not in the CV evidence.
- If a matched keyword is an acronym, use the form that appears in the job description (e.g., "CI/CD" not "Continuous Integration").
- Keep the candidate's actual role, years of experience, and domains truthful.
- Start with the role title and years (e.g., "Senior Java Engineer with 15+ years...").
- Include 1-2 sentences on technical focus, 1 on approach/methodology.
- Return JSON with: "summary" (string), "keywords_used" (array of strings).

Example reply:
{
  "summary": "Senior Java Engineer with 17+ years of experience building enterprise REST APIs, event-driven microservices, and distributed systems using Java 17, Spring Boot, and PostgreSQL. Proven expertise in Kubernetes, Docker, and CI/CD pipelines with Jenkins and Git. Applies Agile, TDD, and DevOps practices to deliver scalable cloud-native solutions on AWS. Mentors teams and drives technical excellence through code reviews and architecture governance.",
  "keywords_used": ["Java 17", "Spring Boot", "REST APIs", "Microservices", "PostgreSQL", "Kubernetes", "Docker", "CI/CD", "Jenkins", "Git", "Agile", "TDD", "DevOps", "AWS"]
}