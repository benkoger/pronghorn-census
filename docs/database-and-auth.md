# Database & Authorization Architecture

This document details the database layer, PostgreSQL schemas based on the canonical DDL in `docs/database/schemas/airial1-2.sql`, the custom Psycopg3 abstraction, PostGIS spatial extensions, and the Relationship-Based Access Control (ReBAC) system.

---

## 1. Database Schemas (PostgreSQL 17 + PostGIS 3.5)

The database schema is partitioned into three PostgreSQL schemas, with PostGIS spatial types hosted in `public`:

### Custom Enum Types
* **`core.activity_type`**: `'auto cropper'`, `'active measurement'`
* **`projectmanagement.model_type`**: `'detection'`, `'regression'`, `'depth estimation'`
* **`projectmanagement.survey_status`**: `'uploaded'`, `'preparing'`, `'ready for measurement'`, `'measuring'`, `'finished'`
* **`usermanagement.user_status`**: `'active'`, `'invited'`, `'disabled'`

---

### `core` Schema
Handles aerial survey imagery, georeferenced spatial footprints, telemetry metadata, computer vision inference, spatial review crops, and census units:
* **`images`**: Metadata for raw survey frames (`name`, `img_key` in S3, pixel dimensions `image_length_px`, `image_width_px`, `in_training`, `crops_generated`, `opened_by_user_id`, `uuid`).
* **`image_metadata`**: Flight telemetry and camera orientation records linked 1:1 to images (`image_id`, `captured_at`, `gps_lon`, `gps_lat`, `gps_alt_msl_m`, `yaw_deg`, `pitch_deg`, `fov_deg`, `terrain_elev_m`, `agl_m`, `transect_id` flight line numbered from 0 within the survey or -1 for none, `uuid`).
* **`image_footprints`**: Georeferenced spatial footprint polygons and camera pose solve records linked 1:1 to images (`image_id`, `footprint` polygon, `footprint_metadata` polygon, `has_detection`, `bbox_wsen`, `footprint_partial`, `area_m2`, `area_geodesic_m2`, `dem_name`, `georef_status`, `rmse_h_m`, pose deltas, `gcps` JSONB, `uuid`).
* **`predictions`**: Candidate detections produced by CV models (`score`, bounding box `box_tx`, `box_ty`, `box_bx`, `box_by`, integer `label`, `model_id`, `uuid`).
* **`reviewed_area`**: Bounded spatial crops produced by Auto-Cropper (default $2100 \times 2100$ px, `ra_key` in S3, `type` of `core.activity_type`, `reviewed_by_user_id`, `uuid`).
* **`annotations`**: Verified ground-truth bounding boxes (`label_id`, `image_id`, `pred_id`, `herd_unit_id`, `type`, `created_by_user_id`, `uuid`).
* **`am_units`**: Active measurement census units (`model_count`, `human_count`, `current_count`, `relative_position`, confidence intervals), linked to their neighbours through `previous_unit_id` and `next_unit_id`.
* **`proposal_generations`**: One row per generation of a measurement's sampling proposal (`active_measurement_id`, `generation`, `n_labels`, `model_id`, `alpha`, and the whole-vector columns `reviewed_area_ids`, `raw`, `proposal`), unique on (`active_measurement_id`, `generation`).
* **`training`**: Junction table (`reviewed_area_id`, `model_id`) tracking crops used for model training.
* **`annotations_reviewed_area`**: Spatial junction table (`annotation_id`, `reviewed_area_id`).

---

