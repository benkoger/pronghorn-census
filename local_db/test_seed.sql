--
-- Airial Test Fixture Seed Data
--
-- Note: projectmanagement.active_measurements and core.image_footprints are
-- intentionally kept empty here so parallel CI workers (`pytest -n auto`) do
-- not contend on row locks during `bare_survey` / `bare_image` fixture cleanup.
--
DROP SCHEMA IF EXISTS "core" CASCADE;
DROP SCHEMA IF EXISTS "projectmanagement" CASCADE;
DROP SCHEMA IF EXISTS "usermanagement" CASCADE;

\ir ../docs/database/schemas/airial1-2.sql

SET statement_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SET session_replication_role = 'replica';

COPY usermanagement.roles (role_id, name, created, modified, uuid) FROM stdin;
0	NO_ROLE	2025-10-15 20:25:38.800639+00	2025-10-15 20:25:38.800639+00	704240aa-0f52-4922-ba82-5eb7ffb59ceb
1	admin	2026-03-26 21:36:29.153451+00	2026-03-26 21:36:29.153451+00	c147d407-0254-4b2d-ad74-c780e31cdfb7
2	annotator	2026-03-26 21:40:32.462807+00	2026-03-26 21:40:32.462807+00	a443310d-f431-4f60-b6af-1454c39f94a2
\.

COPY usermanagement.users (user_id, username, external_auth_id, external_auth_provider, status, created, modified, last_login, locale, uuid, email, password_hash, default_org_id) FROM stdin;
0	NO_USER	\N	\N	\N	2025-10-15 20:25:38.800639+00	2025-10-15 20:25:38.800639+00	\N	\N	41b27420-292e-4301-835b-d007bbc4533e	\N	\N	0
1	Tuser	\N	manual-token	active	2025-10-17 19:17:04.832213+00	2026-05-07 18:02:18.147225+00	2026-09-21 15:00:26.170425+00	en-us	c1b7cceb-56ab-49a3-aac4-196ac278bdf3	tester@local.host	scrypt:32768:8:1$q5Y9NMLsG0sBNASo$30c67d5eb5e6d327ccdc893274a7fbd2f8fa4c531f97e23b074e20b6f8e2f30af23de885e0b81cf9b7de8aae33428027245cc056314534a5fd7e83d1c846d7ba	1
3	annotator	000000000000000000001	google	active	2026-03-04 16:06:37.602435+00	2026-04-07 15:47:34.387219+00	2026-04-07 21:47:34+00	\N	a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d	annotator@example.com	\N	1
\.

COPY usermanagement.organizations (organization_id, name, logo_url, created, modified, uuid) FROM stdin;
0	NO_ORGANIZATION	\N	2025-10-15 20:25:38.800639+00	2025-10-15 20:25:38.800639+00	65e247dd-ba2e-4430-b130-57b866695d14
1	Uwyo Testing	\N	2026-03-26 21:36:53.408308+00	2026-03-26 21:36:53.408308+00	f383aa1c-1bdf-46fb-87f5-ed37effe17bd
\.

COPY usermanagement.initialization (init_id, first_run) FROM stdin;
1	f
\.

COPY usermanagement.organizations_projects (project_id, organization_id) FROM stdin;
0	0
1	1
\.

COPY usermanagement.organizations_users (user_id, organization_id, role_id) FROM stdin;
0	0	0
1	1	1
3	1	2
\.

COPY projectmanagement.schemas (schema_id, name, created, modified, uuid) FROM stdin;
0	NO_SCHEMA	2025-10-15 20:25:38.800639+00	2025-10-15 20:25:38.800639+00	986ac2db-4172-4d41-ae79-706d7e9e6944
1	Pronghorn Counting	2025-10-09 18:08:21.262908+00	2025-10-09 18:08:21.262908+00	1b9930d5-386d-4132-9afb-e5dbdf43ea23
\.

