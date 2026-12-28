app_name = "redanchor_onboarding"
app_title = "REDANCHOR Onboarding"
app_publisher = "REDANCHOR Management"
app_description = "Employee onboarding, OCR and HR automation"
app_email = "info@redanchor.in"
app_license = "MIT"

doctype_js = {
    "Employee Intake Form": "public/js/intake_approval.js",
    "OTP Authorization Register": "public/js/owner_authorization_register.js",
}
app_include_js = ["/assets/redanchor_onboarding/js/owner_authorization_dialog.js"]

doc_events = {
    "File": {"after_insert": [
        "redanchor_onboarding.upload_trigger.validate_scan_copy_upload",
        "redanchor_onboarding.enrollment_documents.validate_unified_upload",
    ]},
    "Employee": {
        "before_validate": "redanchor_onboarding.enrollment_bank.invalidate_edited_bank_details",
        "before_save": "redanchor_onboarding.owner_authorization.runtime.guard_employee",
    },
    "Notification Log": {"before_insert": "redanchor_onboarding.owner_authorization.runtime.guard_mail_notification"},
    "OTP Authorization Register": {
        "validate": "redanchor_onboarding.owner_authorization.runtime.guard_audit_update",
        "on_trash": "redanchor_onboarding.owner_authorization.runtime.guard_audit_delete",
    },
    "OTP Authorization Event": {
        "validate": "redanchor_onboarding.owner_authorization.runtime.guard_audit_update",
        "on_trash": "redanchor_onboarding.owner_authorization.runtime.guard_audit_delete",
    },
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

# Owner email authorization: inert until the explicit site gates and pilot target are set.
override_doctype_class = {
    "Email Queue": "redanchor_onboarding.owner_authorization.runtime.AuthorizationEmailQueue",
}
override_whitelisted_methods = {
    "email_delivery_service.controller.update_status":
        "redanchor_onboarding.owner_authorization.runtime.managed_mail_status",
}
has_permission = {
    "Email Queue": "redanchor_onboarding.owner_authorization.runtime.queue_permission",
    "OTP Authorization Register": "redanchor_onboarding.owner_authorization.runtime.owner_permission",
    "OTP Authorization Event": "redanchor_onboarding.owner_authorization.runtime.owner_permission",
}
permission_query_conditions = {
    "Email Queue": "redanchor_onboarding.owner_authorization.runtime.queue_query",
    "OTP Authorization Register": "redanchor_onboarding.owner_authorization.runtime.owner_query",
    "OTP Authorization Event": "redanchor_onboarding.owner_authorization.runtime.owner_query",
}
scheduler_events = {"cron": {"* * * * *": ["redanchor_onboarding.owner_authorization.runtime.cleanup"]}}

boot_session = "redanchor_onboarding.owner_authorization.runtime.boot_session"
