app_name = "redanchor_onboarding"
app_title = "REDANCHOR Onboarding"
app_publisher = "REDANCHOR Management"
app_description = "Employee onboarding, OCR and HR automation"
app_email = "info@redanchor.in"
app_license = "MIT"

doctype_js = {"Employee Intake Form": "public/js/intake_approval.js"}

doc_events = {
    "File": {"after_insert": [
        "redanchor_onboarding.upload_trigger.validate_scan_copy_upload",
        "redanchor_onboarding.enrollment_documents.validate_unified_upload",
    ]},
    "Employee": {"before_validate": "redanchor_onboarding.enrollment_bank.invalidate_edited_bank_details"},
    "Employee Intake Form": {
        "before_validate": [
            "redanchor_onboarding.approval.protect_employee_link",
            "redanchor_onboarding.upload_trigger.protect_scan_metadata",
            "redanchor_onboarding.enrollment_documents.protect_document_review",
        ],
    },
}

after_migrate = [
    "redanchor_onboarding.scan_schema.install_scan_fields",
    "redanchor_onboarding.enrollment_schema.install_unified_enrollment",
]