COPY projectmanagement.labels (label_id, schema_id, label, name, image_link, created, modified, uuid, color) FROM stdin;
0	0	-9999	NO_LABEL	\N	2025-10-15 20:25:38.800639+00	2025-10-15 20:25:38.800639+00	fa647478-3441-4389-aa80-eecf993e3260	#ffffff
6	1	5	hard negative	\N	2025-10-09 18:14:20.520546+00	2025-10-09 18:14:20.520546+00	c4d256f6-aa00-46d8-be10-76185d41d464	#ffffff
2	1	1	cattle	https://upload.wikimedia.org/wikipedia/commons/5/57/Angus_cattle_10.jpg?20190902141839	2025-10-09 18:14:20.520546+00	2025-10-09 18:14:20.520546+00	2d0b8260-4fdb-4fad-b396-3dd983877bf9	#f44336
3	1	2	pronghorn	https://upload.wikimedia.org/wikipedia/commons/d/d5/Pronghorn_antelope_male_antilocapra_americana.jpg	2025-10-09 18:14:20.520546+00	2025-10-09 18:14:20.520546+00	d36185ab-1ae4-42f9-86b8-ec2f98f67693	#ffd966
4	1	3	elk	\N	2025-10-09 18:14:20.520546+00	2025-10-09 18:14:20.520546+00	3ca535a3-7959-4d7f-9ecb-59703ed4cd00	#2986cc
5	1	4	unknown animal	\N	2025-10-09 18:14:20.520546+00	2025-10-09 18:14:20.520546+00	70fe0f02-e4c0-41eb-b7ff-060e0d6acca8	#674ea7
\.

COPY projectmanagement.projects (project_id, name, created, modified, uuid) FROM stdin;
0	NO_PROJECT	2025-10-15 20:25:38.800639+00	2025-10-15 20:25:38.800639+00	9ba9311b-2fd4-4249-a95c-72e9508820ac
1	WGFD Pronghorn	2025-10-09 17:59:26.259335+00	2025-10-09 17:59:26.259335+00	58bb015b-cc74-45a2-b986-def9173cdf86
\.

COPY projectmanagement.models (model_id, schema_id, name, created, modified, uuid, model_type) FROM stdin;
0	0	NO_MODEL	2025-10-15 20:25:38.800639+00	2025-10-15 20:25:38.800639+00	cf2fb182-42ab-41e2-9e28-bfbca414787b	detection
2	1	06-18-2025-18-43-48	2025-10-16 17:16:16.587648+00	2025-10-16 17:16:16.587648+00	f5f4caad-1fd4-46a7-982e-21d396a36d48	detection
\.

COPY projectmanagement.herd_units (herd_unit_id, name, created, modified, uuid, habitable_area) FROM stdin;
0	NO_HERD_UNIT	2025-10-15 20:25:38.800639+00	2025-10-15 20:25:38.800639+00	5d6bae70-2daa-4639-874e-319ff7a77e5e	\N
1	PR527	2025-10-09 18:07:25.528262+00	2025-10-09 18:07:25.528262+00	4317a307-9595-4116-be11-c7584561dd8d	\N
\.

COPY projectmanagement.surveys (survey_id, survey_date, name, additional_info, created, modified, uuid, status, survey_area) FROM stdin;
0	2025-10-15 20:25:38.800639+00	NO_SURVEY	\N	2025-10-15 20:25:38.800639+00	2025-10-15 20:25:38.800639+00	4f39a8e3-38e9-4952-865a-028cbf3012cd	\N	\N
1	2024-06-27 00:00:00+00	PR527-2024-06-27-00	\N	2025-10-09 18:04:40.925235+00	2025-10-09 18:04:40.925235+00	f4c0b5e0-af30-46fa-a276-6169932b6a34	uploaded	\N
2	2024-06-28 00:00:00+00	PR527-2024-06-28-00	\N	2025-10-09 18:04:40.925235+00	2025-10-09 18:04:40.925235+00	a2222222-2222-4222-8222-222222222222	uploaded	\N
\.

COPY projectmanagement.herd_units_models (herd_unit_id, model_id) FROM stdin;
1	2
0	0
\.

COPY projectmanagement.projects_herd_units (project_id, herd_unit_id) FROM stdin;
0	0
1	1
\.

COPY projectmanagement.projects_models (project_id, model_id) FROM stdin;
0	0
1	2
\.

COPY projectmanagement.projects_schemas (project_id, schema_id) FROM stdin;
0	0
1	1
\.

COPY projectmanagement.projects_surveys (survey_id, project_id) FROM stdin;
0	0
1	1
\.

COPY projectmanagement.projects_users (project_id, user_id, role_id) FROM stdin;
0	0	0
1	1	1
1	3	1
\.

