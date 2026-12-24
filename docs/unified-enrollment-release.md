# Unified Enrollment release candidate

Base: `71cc3d2c7ca39b038280c9651787c067fa684bd9`. Main flow and all four micro-workflows were approved on 24 December 2026 at 12:12 IST. This candidate targets Employee Intake Form only.

## Desk flow

Upload a private Aadhaar photo, then add the back, bank proof or PAN when useful. **Scan Documents** reads the complete batch of JPG, PNG and PDF attachments inside ERPNext. Bank holder, account number and IFSC are required before creation. Bank proof and PAN are optional. HR checks one set of suggestions, corrects the saved values and chooses **Create & Verify Bank Now** or **Create & Verify Later**. Existing nonempty fields are preserved. A partially read date or ambiguous character stays blank.

The approved Aadhaar photo is tied to the private File and its bytes. If automatic classification fails, HR can identify the correct attachment in the same review. The existing offline Aadhaar check remains required at approval. No raw document pixels are used to create the optional OpenAI field sheet.

## Field mapping

- Verify on intake: `custom_hr_first_name`, `custom_hr_middle_name`, `custom_hr_last_name`, `custom_hr_full_dob`, `custom_hr_gender`, `aadhaar_number`, `aadhaar_address`, and the new optional `custom_enrollment_pin_code`. Preserve an existing permanent address. For an unsplit name, show the literal printed name for HR review.
- Reviewed financial details: existing intake `bank_account_number`, `ifsc_code`, `bank_name`, `pan_number`, plus `custom_enrollment_bank_holder`. Employee uses existing `bank_ac_no`, `ifsc_code`, `bank_name`, `pan_number`. The reviewed holder is stored in the new hidden Password field and read server-side using `employee.get_password("custom_enrollment_bank_holder")`. The new opaque `custom_enrollment_bank_revision` binds that review.
- Native Employee validation remains authoritative. Metadata receipt `QibK6yFH76YyDuBU` confirms the current site still requires fields including full DOB, gender, joining date, client, notice and probation, permanent address, CTC and working hours. Salary mode and overtime multiplier keep their existing native validation and defaults. Creation remains Inactive, with no added payroll or activation step.

## Existing #27 integration

After the Employee commit, the Now action may call the exact existing contract `pcr_request_enrollment_bank_check(employee_id, bank_revision)` only when `redanchor_enrollment_pcr_route_verified` is explicitly true. The Later action records the reviewed revision for the same master and makes no request. A technical failure leaves **Pending**. The authoritative PCR result owns **Verified** or **Needs manual review**. Enrollment marks neither itself. An ordinary supported bank edit invalidates the Enrollment revision and clears the existing verified flag. The #27 handler must independently compare the current full account and IFSC, holder and revision before accepting a result.

The contract at https://chatgpt.com/space/page_ce354e36c1d48191947a233ca3edfdad is the authority. The observed live n8n workflow `PdIt3ELDxmV5Nj2r` is the fixed-input Test workflow. Its published ERP commit is Active-only. Keep the PCR flag off until #27 deploys and accepts the scoped inactive Enrollment request and callback. Readback must demonstrate a stale-IFSC response is rejected and actual technical failure remains Pending.

## Native acceptance and controlled rollout

1. Verify the deployed baseline commit and back up the exact existing `REDANCHOR Onboarding - Review Scan Preview` Client Script. The candidate migration updates only its known source hash and adds scoped fields. First deploy with all Enrollment flags absent or false. The old manual approval remains available and the rejected pilot controls are hidden in Desk. The existing fictional n8n workflow is independent.
2. Stage an English Tesseract model from https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0. The tested `eng.traineddata` SHA-256 is `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2`. Set `redanchor_enrollment_tessdata` to its approved absolute directory. No per-scan package or model download occurs. Verify the wheel dependencies and migrate before setting `redanchor_unified_intake_enabled=true` in an isolated acceptance context.
3. Run one native, provider-free fictional Desk pass with JPG, PNG and PDF. Check private multi-upload, suggestions, ordinary field corrections, both action choices (Now stays Pending with #27 off), one Inactive Employee under concurrent approval, and owned-fixture cleanup. The automated tests execute local OCR and a Frappe application seam. They do not represent a hosted Frappe migration or live Desk acceptance.
4. The supplied n8n export has no credential references, no public trigger, no retries and no success/error/manual/progress execution saving. When allowed, bind only the existing scoped ERP and OpenAI credentials. Keep it unpublished and leave `redanchor_enrollment_external_release` unset until the exact OpenAI project retention, n8n host logging and binary pruning, private pull path and outbound projection have been verified. The projection redraws only name, full DOB and gender on a new canvas. It excludes identifiers, QR, account data, PAN and address. Use only approved fictional input for the first transport check.

Rollback the two feature flags first. This restores default manual approval and keeps both provider paths off. If the prior Desk presentation is required, restore the original Client Script from its exact saved source/export after comparing the installed candidate. No Employee or source attachment changes are part of the rollback.