### `projectmanagement` Schema
Manages survey organizational hierarchies, geographic herd units, models, and taxonomies:
* **`projects`**: Top-level research or census projects (`name`, `uuid`).
* **`herd_units`**: Wildlife management units / geographic boundaries (`name`, `habitable_area`, `uuid`).
* **`surveys`**: Specific flight campaigns conducted within a herd unit (`name`, `survey_date`, `status` of `survey_status`, `survey_area`, `additional_info`, `uuid`).
* **`models`**: Computer vision models deployed for assisted labeling (`name`, `schema_id`, `model_type`, `uuid`).
* **`schemas`**: Classification taxonomies defining valid categories for a model (`name`, `uuid`).
* **`labels`**: Class definitions (`name`, numeric `label`, `schema_id`, `color`, `image_link`, `uuid`).
* **`active_measurements`**: Abundance measurement definitions (`survey_id`, `label_id`, `target_percentage`, `final_count`, `final_ci_upper`, `final_ci_lower`, `random_seed`, `retraining_cadence`, `terms` JSONB holding the survey terms of the abundance once posted, `uuid`).
* **Relationship / Junction Tables**:
  * `projects_users` (`project_id`, `user_id`, `role_id`)
  * `projects_schemas` (`project_id`, `schema_id`)
  * `projects_herd_units` (`project_id`, `herd_unit_id`)
  * `projects_models` (`project_id`, `model_id`)
  * `projects_surveys` (`survey_id`, `project_id`)
  * `surveys_models` (`survey_id`, `model_id`)
  * `surveys_herd_units` (`survey_id`, `herd_unit_id`)
  * `herd_units_models` (`herd_unit_id`, `model_id`)

---

### `usermanagement` Schema
Manages authentication, system initialization, and multi-tenancy:
* **`users`**: User accounts (`username`, `email`, `password_hash`, `external_auth_id`, `external_auth_provider`, `status` of `user_status`, `last_login`, `locale`, `uuid`).
* **`roles`**: System roles (`name`, `uuid`).
* **`organizations`**: Multi-tenant organizations (`name`, `logo_url`, `uuid`).
* **`initialization`**: System bootstrap status flag (`first_run boolean NOT NULL DEFAULT true`).
* **Junction Tables**:
  * `organizations_projects` (`project_id`, `organization_id`)
  * `organizations_users` (`user_id`, `organization_id`, `role_id`)

---

## 2. Database Abstraction Layer (Strictly NO ORM)

Airial intentionally avoids traditional ORMs like SQLAlchemy or Tortoise. Aerial census data involves high-volume spatial points, bounding boxes, and large image metadata tables where ORM abstractions introduce noticeable serialization overhead and unpredictable query generation.

### Abstraction Mechanics (`airial_api/database/database.py`)
1. **Connection Pooling**: Managed via `psycopg_pool.ConnectionPool`. Configured with health checks, max lifetime (290s), and automatic cleanup.
2. **Context Decorator (`@connect`)**: Wraps database operations, automatically borrowing a connection and cursor from the pool unless one is explicitly passed in.
3. **Safe SQL Composition**: Uses `psycopg.sql` (`Identifier`, `Placeholder`, `Composed`) via helper functions in `query_builder.py` to prevent SQL injection while maintaining raw query performance.
4. **Pydantic Model Mapping**: Deserializes SQL result sets into typed Pydantic models (`database/object_models/`) using `psycopg.rows.class_row`.
5. **PostgreSQL Enum Registration**: Enums (`projectmanagement.model_type`, `core.activity_type`) are registered automatically on newly opened connections.

### Dual Identifier Pattern
All primary entities support two identifiers:
* **Serial Integer ID (`<entity>_id`)**: Fast internal foreign keys and integer indexing.
* **UUID (`uuid`)**: Public, URL-safe identifiers used in API endpoints, frontend state, and SpiceDB relationships.

The codebase defines:
```python
PrimaryKey = int | UUID
Keyring(pkey: int, uuid: UUID)
```
Queries dynamically resolve whether an integer or UUID was passed using `resolve_identifier()` and `filter_by_object_ids()` in `query_builder.py`.

---

## 3. Schema Migrations (Atlas)