COPY projectmanagement.surveys_herd_units (survey_id, herd_unit_id) FROM stdin;
0	0
1	1
\.

COPY projectmanagement.surveys_models (survey_id, model_id) FROM stdin;
1	2
\.

COPY projectmanagement.active_measurements (active_measurement_id, survey_id, label_id, random_seed, retraining_cadence, created, modified, uuid, target_percentage, final_count, final_ci_upper, final_ci_lower, terms) FROM stdin;
1	2	3	42	10	2026-04-28 15:00:00+00	2026-04-28 15:00:00+00	11111111-1111-4111-8111-111111111111	0.5	\N	\N	\N	\N
\.

COPY core.images (image_id, survey_id, herd_unit_id, name, in_training, crops_generated, opened_by_user_id, created, modified, image_length_px, image_width_px, uuid, img_key) FROM stdin;
441	1	1	pr527_by2023_survey1_flight1_00409_20240627_121606.JPG	f	0	0	2025-10-14 19:45:58.728309+00	2026-04-28 19:30:17.357464+00	5504	8256	3f4b25f1-72c7-4333-a9c0-07dd978b461d	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_00409_20240627_121606.JPG
254	1	1	pr527_by2023_survey1_flight1_00222_20240627_120329.JPG	f	0	0	2025-10-14 19:42:00.25887+00	2026-04-28 19:30:12.501796+00	5504	8256	97f3951c-fd16-4352-b746-7dfa0f1db948	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_00222_20240627_120329.JPG
505	1	1	pr527_by2023_survey1_flight1_00473_20240627_121801.JPG	f	0	0	2025-10-14 19:47:20.751+00	2026-04-28 19:30:14.942631+00	5504	8256	bb1592c6-1898-4437-b0aa-f97ff4d519fd	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_00473_20240627_121801.JPG
459	1	1	pr527_by2023_survey1_flight1_00427_20240627_121638.JPG	f	0	0	2025-10-14 19:46:21.663253+00	2025-10-14 19:46:21.663253+00	5504	8256	82fce1ad-7c1f-4270-acc5-dfbc237ef563	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_00427_20240627_121638.JPG
461	1	1	pr527_by2023_survey1_flight1_00429_20240627_121642.JPG	f	0	0	2025-10-14 19:46:24.124002+00	2025-10-14 19:46:24.124002+00	5504	8256	328d7889-8e1d-480d-ba44-2934a05cb568	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_00429_20240627_121642.JPG
384	1	1	pr527_by2023_survey1_flight1_00352_20240627_121421.JPG	f	0	0	2025-10-14 19:44:48.895527+00	2025-10-14 19:44:48.895527+00	5504	8256	e080e8e1-c834-44d4-b94e-2e221bc63c6e	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_00352_20240627_121421.JPG
4398	1	1	pr527_by2023_survey1_flight1_04366_20240627_143029.JPG	f	0	0	2025-10-14 21:12:58.333577+00	2026-04-28 20:49:54.40571+00	5504	8256	0c34f89d-8ab7-4bf4-90ea-e307fd4fbcea	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_04366_20240627_143029.JPG
418	1	1	pr527_by2023_survey1_flight1_00386_20240627_121523.JPG	f	0	0	2025-10-14 19:45:30.769485+00	2026-04-28 20:50:47.277565+00	5504	8256	602db2a3-0958-497e-9075-19d858213d90	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_00386_20240627_121523.JPG
171	1	1	pr527_by2023_survey1_flight1_00139_20240627_120054.JPG	f	0	0	2025-10-14 19:40:14.659239+00	2025-10-14 19:40:14.659239+00	5504	8256	b3b52b8c-b2d4-4866-9bad-ac67e09a0095	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_00139_20240627_120054.JPG
0	0	0	NO_IMAGE	f	0	0	2025-10-30 17:39:21.524674+00	2025-10-30 17:39:21.524674+00	0	0	74cf4104-f65f-4880-95db-f157b4c8f598	NONE
1047	1	1	pr527_by2023_survey1_flight1_01015_20240627_123542.JPG	f	0	0	2025-10-14 19:59:08.273173+00	2026-04-28 19:30:12.55058+00	5504	8256	26be495e-3ec2-41c8-ba14-d0b65726bb67	images/survey/f4c0b5e0-af30-46fa-a276-6169932b6a34/herd_unit/4317a307-9595-4116-be11-c7584561dd8d/image/pr527_by2023_survey1_flight1_01015_20240627_123542.JPG
\.

