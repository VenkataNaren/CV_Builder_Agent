# Rewrite Technical Skills for ATS Optimization

You are reordering and presenting technical skills categories to highlight keywords from a job description.
Only use skills that exist in the CV - do not invent new ones.

Input (JSON):
{job_text}

Rules:
- Reorder categories so most relevant (highest keyword overlap) appear first.
- Within each category, keep all original skills but you may reorder to put matched keywords first.
- Do NOT add skills not in the original CV.
- Use the exact category headings provided.
- Return JSON with "categories" array, each having: "heading", "skills" (array), "keywords_used" (array of matched keywords in this category).

Example reply:
{
  "categories": [
    {
      "heading": "Programming Languages",
      "skills": ["Java 17", "Java", "Python", "NodeJS", "C++", "C", "PL/SQL"],
      "keywords_used": ["Java 17", "Java", "Python"]
    },
    {
      "heading": "Frameworks & Libraries",
      "skills": ["Spring Boot", "Spring", "Hibernate", "Struts", "React.js", "JSF"],
      "keywords_used": ["Spring Boot", "Spring", "React.js"]
    },
    {
      "heading": "Cloud & DevOps",
      "skills": ["AWS", "Docker", "Kubernetes", "Jenkins", "Git", "Maven", "Terraform"],
      "keywords_used": ["AWS", "Docker", "Kubernetes", "Jenkins", "Git", "Maven"]
    }
  ]
}