Database schema changes are managed with [Atlas](https://atlasgo.io/) in the `local_db/migrations/` directory:
* Versioned SQL migration files are tracked with an integrity checksum in `local_db/migrations/atlas.sum`.
* The canonical schema definition for reference is maintained in `docs/database/schemas/airial1-2.sql`.
* Ephemeral development diffing and migration applications are executed against the running `prong_gres` database container.

---

## 4. Authorization & Permissions (SpiceDB ReBAC)

Airial implements fine-grained Relationship-Based Access Control (ReBAC) powered by [SpiceDB](https://authzed.com/spicedb) (based on Google's Zanzibar paper).

### Object Hierarchy (`airial_api/database/spicedb_schema/schema.zed`)
```
platform (root)
  └── organization (root, admin, annotator)
        └── project (annotator)
              ├── herd_unit
              │     └── survey
              │           ├── active_measurement
              │           │     └── am_unit
              │           └── image
              │                 ├── image_metadata
              │                 ├── image_footprint
              │                 ├── prediction
              │                 ├── reviewed_area
              │                 └── annotation
              └── model
                    └── schema
                          └── label
```

### Permission Enforcement
* Child objects inherit access from parent containers (e.g., access to an `image` implies access to its child `predictions`, `reviewed_areas`, and `annotations`).
* Permissions are evaluated with sub-millisecond gRPC checks.
* **Explicit Route Decorators (`airial_api/app/decorators/`)**:
  * Request/query Pydantic schemas inherit from `RequestBase` (`IdQuery`, `BulkRequest`, `ResourceRequest`, `BatchRequest[ItemT]`) and declare their SpiceDB targets via `auth_targets()`; each `DBbase` entity declares `__spice_type__`.
  * Each route pairs `@login_required` (and `@validate()`, where applicable) with the decorator matching its request structure:
    * `@path_permission_required(ModelCls, param, permission)` for path parameters.
    * `@query_permission_required(permission)` for `IdQuery` query models.
    * `@body_permission_required(permission)` for `ResourceRequest` bodies.
    * `@bulk_permission_required(permission, ModelCls=None, allow_missing=False)` for `BulkRequest` (`object_ids`) and `BatchRequest` (`requests`) payloads.
  * Resolves integer primary keys / `Keyring` payloads to verified UUIDs via `base.bulk_get` (or uses `base._exists` for single UUIDs).
  * Issues a single batched SpiceDB `BulkCheckPermission` request for the authenticated `current_user`, returning HTTP `401` if unauthorized.
* **Relationship Writes**: When entities are created or linked, `Database.write_spice_relationships()` writes the graph edge to SpiceDB.

---

## 5. Cache & Session Store (Valkey)

* **Valkey DB 0 (Flask-Session)**: Stores server-side session payloads signed cryptographically with `SECRET_KEY`. Cookies are set with `SameSite=Lax`.
* **Valkey DB 1 (Flask-Caching)**: Short-term cache for image byte buffers (TTL 500s) to avoid repeated S3 requests during active cropping sessions, and the working state of active measurements.

Python objects are stored msgpack-serialised (`packb` / `unpackb`), never pickled. The API keeps no state in the process: it runs under several gunicorn workers, so anything one request needs from another lives here or in PostgreSQL.

**Active measurement keys** (`app/proposal_store.py`, behind the `/api/v1/active-measurements` and `/api/v1/survey-maps` routes). The durable record of a measurement is its row, with its terms, and its rows in `core.proposal_generations` and `core.am_units`; the cache only saves rebuilding them on every request.

| Key | Holds | Written by | Dropped by |
| :--- | :--- | :--- | :--- |
| `am_state_<measurement uuid>` | msgpacked `MeasurementState`: unit order, serving order, latest expected counts | `load` on a miss, `save` after a new generation | finish, delete, the reset tool |
| `am_terms_<measurement uuid>` | msgpacked `SurveyTerms` of the abundance, from the measurement row | `POST /terms`, and `load_terms` on a miss | finish, delete, the reset tool |
| `am_area_<measurement uuid>` | msgpacked float: the ground area of the units' images, the union of their footprints | the first estimate that needs it | finish, delete, the reset tool |
| `am_threshold_<measurement uuid>` | msgpacked float: the detector score the current generation drafts boxes at | the first served unit of a generation | a posted generation, finish, delete, the reset tool |
| `am_boxes_<measurement uuid>` | msgpacked `PlacedBoxes`: the detector's boxes at that score, placed on the ground | the first estimate, map or terms request of a generation | a posted generation, finish, delete, the reset tool |

No key expires. Losing them (a Valkey restart, no persistence in production) costs one rebuild from the rows on the next request.