COPY core.image_metadata (metadata_id, image_id, captured_at, gps_lon, gps_lat, gps_alt_msl_m, yaw_deg, pitch_deg, fov_deg, terrain_elev_m, agl_m, created, modified, uuid, transect_id) FROM stdin;
215	171	2024-06-27 18:00:54.17+00	-105.81300603869262	41.09600109855973	2545.558011	49.29258476430118	-87.24484	39.597786155869	2271	274.558011	2026-11-24 21:37:28.109588+00	2026-11-24 21:37:28.109588+00	2b6447ed-7ce8-44d9-838f-77b45331b720	1
573	459	2024-06-27 18:16:38.47+00	-105.96434491157184	41.23984717291805	2554.885	-130.8180489572443	-91.30963305559033	39.597786155869	2230	324.885	2026-11-24 21:37:37.862841+00	2026-11-24 21:37:37.862841+00	97409240-ca37-44dd-96af-26a34309add6	2
574	461	2024-06-27 18:16:42.07+00	-105.96224194182916	41.238537159181966	2551.317003	-130.679517580932	-91.30954	39.597786155869	2230	321.317003	2026-11-24 21:37:37.891608+00	2026-11-24 21:37:37.891608+00	3294037f-9da2-4cdd-bbef-5789e97c623e	2
4227	384	2024-06-27 18:14:21.54+00	-106.0398290638465	41.29166282855325	2663.356998	-132.26641550515788	-90.5712148847237	39.597786155869	2326	337.356998	2026-11-24 21:39:08.442397+00	2026-11-24 21:39:08.442397+00	20b4e3da-d6ef-48a4-9c0a-241d20eef834	2
4263	1047	2024-06-27 18:35:42.59+00	-105.92423337179095	41.26347994329135	2563.756	48.88860280077853	-89.36900852566585	39.597786155869	2255.194974226877	308.56102577312276	2026-11-24 21:39:09.322359+00	2026-11-24 21:39:09.322359+00	806cbb60-1e28-4384-9932-547f6f8e0e0c	3
4220	441	2024-06-27 18:16:06.37+00	-105.98252732676696	41.25242821123292	2588.452991	-132.20476102868375	-90.3569951072415	39.597786155869	2237	351.452991	2026-11-24 21:39:08.273379+00	2026-11-24 21:39:08.273379+00	43f2c7fc-efe5-4252-b85d-ab5314415eb8	2
4222	254	2024-06-27 18:03:29.07+00	-105.89857495742103	41.151119994024775	2517.498008	48.69381058522629	-92.82623	39.597786155869	2226	291.498008	2026-11-24 21:39:08.320843+00	2026-11-24 21:39:08.320843+00	7efa1798-4774-4805-a400-66582dea0373	1
4242	418	2024-06-27 18:15:23.17+00	-106.00594225762379	41.267961448982696	2620.633987	-131.21056332616087	-91.90866	39.597786155869	2329	291.633987	2026-11-24 21:39:08.819819+00	2026-11-24 21:39:08.819819+00	b1170fe2-eaae-47e8-9786-509689d249d7	2
4614	505	2024-06-27 18:18:01.97+00	-105.91694821721921	41.20895321246459	2520.510989	-130.6071483452485	-89.85243098162238	39.597786155869	2228	292.510989	2026-11-24 21:39:18.196891+00	2026-11-24 21:39:18.196891+00	03894e48-bfdd-4d89-967f-c459154d6087	2
4742	4398	2024-06-27 20:30:29.07+00	-105.29259252477517	41.0832286549004	2686.913978	-131.61301316241563	-91.16446	39.597786155869	2376	310.913978	2026-11-24 21:39:21.441401+00	2026-11-24 21:39:21.441401+00	cf307530-5be9-482e-9ec2-f14d947cd879	9
\.

