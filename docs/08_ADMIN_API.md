# Admin API

Staff-only endpoints under `/api/v1/admin-api/`, gated by `HasRole` against `StaffRoleAssignment`.

## Roles

`super_admin`, `admin`, `moderator`, `verification_officer`, `support_agent`, `finance_officer`, `analytics_viewer`.

## Endpoints

| Endpoint | Roles | Description |
|---|---|---|
| `GET /admin-api/users/` | support+ | Search users by email/id/status |
| `GET /admin-api/users/{id}/` | support+ | User detail incl. staff roles |
| `POST /admin-api/users/{id}/status/` | admin+ | Suspend/reactivate; writes `AuditLog` |
| `GET /admin-api/audit/` | admin+ | Audit trail, filterable by action/target |
| `POST /admin-api/support-cases/` | any active | Create support case |
| `GET /admin-api/support-cases/list/` | any active | Own cases |
| `GET /admin-api/support-cases/admin/` | support+ | All cases |
| `POST /admin-api/support-cases/admin/{id}/` | support+ | Update status/resolution |

Related staff queues already live under `/api/v1/moderation/` (reports, actions, appeals), `/api/v1/verification/staff/` (verification queue/review), and `/api/v1/payments/refunds/` (finance).

Every admin mutation writes an `AuditLog` row with actor, role, action, target and details.
