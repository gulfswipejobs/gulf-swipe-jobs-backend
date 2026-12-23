#!/usr/bin/env python3
"""
Gulf Swipe Jobs - nightly backend fetcher.
Plain script, no AI, no Muse credits. Runs on free scheduled hosting
(e.g. GitHub Actions cron). Fetches employer ATS feeds (keyless) +
optional JSearch (env JSEARCH_API_KEY) + remote feeds, cleans,
categorizes, scores trust, writes jobs.json for the app to read.

Rules (from plan):
- link back to original apply URL, never republish full descriptions
- drop confidential employers, fee/commission red flags
- drop jobs older than 30 days when a date is known
- expiry by disappearance: a job not seen in latest fetch leaves the pool
- salary shown only when actually listed
"""
import json, os, re, sys, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta

UA = {"User-Agent": "GulfSwipeJobs/1.0 (+job aggregator; links to original postings)"}
NOW = datetime.now(timezone.utc)
MAX_AGE_DAYS = 30

# ---------- sources: verified 2026-12-22 ----------
WORKABLE = ["rotana-hotels", "beond", "bayutdubizzle", "foodics", "salla",
            "driven-properties-1", "betterhomes", "kaizenams", "asico",
            "white-spot-facilities-management-services-llc",
            "hayat-universal-school-hubs"]
SMARTRECRUITERS = ["AccorHotel", "RHG", "EtihadAirways5", "DeliveryHero",
                   "BESIX", "GermanInternationalSchoolDubai"]
RECRUITEE = ["palazzoversacedubai", "fundamentalhospitality",
             "unitedalsaqergroup", "lincolnksa"]
LEVER = ["trendyol", "aldar", "econstruct"]
GREENHOUSE = ["careem", "tamara"]
TEAMTAILOR = ["https://jaresortshotels.teamtailor.com/jobs.json",
              "https://www.millenniumhotelscareers.com/jobs.json",
              "https://careers.chalhoubgroup.com/jobs.json"]

GULF = ["uae", "united arab emirates", "dubai", "abu dhabi", "sharjah",
        "ajman", "ras al khaimah", "fujairah", "al ain", "saudi", "riyadh",
        "jeddah", "qatar", "doha", "oman", "muscat", "kuwait", "bahrain",
        "manama"]

CATEGORIES = [
    ("Hotel Front Office", ["front office", "receptionist", "guest service",
     "guest relations", "concierge", "reservations agent", "front desk",
     "bell", "doorman", "butler", "guest experience", "telephone operator", "lobby ambassador", "duty manager", "night manager", "guest ambassador"]),
    ("F&B Service", ["waiter", "waitress", "barista", "bartender", "hostess",
     "restaurant", "f&b", "food and beverage", "server", "steward",
     "banquet", "room service", "outlet manager", "bar manager", "restaurant manager", "coffee ambassador", "minibar"]),
    ("Kitchen & Chef", ["chef", "cook", "kitchen", "pastry", "baker",
     "commis", "demi", "sous", "stewarding"]),
    ("Housekeeping", ["housekeeping", "room attendant", "cleanliness",
     "laundry", "housekeeper", "public area attendant", "pressing attendant", "room attendant", "linen"]),
    ("Teacher", ["teacher", "teaching", "tutor", "kindergarten", "primary",
     "secondary", "headteacher", "class teacher"]),
    ("Customer Support", ["customer support", "customer care",
     "customer service", "call center", "call centre", "support agent",
     "contact center", "contact centre"]),
    ("Sales", ["sales executive", "sales officer", "sales representative",
     "business development", "account executive", "sales consultant",
     "sales manager", "sales agent", "director of sales", "key account", "inside sales", "account manager", "merchant acquisition", "business development manager"]),
    ("Retail", ["retail", "store manager", "shop assistant", "cashier",
     "visual merchandiser", "sales associate", "fashion consultant", "store supervisor", "boutique"]),
    ("Admin & Office", ["admin", "office assistant", "secretary",
     "data entry", "office manager", "receptionist", "coordinator",
     "executive assistant", "document controller", "human resources", "people & culture", "people and culture", "learning & development", "talent acquisition", "events coordinator", "groups & events"]),
    ("Real Estate", ["real estate", "property consultant", "leasing",
     "broker", "property manager"]),
    ("Airline & Travel", ["cabin crew", "ground staff", "check-in",
     "ticketing", "travel consultant", "airport"]),
    ("Facilities & Services", ["facilities", "maintenance", "technician", "duty engineer", "painter", "carpenter", "joinery", "lifeguard", "pool attendant", "spa therapist", "massage therapist",
     "electrician", "plumber", "hvac", "mep", "supervisor - soft services"]),
    ("IT & Software", ["software", "developer", "engineer - it", "it support",
     "data analyst", "product manager", "devops", "qa engineer"]),
    ("Finance", ["accountant", "finance", "auditor", "bookkeeper",
     "credit controller", "payroll", "financial controller", "revenue analyst", "revenue management", "collections", "treasury"]),
    ("Marketing", ["marketing", "social media", "content", "brand",
     "digital marketing", "seo", "brand ambassador", "graphic designer", "designer", "photographer", "videographer"]),
    ("Logistics", ["logistics", "warehouse", "delivery", "driver",
     "supply chain", "storekeeper", "rider", "fleet", "procurement", "purchasing"]),
    ("Healthcare", ["nurse", "doctor", "pharmacist", "medical", "clinic",
     "dentist", "physiotherapist"]),
]