COPY core.image_footprints (footprint_id, image_id, footprint, has_detection, footprint_metadata, bbox_wsen, footprint_partial, area_m2, area_geodesic_m2, area_sigma_m2, area_q05_m2, area_q95_m2, dem_name, georef_status, n_ties, tie_residual_before_m, rmse_h_m, rmse_p50_m, rmse_p90_m, n_checkpoints, pose_delta, pose_sigma, pose_free, pose_cond, prior_source, gcps, overlay_uri, georef_modified, created, modified, uuid) FROM stdin;
\.

COPY core.reviewed_area (reviewed_area_id, image_id, area_tx, area_ty, area_bx, area_by, reviewed_area_length_px, reviewed_area_width_px, reviewed_by_user_id, created, modified, uuid, name, ra_key, type) FROM stdin;
203	1047	0	2134	2100	4234	2100	2100	1	2026-04-28 14:56:26.385021+00	2026-04-28 14:56:43.858441+00	824727fb-d5b1-4407-bd14-5bd970e5e729	pr527_by2023_survey1_flight1_01015_20240627_123542_crop_0.JPG	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/pr527_by2023_survey1_flight1_01015_20240627_123542_crop_0.JPG	auto cropper
204	1047	2295	1262	4395	3362	2100	2100	1	2026-04-28 14:56:29.099876+00	2026-04-28 14:57:46.348492+00	3c0daf27-9798-4f09-a731-ede9bc58e4b6	pr527_by2023_survey1_flight1_01015_20240627_123542_crop_1.JPG	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/pr527_by2023_survey1_flight1_01015_20240627_123542_crop_1.JPG	auto cropper
209	418	2158	3404	4258	5504	2100	2100	0	2026-04-28 15:25:37.753875+00	2026-04-28 15:25:37.753875+00	060a51fb-0c33-40e5-a7d4-2c85e09c1a55	pr527_by2023_survey1_flight1_00386_20240627_121523_crop_1.JPG	images/602db2a3-0958-497e-9075-19d858213d90/reviewed_area/pr527_by2023_survey1_flight1_00386_20240627_121523_crop_1.JPG	auto cropper
238	4398	4970	0	7070	2100	2100	2100	0	2026-04-28 20:49:53.998975+00	2026-04-28 20:49:53.998975+00	e5d56b95-1ab4-4339-803c-5019a9319faa	pr527_by2023_survey1_flight1_04366_20240627_143029_crop_0.JPG	images/0c34f89d-8ab7-4bf4-90ea-e307fd4fbcea/reviewed_area/pr527_by2023_survey1_flight1_04366_20240627_143029_crop_0.JPG	auto cropper
239	4398	2373	486	4473	2586	2100	2100	0	2026-04-28 20:49:54.257258+00	2026-04-28 20:49:54.257258+00	f187e029-462b-4ad7-9c0e-3463a6d53e4c	pr527_by2023_survey1_flight1_04366_20240627_143029_crop_1.JPG	images/0c34f89d-8ab7-4bf4-90ea-e307fd4fbcea/reviewed_area/pr527_by2023_survey1_flight1_04366_20240627_143029_crop_1.JPG	auto cropper
9043	1047	0	0	2064	2752	2752	2064	0	2026-11-24 21:49:52.37012+00	2026-11-24 21:49:52.37012+00	3fb6bebf-40cd-415b-a7d9-ef37df2a10a9	pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r0c0	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/2x4/pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r0c0	active measurement
9044	1047	2064	0	4128	2752	2752	2064	0	2026-11-24 21:49:52.37012+00	2026-11-24 21:49:52.37012+00	ca6b7317-7091-4506-b169-b920a0e7e42e	pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r0c1	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/2x4/pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r0c1	active measurement
9045	1047	4128	0	6192	2752	2752	2064	0	2026-11-24 21:49:52.37012+00	2026-11-24 21:49:52.37012+00	a46acde0-53bf-4655-b40e-f73f5c16f0d8	pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r0c2	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/2x4/pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r0c2	active measurement
9046	1047	6192	0	8256	2752	2752	2064	0	2026-11-24 21:49:52.37012+00	2026-11-24 21:49:52.37012+00	dff76c64-b29f-4797-8fec-a6f2733899cb	pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r0c3	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/2x4/pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r0c3	active measurement
9047	1047	0	2752	2064	5504	2752	2064	0	2026-11-24 21:49:52.37012+00	2026-11-24 21:49:52.37012+00	69156e5e-6f03-4472-84d9-1f887ce1073f	pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r1c0	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/2x4/pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r1c0	active measurement
9048	1047	2064	2752	4128	5504	2752	2064	0	2026-11-24 21:49:52.37012+00	2026-11-24 21:49:52.37012+00	cb0852da-7e41-425f-bf2e-36c6260265e2	pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r1c1	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/2x4/pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r1c1	active measurement
9049	1047	4128	2752	6192	5504	2752	2064	0	2026-11-24 21:49:52.37012+00	2026-11-24 21:49:52.37012+00	d7216031-c67f-4a1a-8828-f9273b0875db	pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r1c2	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/2x4/pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r1c2	active measurement
9050	1047	6192	2752	8256	5504	2752	2064	0	2026-11-24 21:49:52.37012+00	2026-11-24 21:49:52.37012+00	3400c0d7-f3bf-43b9-9078-1c5e377004b7	pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r1c3	images/26be495e-3ec2-41c8-ba14-d0b65726bb67/reviewed_area/2x4/pr527_by2023_survey1_flight1_01015_20240627_123542.JPG__r1c3	active measurement
\.

