# Feature Specification: Request Schema Hierarchy & Modular ReBAC Decorators

Branch `fix/rebac-request-models-and-decorators` off `origin/indev`. Addresses GitLab issues [#17](https://gitlab.arcc.uwyo.edu/bkoger/airial-core-infrastructure/-/work_items/17) and [#18](https://gitlab.arcc.uwyo.edu/bkoger/airial-core-infrastructure/-/work_items/18).

## 1. Overview

Every endpoint in `airial_api/app/routers/` expects a fixed, statically known request structure, yet the previous `@permission_required` decorator in `airial_api/app/decorators.py` inspected raw `request.args`, JSON bodies, dumped Pydantic models, and path `kwargs` on every request to infer SpiceDB targets from `*_id` / `*_ids` parameter names. That pattern caused two problems:

1. **Authorization gaps (#17)**: Resources absent from `MODEL_MAP` or `check_exist` (such as `survey`, `active_measurement`, `am_unit`, `project`, `model`, `schema`, `prediction`, `reviewed_area`, `annotation`), plural `*_ids` / `Keyring` payloads, and `object_ids` bulk lookups bypassed SpiceDB checks, while `active_measurement` and `am_unit` lacked `permission access` in `schema.zed`.
2. **Maintainability and latency (#18)**: Implicit parameter scraping depended on decorator ordering with `@validate()`, forced conflicting endpoint semantics (`404` vs. `200 []` vs. `409`) into one function, and ran redundant DB queries before handlers fetched the same rows.

This change introduces a minimal Pydantic request inheritance hierarchy (`RequestBase`) mirroring `DBbase`, replaces `app/decorators.py` with a modular `app/decorators/` package, and pairs each route with an explicit decorator matching its request type.

## 2. Goals

**Security & Correctness.**
- Enforce SpiceDB permissions on all hierarchical ReBAC resources defined in `airial_api/database/spicedb_schema/schema.zed`, including `active_measurement` and `am_unit`.
- Keep `local_db/backup.zed` synchronized with `schema.zed`.
- Guarantee `@login_required` runs before authorization checks on all protected routes.

**Architecture & Performance.**
- Consolidate API request/query Pydantic schemas under `RequestBase` (`IdQuery`, `BulkRequest`, `ResourceRequest`, `BatchRequest[ItemT]`), eliminating dead/duplicate query models (`ProjectQuery`, `LabelQuery`, `PredictionQuery`).
- Move SpiceDB type names (`__spice_type__`) onto `DBbase` models rather than maintaining a parallel alias dictionary in the decorator layer.
- Split `app/decorators.py` into `app/decorators/` (`__init__.py`, `roles.py`, `common.py`, `permissions.py`) with dedicated decorators:
  - `path_permission_required(model_cls, param, permission)`
  - `query_permission_required(permission)`
  - `body_permission_required(permission)`
  - `bulk_permission_required(permission, model_cls=None, allow_missing=False)`

## 3. Core Concepts

- **Request Inheritance (`object_models/base.py`)**:
  - `RequestBase(BaseModel)`: Defines `auth_targets() -> list[AuthTarget]` so every validated request model declares its own SpiceDB targets explicitly.
  - `IdQuery(RequestBase)`: Base for query-string lookup models (`ActiveMeasurementQuery`, `SurveyMapQuery`, `OverlayQuery`, `ImageCropsQuery`, `UserQuery`, `RAQuery`, `AutoCropperBatchQuery`, and `BulkRequest`).
  - `ResourceRequest(RequestBase)`: Base for single-resource create, update, and action bodies (`Create*Req`, `Update*Req`, presigned/crop/tile/proposal payloads).
  - `BatchRequest(RequestBase, Generic[ItemT])`: Typed replacement for `BulkRequestModel` used by `BulkCreateAnnotationReq`, `BulkUpdateAnnotationsReq`, and `BulkDeleteAnnotationsReq`.
- **Explicit Route Pairing (`app/decorators/permissions.py`)**:
  - Decorators do zero payload scanning. Each route binds `@login_required` -> `@validate()` (where applicable) -> the exact `*_permission_required` decorator for its contract.
  - Single-UUID checks use `base._exists` (avoiding `SELECT *`); integer PKs and multi-ID batches resolve via one `base.bulk_get` per model; all targets are verified in one `base.bulk_check_permission` call.

## 4. Edge Cases

| Scenario | Expected behaviour |
| :--- | :--- |
| Unauthenticated request to any protected route | `@login_required` returns `401` before DB lookups. |
| Single resource `<int:id>` or `<uuid:id>` does not exist | `404` before SpiceDB check. |
| `GET /api/v1/predictions?object_ids=<unknown_uuid>` | `bulk_permission_required(Prediction, allow_missing=True)` lets the handler return `200 []`, while checking SpiceDB on any found predictions. |
| `Keyring` with mismatched `pkey` and `uuid` | `400` rejected before SpiceDB check. |
| `POST /api/v1/active-measurements/<id>/proposals` | `path_permission_required` checks `active_measurement_id`; `CreateProposalReq.auth_targets()` checks `reviewed_area_ids` and optional `model_id` in SpiceDB, and `create_generation` verifies `reviewed_area_ids` belong to the measurement's survey. |
| Production SpiceDB deployment | Requires running `zed schema write airial_api/database/spicedb_schema/schema.zed` against production SpiceDB. |

## 5. Acceptance Criteria

- [x] `schema.zed` defines `is_root` and `access` permissions on `active_measurement` and `am_unit`, applied to `prong_spicedb` and dumped to `local_db/backup.zed`.
- [x] All request/query models inherit from `RequestBase` (`IdQuery`, `BulkRequest`, `ResourceRequest`, `BatchRequest`) and unused query classes (`ProjectQuery`, `LabelQuery`, `PredictionQuery`) are removed.
- [x] `app/decorators/` replaces `app/decorators.py` with `path_permission_required`, `query_permission_required`, `body_permission_required`, `bulk_permission_required`, and `roles_required`.
- [x] All routers in `airial_api/app/routers/` use explicit decorator pairing and consistent `@login_required` -> `@validate()` -> `*_permission_required` ordering.
- [x] Full API test suite passes (`uv run pytest -n auto --dist loadscope testing/`: 168 passed in 22.38s) and documentation (`AGENTS.md`, `docs/database-and-auth.md`, `docs/architecture.md`) is updated.
