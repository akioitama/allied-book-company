"""Vocabulary shared by the runner, the API and the admin page."""

from __future__ import annotations

PENDING = "Pending"
VALIDATING = "Validating"
SEARCHING = "Searching Source"
MATCH_FOUND = "Match Found"
ISBN_VERIFIED = "ISBN Verified"
IMAGE_DOWNLOADED = "Image Downloaded"
IMAGE_UPLOADED = "Image Uploaded"
DB_UPDATED = "Database Updated"
NEEDS_REVIEW = "Needs Manual Review"
NOT_FOUND = "Not Found"
FAILED = "Failed"
SKIPPED = "Skipped"

# Order the admin page uses for its summary tiles and the report.
ALL_STATUSES = (
    PENDING,
    VALIDATING,
    SEARCHING,
    MATCH_FOUND,
    ISBN_VERIFIED,
    IMAGE_DOWNLOADED,
    IMAGE_UPLOADED,
    DB_UPDATED,
    NEEDS_REVIEW,
    NOT_FOUND,
    FAILED,
    SKIPPED,
)

# Statuses that mean "this row is finished for now".
TERMINAL = (DB_UPDATED, NEEDS_REVIEW, NOT_FOUND, FAILED, SKIPPED)

# What happens after a review decision, per action.
APPROVE = "approve"
REJECT = "reject"
SKIP = "skip"
RETRY = "retry"
ACTION_STATUS = {
    APPROVE: DB_UPDATED,
    REJECT: FAILED,
    SKIP: SKIPPED,
    RETRY: PENDING,
}

# Report grouping (section 14 of the brief).
REPORT_GROUP = {
    DB_UPDATED: "1. Successfully updated",
    NOT_FOUND: "2. No matching ISBN found",
    NEEDS_REVIEW: "8. Needs manual approval",
    FAILED: "3./6./7./9. Failed (see error)",
    SKIPPED: "10. Skipped",
}

JOB_ACTIVE = ("running", "paused")
