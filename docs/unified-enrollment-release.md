# Employee intake

## HR workflow

1. Open **Employee Intake Form**, enter the required details and save a draft.
2. Choose **Upload Documents**. Add a private Aadhaar photo. The back, bank proof and PAN are optional. Use one to six JPG, PNG or PDF files up to 8 MB each.
3. Choose **Scan Documents**. Check the readable fields and complete missing information. Enter the account holder, account number and IFSC if there is no bank proof. If the photo is unclear, replace it or select it for manual entry. A year alone cannot fill a full date of birth.
4. Check the source documents, complete the offline identity check and review the employment details. Choose **Create & Verify Later** to create one Inactive Employee. The bank status stays Pending. **Create & Verify Bank Now** only appears when the two authenticated enrollment methods are available and explicitly released.

A second submission on a linked intake returns the existing Employee. A changed attachment or selection requires a new review. The server uses native Employee permissions and validation, then checks that the new Employee is inactive with no linked user, payment clearance, bank lock or verified flag.

## Manager rollout

The release preserves the owner-authorization hooks and the existing offline identity and manual approval rules. Migration changes the existing intake Client Script only if its prior source matches the expected digest. It also adds **Onboarding Scan Settings**, a System Manager-only single record. The local scanner starts Off on an unconfigured site. An explicit site-level `redanchor_unified_intake_enabled` setting takes precedence. No credentials belong in this form.

1. Back up the current Client Script and confirm the deployed source. Verify the manager-only GET methods `redanchor_onboarding.ocr_health.status` and `redanchor_onboarding.ocr_health.check_english`. The latter returns PASS or ERROR and takes no document. Stop on an unexpected release gate or engine error.
2. With local scanning off, save one clearly fictional intake in Desk. In **Onboarding Scan Settings**, enter that draft ID under **One draft**. The operator must own it and have both System Manager and HR Manager roles. The normal form and normal server validation apply. Keep all provider and payment actions off.
3. Use synthetic private files only. Verify review, correction, stale attachment rejection, Inactive status and Pending bank state. Check one link and no duplicate. Turn the setting Off and clear the trial ID before removing only the controlled test records and attachments.
4. After acceptance, select **HR Managers**. Verify a blank HR intake and an unchanged bank gate. To stop local scanning, select **Off**. Existing manual approval remains available. For an app rollback, restore the prior Client Script from its exact saved source before selecting the former app revision. Retain the inactive control and all approved intake history.

## Scope

Parsing runs locally with the bundled English model. The original source pixels, identification numbers, machine-readable codes, address, account details and PAN never enter the optional external field sheet. The older preview approval still checks its exact crop, source digest and revision. The local control does not turn on external review. That independent route requires explicit retention, logging, access and payload approval.

The existing payment register owns the final decision. The Now action requests `pcr_request_enrollment_bank_check` using only the linked Employee and the reviewed bank revision. The authenticated worker owns `pcr_apply_enrollment_bank_result`. A missing, stale or technical result stays Pending. An adverse result needs manual review. Never use the active payroll queue for an inactive Employee.

## Focused checks

With the declared dependencies and a monospace test font available, run `python -m unittest discover -s tests -p test_unified_enrollment.py` and `node tests/test_enrollment_desk.js`. These exercise local OCR, the form script and a transaction double. Hosted acceptance requires the checks above.
