# Rewrite Experience Bullets for ATS Optimization

You are rewriting CV experience bullets to follow the format: ACTION VERB + TASK + TOOL/TECH + MEASURABLE RESULT.
Naturally include relevant job description keywords using their EXACT wording.

Input (JSON):
{job_text}

Rules:
- Keep ALL original bullets - do not delete any.
- Reorder bullets to put most relevant (highest keyword overlap) first.
- Each bullet must start with a strong action verb (Built, Designed, Developed, Led, Implemented, Architected, Optimized, Automated, Reduced, Increased, Delivered, Migrated, etc.).
- Include specific tools/technologies from the CV that match job keywords.
- Include measurable results where the original bullet has them (%, $, time saved, scale, etc.).
- Naturally weave in matched keywords using EXACT wording from job description.
- Do NOT add tools, skills, or metrics not in the original bullet or CV evidence.
- If original bullet says "Developing as an AI-native engineer", keep "developing" - do not claim "expert".
- Return JSON with "bullets" array, each having:
  - "original_index": 0-based index of original bullet
  - "optimized_text": rewritten bullet
  - "action_verb": the starting action verb
  - "tools_tech": array of tools/technologies mentioned
  - "has_metric": boolean
  - "keywords_included": array of job keywords used in this bullet

Example reply:
{
  "bullets": [
    {
      "original_index": 2,
      "optimized_text": "Built enterprise REST APIs and event-driven microservices using Java 17, Spring Boot, and PostgreSQL, serving 10M+ daily requests with 99.99% uptime.",
      "action_verb": "Built",
      "tools_tech": ["Java 17", "Spring Boot", "PostgreSQL"],
      "has_metric": true,
      "keywords_included": ["Java 17", "Spring Boot", "REST APIs", "Microservices", "PostgreSQL"]
    },
    {
      "original_index": 0,
      "optimized_text": "Designed and implemented CI/CD pipelines with Jenkins, Docker, and Kubernetes, reducing deployment time by 60% and enabling zero-downtime releases.",
      "action_verb": "Designed",
      "tools_tech": ["Jenkins", "Docker", "Kubernetes"],
      "has_metric": true,
      "keywords_included": ["CI/CD", "Jenkins", "Docker", "Kubernetes"]
    }
  ]
}