COPY core.annotations (annotation_id, label_id, image_id, herd_unit_id, box_tx, box_ty, box_bx, box_by, created_by_user_id, created, modified, uuid, pred_id, type) FROM stdin;
454	3	1047	1	485	3194	521	3211	1	2026-04-28 14:56:26.406668+00	2026-04-28 14:56:26.406668+00	777cb4ef-9bb2-44d2-8800-4271e330f6cb	8838	auto cropper
455	3	1047	1	467	3186	485	3201	1	2026-04-28 14:56:26.424809+00	2026-04-28 14:56:26.424809+00	8d4e47fb-98d1-48af-ade8-7bebe9055e3e	8839	auto cropper
456	3	1047	1	465	3171	485	3182	1	2026-04-28 14:56:26.441452+00	2026-04-28 14:56:26.441452+00	522bc0bc-4b31-411f-aa16-09c0f3695901	8840	auto cropper
457	3	1047	1	464	3160	481	3171	1	2026-04-28 14:56:26.458601+00	2026-04-28 14:56:26.458601+00	ba9affb4-3913-4237-a0b1-fb5bd67b2d4a	8842	auto cropper
458	3	1047	1	3299	2303	3343	2322	1	2026-04-28 14:56:29.113686+00	2026-04-28 14:56:29.113686+00	ddf1a3f6-a754-429b-979a-fd176d89a585	8837	auto cropper
459	3	1047	1	3358	2307	3381	2317	1	2026-04-28 14:56:29.130426+00	2026-04-28 14:56:29.130426+00	2054098e-7e6e-4eab-8fda-e19e2b0dfbd2	8841	auto cropper
463	3	1047	1	3360	2263	3383	2277	1	2026-04-28 14:57:31.933429+00	2026-04-28 14:57:31.933429+00	fde6cf88-a860-4f7b-9071-02b16a065304	0	auto cropper
466	3	418	1	3187	5456	3230	5474	1	2026-04-28 15:25:37.767754+00	2026-04-28 15:25:37.767754+00	262207f5-40d5-412f-8e70-dadd914e227b	2880	auto cropper
528	3	4398	1	6001	796	6039	818	1	2026-04-28 20:49:54.008729+00	2026-04-28 20:49:54.008729+00	b55a524c-9003-466c-90f0-0a1034776d30	36840	auto cropper
529	3	4398	1	3417	1527	3460	1546	1	2026-04-28 20:49:54.266877+00	2026-04-28 20:49:54.266877+00	a6fa4b2a-ee04-4921-afe8-bf5d3a5beed9	36838	auto cropper
530	3	4398	1	3436	1450	3462	1483	1	2026-04-28 20:49:54.282361+00	2026-04-28 20:49:54.282361+00	3fa250c0-e585-4606-9eda-b36ec4cf95ac	36839	auto cropper
531	3	4398	1	3374	1589	3393	1626	1	2026-04-28 20:49:54.294568+00	2026-04-28 20:49:54.294568+00	80effcb2-51de-49f1-ace3-cfce567877c8	36841	auto cropper
\.

COPY core.annotations_reviewed_area (annotation_id, reviewed_area_id) FROM stdin;
454	203
455	203
456	203
457	203
458	204
459	204
463	204
466	209
528	238
529	239
530	239
531	239
\.

