"""Amazon ISBN cover import (admin dashboard → /admin/cover-import).

Modules
    sheet          parse the client's 14-column stock sheet (CSV / Excel)
    validate       CODE / ISBN / WEB LINK checks + marketplace allow-list
    matching       ISBN-first comparison against the source listing
    amazon         read Amazon search results and product pages
    google_locator locate the Amazon product page when Amazon search is blocked
    images         cover validation (size, aspect, placeholder detection)
    http           one client, per-host rate limit, cool-downs, retries
    store          Supabase PostgREST access; the ONLY place `books` is written
    runner         one CSV row: search → verify → download → upload → update
    jobs           create/run/pause/resume jobs, manual review actions
    report         downloadable processing report
"""