FEE_FLAGS = ["registration fee", "processing fee", "visa fee", "pay a fee",
             "deposit required", "investment required", "commission only",
             "commission-only", "whatsapp only", "telegram"]
CONFIDENTIAL = {"confidential", "confidentiel", "confidential company", ""}
NATIONAL_ONLY = ["uae national", "emirati only", "emiratisation", "nationals only",
                 "national only", "saudi national", "saudi talent", "ksa national",
                 "qatari national", "kuwaiti national", "omani national",
                 "bahraini national", "for nationals", "(national)"]
DROPPED = {"confidential": 0, "national_only": 0, "fee_flag": 0, "old": 0}

def fetch_json(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def is_gulf(text):
    t = (text or "").lower()
    return any(g in t for g in GULF)

def categorize(title, dept=""):
    t = (title + " " + (dept or "")).lower()
    for cat, keys in CATEGORIES:
        if any(k in t for k in keys):
            return cat
    return "Other"

def parse_date(s):
    if not s:
        return None
    if isinstance(s, (int, float)):
        return datetime.fromtimestamp(s / 1000 if s > 1e12 else s, timezone.utc)
    s = str(s).replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y"):
        try:
            d = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s[:len(fmt)+4], fmt)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except Exception:
            continue
    return None

def clean(job):
    """Return job or None if it fails cleaning."""
    title = (job.get("title") or "").strip()
    company = (job.get("company") or "").strip()
    if not title or company.lower() in CONFIDENTIAL or "confidential" in company.lower():
        DROPPED["confidential"] += 1
        return None
    tl = title.lower()
    if any(x in tl for x in NATIONAL_ONLY):
        DROPPED["national_only"] += 1
        return None
    blob = (title + " " + (job.get("snippet") or "")).lower()
    if any(f in blob for f in FEE_FLAGS):
        DROPPED["fee_flag"] += 1
        return None
    d = parse_date(job.get("posted_at"))
    if d and (NOW - d) > timedelta(days=MAX_AGE_DAYS):
        DROPPED["old"] += 1
        return None
    job["title"] = title
    job["company"] = {"AccorHotel": "Accor", "RHG": "Radisson Hotel Group"}.get(company, company)
    job["category"] = categorize(title, job.get("department", ""))
    job["posted_at"] = d.date().isoformat() if d else None
    job["age_days"] = (NOW - d).days if d else None
    # trust: direct employer feed highest; freshness and salary add
    score = 90 if job["source_type"] == "employer" else 75
    if d and (NOW - d).days <= 7:
        score += 5
    if job.get("salary"):
        score += 3
    if job.get("visa_sponsorship"):
        score += 2
    job["trust"] = min(score, 98)
    job.pop("snippet", None)
    job.pop("department", None)
    return job