COPY core.predictions (pred_id, image_id, model_id, reviewed_by_user_id, label, score, box_tx, box_ty, box_bx, box_by, created, uuid) FROM stdin;
0	0	0	0	0	0	0	0	0	0	2025-10-30 17:39:56.879121+00	899ff069-b644-4ce4-b9f4-ccf513f1d0b2
8837	1047	2	1	2	0.9989665746688843	3299	2303	3343	2322	2025-10-16 21:08:52.837948+00	8a50321b-0c6f-4ad3-bc23-7396530e6b4b
8838	1047	2	1	2	0.9976924657821655	485	3194	521	3211	2025-10-16 21:08:52.847226+00	9e6eefa1-c0a5-475f-95a9-eb79f85c84e3
8839	1047	2	1	2	0.9963130354881287	467	3186	485	3201	2025-10-16 21:08:52.855719+00	2f95170c-a181-4172-b75f-922dc0a33cea
8840	1047	2	1	2	0.9921699166297913	465	3171	485	3182	2025-10-16 21:08:52.865611+00	498f90c3-fe73-4642-bd6c-48b0275ca4ef
8841	1047	2	1	2	0.9887240529060364	3358	2307	3381	2317	2025-10-16 21:08:52.873782+00	46c50556-8d4e-48b9-b456-acfe5f6abf5a
8842	1047	2	1	2	0.9752327799797058	464	3160	481	3171	2025-10-16 21:08:52.882144+00	67ee5b76-dba6-411f-ba3f-a66a933a1396
8843	1047	2	0	2	0.8917691707611084	3358	2266	3380	2276	2025-10-16 21:08:52.890601+00	be95b9bf-cf0e-49b7-9309-74c07314b66a
8844	1047	2	0	2	0.39871475100517273	464	3169	486	3185	2025-10-16 21:08:52.898774+00	88aaec70-5c77-4348-a4ab-6f3e34bf35c5
8846	1047	2	0	2	0.30659839510917664	3350	2265	3380	2284	2025-10-16 21:08:52.9158+00	2c9a95a9-6b71-4fbb-a96c-9e842dea9bde
2804	384	2	0	2	0.9477750062942505	3961	2809	4005	2844	2025-10-16 19:26:19.061649+00	3ca29433-4530-4cdb-934b-e90f7b318831
2805	384	2	0	2	0.5135123133659363	7594	3420	7629	3454	2025-10-16 19:26:19.070647+00	a4111c70-a326-4d5b-8579-69b77d7245a7
2880	418	2	1	2	0.9989228844642639	3187	5456	3230	5474	2025-10-16 19:29:46.472879+00	fabc3df1-1ef2-4f1c-a3a8-5a0c608ee967
2883	418	2	0	2	0.8879359364509583	4190	1885	4208	1900	2025-10-16 19:29:46.49788+00	16be1aea-43d1-426b-b5e9-c89e4f4bd04a
2884	418	2	0	2	0.8661980032920837	4195	1883	4213	1898	2025-10-16 19:29:46.505814+00	4d059569-13bc-46e7-b9a9-f015e6864fc8
3193	441	2	0	2	0.9849904179573059	882	3898	896	3922	2025-10-16 19:37:49.077047+00	88873a9e-f0ac-4764-be15-123c60b9eb76
3194	441	2	0	1	0.9712942242622375	5206	127	5278	216	2025-10-16 19:37:49.085866+00	45576484-2680-44cb-bd38-a448ee915108
3195	441	2	0	2	0.9229804277420044	6126	838	6197	877	2025-10-16 19:37:49.094116+00	da157830-b90e-48ae-948f-56eefc1e4949
3196	441	2	0	2	0.7495207190513611	3577	2893	3597	2915	2025-10-16 19:37:49.102447+00	3948a754-0f7d-4142-9bef-4c40de7cbf3e
3926	505	2	0	2	0.5864393711090088	2465	3073	2487	3088	2025-10-16 19:46:36.881959+00	42f51d1d-779f-4af8-a926-88a3eac732f6
36838	4398	2	1	2	0.9991787075996399	3417	1527	3460	1546	2025-10-17 04:25:11.371497+00	1d5aaef8-051e-4848-8deb-c8f54aa4b130
36839	4398	2	1	2	0.998616099357605	3436	1450	3462	1483	2025-10-17 04:25:11.380486+00	86f16519-4ce0-4642-818c-88293f60ce69
36840	4398	2	1	2	0.9981379508972168	6001	796	6039	818	2025-10-17 04:25:11.388758+00	680ac788-04fd-4327-ae9e-2a2f9c590c88
36841	4398	2	1	2	0.9973178505897522	3374	1589	3393	1626	2025-10-17 04:25:11.396632+00	ecfece49-5b97-44b8-b161-48e20a11e0bb
36842	4398	2	0	2	0.8177897334098816	4155	4542	4194	4577	2025-10-17 04:25:11.404869+00	efc0c3a4-060e-49ab-b64c-dcd9756a6c9b
\.

