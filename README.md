# HNG Stage 2 - Intelligence Query Engine

## 🚀 Live API
`https://hng-stage2-task3-production.up.railway.app`

## 📚 Endpoints

### GET `/api/profiles`
Advanced filtering, sorting, and pagination.

**Example:**
```

GET /api/profiles?gender=male&country_id=NG&min_age=25&sort_by=age&order=desc&page=1&limit=10

```

### GET `/api/profiles/search`
Natural language search.

**Examples:**
- `?q=young males` → gender=male, age 16-24
- `?q=females above 30` → gender=female, min_age=30
- `?q=people from angola` → country_id=AO
- `?q=adult males from kenya` → gender=male, age_group=adult, country_id=KE

## 🧠 Natural Language Parsing

### Supported Keywords
| Category | Keywords | Maps To |
|----------|----------|---------|
| Gender | male/males/man/men, female/females/woman/women | gender |
| Age | young | age 16-24 |
| | above/over X | min_age=X |
| | below/under X | max_age=X |
| Age Group | child/kids, teenager/teen, adult, senior/elderly | age_group |
| Location | from [country], in [country] | country_id |

### Limitations
- No complex logic (AND/OR)
- No "between X and Y" ranges
- No probability filters in natural language
- English queries only
- Age group overrides numeric ranges when both present

## 🛠 Local Setup
```bash
pip install -r requirements.txt
python seed.py
uvicorn main:app --reload
```