def add(jobs, raw):
    j = clean(raw)
    if j:
        jobs.append(j)

# ---------- source adapters ----------
def from_workable(jobs, slug):
    data = fetch_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}")
    seen = set()
    for j in data.get("jobs", []):
        code = j.get("shortcode")
        if code in seen:
            continue
        seen.add(code)
        loc = ", ".join(x for x in [j.get("city"), j.get("country")] if x)
        if not is_gulf(loc + " " + str(j.get("locations", ""))):
            continue
        add(jobs, dict(title=j.get("title"), company=data.get("name", slug),
            location=loc, apply_url=j.get("application_url") or j.get("url"),
            posted_at=j.get("published_on"), department=j.get("department", ""),
            source="Workable", source_type="employer", salary=None,
            visa_sponsorship=False))

def from_smartrecruiters(jobs, cid):
    # country filter keeps volume sane; ae first, then sa/qa/om/kw/bh
    for cc in ["ae", "sa", "qa", "om", "kw", "bh"]:
        url = (f"https://api.smartrecruiters.com/v1/companies/{cid}/postings"
               f"?limit=100&country={cc}")
        data = fetch_json(url)
        for j in data.get("content", []):
            loc = (j.get("location") or {}).get("fullLocation", "")
            add(jobs, dict(title=j.get("name"), company=j.get("company", {}).get("name", cid),
                location=loc,
                apply_url=f"https://jobs.smartrecruiters.com/{cid}/{j.get('id')}",
                posted_at=j.get("releasedDate"),
                department=(j.get("department") or {}).get("label", ""),
                source="SmartRecruiters", source_type="employer",
                salary=None, visa_sponsorship=False))

def from_recruitee(jobs, slug):
    data = fetch_json(f"https://{slug}.recruitee.com/api/offers/")
    for j in data.get("offers", []):
        loc = ", ".join(x for x in [j.get("city"), j.get("country")] if x)
        if not is_gulf(loc):
            continue
        sal = j.get("salary")
        salary = None
        if isinstance(sal, dict) and sal.get("min"):
            salary = f"{sal.get('currency','')} {sal['min']}-{sal.get('max','')}".strip()
        add(jobs, dict(title=j.get("title"), company=j.get("company_name", slug),
            location=loc, apply_url=j.get("careers_apply_url") or j.get("careers_url"),
            posted_at=j.get("published_at"), department=j.get("department", ""),
            source="Recruitee", source_type="employer", salary=salary,
            visa_sponsorship=False))

def from_lever(jobs, slug):
    data = fetch_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    for j in data:
        cats = j.get("categories", {})
        loc = cats.get("location", "") + " " + " ".join(cats.get("allLocations", []))
        if not is_gulf(loc):
            continue
        add(jobs, dict(title=j.get("text"), company=slug.title(),
            location=cats.get("location", ""), apply_url=j.get("applyUrl") or j.get("hostedUrl"),
            posted_at=j.get("createdAt"), department=cats.get("department", ""),
            source="Lever", source_type="employer", salary=None,
            visa_sponsorship=False))

def from_greenhouse(jobs, slug):
    data = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name", "")
        if not is_gulf(loc):
            continue
        add(jobs, dict(title=j.get("title"), company=slug.title(), location=loc,
            apply_url=j.get("absolute_url"), posted_at=j.get("first_published"),
            department="", source="Greenhouse", source_type="employer",
            salary=None, visa_sponsorship=False))

def from_teamtailor(jobs, url):
    data = fetch_json(url)
    items = data.get("items", []) if isinstance(data, dict) else []
    for j in items:
        jp = j.get("_jobposting", {}) or {}
        loc = ""
        try:
            addr = jp["jobLocation"]["address"]
            loc = ", ".join(str(addr.get(k, "")) for k in
                            ("addressLocality", "addressRegion", "addressCountry"))
        except Exception:
            pass
        if loc and not is_gulf(loc):
            continue
        company = ""
        try:
            company = jp["hiringOrganization"]["name"]
        except Exception:
            company = urllib.parse.urlparse(url).hostname.split(".")[0].title()
        add(jobs, dict(title=j.get("title"), company=company, location=loc,
            apply_url=j.get("url"), posted_at=j.get("date_published"),
            department="", source="Teamtailor", source_type="employer",
            salary=None, visa_sponsorship=False))