COPY core.am_units (am_unit_id, next_unit_id, previous_unit_id, active_measurement_id, reviewed_area_id, reg_model_id, dect_model_id, created_by_user_id, model_count, human_count, current_count, current_ci_lower, current_ci_upper, created, modified, uuid, relative_position) FROM stdin;
\.

COPY core.proposal_generations (proposal_generation_id, active_measurement_id, generation, n_labels, model_id, alpha, reviewed_area_ids, raw, proposal, created, modified, uuid) FROM stdin;
\.

-- Synchronize Sequences
--
SELECT setval('core.images_image_id_seq', COALESCE((SELECT MAX(image_id) FROM core.images), 1));
SELECT setval('core.image_metadata_metadata_id_seq', COALESCE((SELECT MAX(metadata_id) FROM core.image_metadata), 1));
SELECT setval('core.image_footprints_footprint_id_seq', COALESCE((SELECT MAX(footprint_id) FROM core.image_footprints), 1));
SELECT setval('core.annotations_annotation_id_seq', COALESCE((SELECT MAX(annotation_id) FROM core.annotations), 1));
SELECT setval('core.predictions_pred_id_seq', COALESCE((SELECT MAX(pred_id) FROM core.predictions), 1));
SELECT setval('core.reviewed_area_reviewed_area_id_seq', COALESCE((SELECT MAX(reviewed_area_id) FROM core.reviewed_area), 1));
SELECT setval('core.am_units_am_unit_id_seq', COALESCE((SELECT MAX(am_unit_id) FROM core.am_units), 1));
SELECT setval('core.proposal_generations_proposal_generation_id_seq', COALESCE((SELECT MAX(proposal_generation_id) FROM core.proposal_generations), 1));
SELECT setval('projectmanagement.active_measurements_active_measurement_id_seq', COALESCE((SELECT MAX(active_measurement_id) FROM projectmanagement.active_measurements), 1));
SELECT setval('projectmanagement.models_model_id_seq', COALESCE((SELECT MAX(model_id) FROM projectmanagement.models), 1));
SELECT setval('projectmanagement.surveys_survey_id_seq', COALESCE((SELECT MAX(survey_id) FROM projectmanagement.surveys), 1));
SELECT setval('projectmanagement.herd_units_herd_unit_id_seq', COALESCE((SELECT MAX(herd_unit_id) FROM projectmanagement.herd_units), 1));
SELECT setval('projectmanagement.labels_label_id_seq', COALESCE((SELECT MAX(label_id) FROM projectmanagement.labels), 1));
SELECT setval('projectmanagement.schemas_schema_id_seq', COALESCE((SELECT MAX(schema_id) FROM projectmanagement.schemas), 1));
SELECT setval('projectmanagement.projects_project_id_seq', COALESCE((SELECT MAX(project_id) FROM projectmanagement.projects), 1));
SELECT setval('usermanagement.users_user_id_seq', COALESCE((SELECT MAX(user_id) FROM usermanagement.users), 1));
SELECT setval('usermanagement.roles_role_id_seq', COALESCE((SELECT MAX(role_id) FROM usermanagement.roles), 1));
SELECT setval('usermanagement.organizations_organization_id_seq', COALESCE((SELECT MAX(organization_id) FROM usermanagement.organizations), 1));
SELECT setval('usermanagement.initialization_init_id_seq', COALESCE((SELECT MAX(init_id) FROM usermanagement.initialization), 1));

SET session_replication_role = 'origin';
