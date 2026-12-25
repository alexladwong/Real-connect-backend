# Admin Role / Permission Matrix

Roles are stored in `audit.StaffRoleAssignment` (custom model, not Django
Groups). `User.is_staff_user` must be true for any admin API access;
`HasRole` then checks active role assignments.

| Capability | super_admin | admin | moderator | verification_officer | support_agent | finance_officer | analytics_viewer |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Dashboard / analytics | ✓ | ✓ | | | | | ✓ |
| User list & detail | ✓ | ✓ | | | ✓ | | |
| User status changes (suspend/reinstate/delete-flag) | ✓ | ✓ | | | | | |
| Verification queue & review | ✓ | ✓ | ✓ | ✓ | | | |
| Report queue & resolve | ✓ | ✓ | ✓ | | ✓ (read) | | |
| Appeals review | ✓ | ✓ | ✓ | | | | |
| Moderation actions (warn/restrict/suspend/ban) | ✓ | ✓ | ✓ | | | | |
| Subscriptions & plans (read) | ✓ | ✓ | | | | ✓ | |
| Payments list & refunds | ✓ | ✓ | | | | ✓ | |
| Support cases (all + assign + notes) | ✓ | ✓ | | | ✓ | | |
| Staff list, role grant/revoke | ✓ | ✓ | | | | | |
| Grant/revoke `admin`/`super_admin` roles | ✓ | | | | | | |
| Staff access toggle (`is_staff_user`) | ✓ | | | | | | |
| Audit log | ✓ | ✓ | | | | | |
| System health | ✓ | ✓ | | | | | |

## Guards implemented

- Only a `super_admin` actor may grant or revoke `admin`/`super_admin` roles
  (`AdminStaffRoleView`, `PRIVILEGED_ROLES`).
- No user may modify their own roles or remove their own staff access
  (prevents self-lockout and privilege self-escalation).
- Granting any role auto-sets `is_staff_user=True` on the target.
- All role/access changes are written to `AuditLog` with actor, role and
  reason.
- `REQUIRE_MFA_FOR_STAFF` (default `True`): staff members without MFA
  receive `mfa_setup_required` at login and must enrol TOTP via
  `/auth/mfa/staff-setup/` + `/auth/mfa/staff-enable/` before a session is
  created. Applies to password and Google sign-in.

## Django Groups

Unused by design. The zero Groups observed in `/admin/` are expected —
roles live in `StaffRoleAssignment`. Do not create parallel role systems.