def from_jsearch(jobs):
    key = os.environ.get("JSEARCH_API_KEY")
    if not key:
        print("JSearch skipped: no JSEARCH_API_KEY in env")
        return
    queries = [("Hotel jobs in Dubai", "ae"), ("Customer service jobs in Dubai", "ae"),
               ("Sales jobs in Dubai", "ae"), ("Teacher jobs in UAE", "ae"),
               ("Admin jobs in Dubai", "ae"), ("Retail jobs in Dubai", "ae")]
    for q, cc in queries:
        url = ("https://api.openwebninja.com/jsearch/search-v2?query=" +
               urllib.parse.quote(q) + f"&country={cc}&date_posted=week&language=en")
        data = fetch_json(url, headers={"x-api-key": key})
        for j in (data.get("data") or {}).get("jobs", []) or data.get("data", []):
            if not isinstance(j, dict):
                continue
            sal = None
            if j.get("job_min_salary"):
                sal = f"{j.get('job_salary_currency','')} {j['job_min_salary']}-{j.get('job_max_salary','')}"
            add(jobs, dict(title=j.get("job_title"), company=j.get("employer_name"),
                location=j.get("job_location") or j.get("job_city") or "",
                apply_url=j.get("job_apply_link"),
                posted_at=j.get("job_posted_at_datetime_utc"),
                department="", source=j.get("job_publisher", "JSearch"),
                source_type="aggregator", salary=sal, visa_sponsorship=False,
                snippet=(j.get("job_description") or "")[:400]))

def main():
    jobs, errors = [], []
    tasks = ([(from_workable, s) for s in WORKABLE] +
             [(from_smartrecruiters, s) for s in SMARTRECRUITERS] +
             [(from_recruitee, s) for s in RECRUITEE] +
             [(from_lever, s) for s in LEVER] +
             [(from_greenhouse, s) for s in GREENHOUSE] +
             [(from_teamtailor, u) for u in TEAMTAILOR])
    for fn, arg in tasks:
        try:
            before = len(jobs)
            fn(jobs, arg)
            print(f"{fn.__name__} {arg}: +{len(jobs)-before}")
        except Exception as e:
            errors.append(f"{fn.__name__} {arg}: {e}")
            print("ERROR", errors[-1])
    try:
        from_jsearch(jobs)
    except Exception as e:
        errors.append(f"jsearch: {e}")
    # dedupe by company+title+location, keep highest trust
    best = {}
    for j in jobs:
        k = re.sub(r"\W+", " ", (j["company"] + " " + j["title"] + " " +
                                 (j["location"] or "")).lower()).strip()
        if k not in best or j["trust"] > best[k]["trust"]:
            best[k] = j
    pool = sorted(best.values(), key=lambda x: (-x["trust"],
                  x["age_days"] if x["age_days"] is not None else 99))
    cats = {}
    for j in pool:
        cats.setdefault(j["category"], []).append(j)
    out = {
        "generated_at": NOW.isoformat(),
        "total_jobs": len(pool),
        "categories": {c: len(v) for c, v in sorted(cats.items(),
                                                     key=lambda x: -len(x[1]))},
        "jobs": pool,
        "errors": errors,
        "source_counts": {t: sum(1 for j in pool if j["source_type"] == t)
                          for t in sorted({j["source_type"] for j in pool})},
        "dropped": DROPPED,
    }
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    print(f"\nTOTAL pool: {len(pool)} jobs")
    for c, n in out["categories"].items():
        print(f"  {c}: {n}")
    print("source_counts:", out["source_counts"])
    print("dropped:", DROPPED)
    print("errors:", len(errors))

if __name__ == "__main__":
    main()
