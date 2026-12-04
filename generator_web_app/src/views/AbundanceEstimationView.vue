<script setup lang="ts">
// Abundance Estimation View (Composition API)
// Author: Owen Martin
// ---------------------------------------------------------------------------------------------------------------------------

import { ref, computed, watch, onMounted, onBeforeUnmount } from "vue";
import { Icon } from "@iconify/vue/dist/iconify.js";
import { useSystemStore } from "@/stores/systemStore";
import { api } from "@/api";
import { AbundanceAdapter } from "@/adapters/abundanceAdapter";
import Verifier from "@/components/verifier/Verifier.vue";
import type { AbundanceEstimate, AbundancePreparation, ReviewedArea } from "@/models";
import type { VerifierItem } from "@/types/verifier";
import {
  abundanceCsv,
  decimal,
  downloadText,
  figuresShown,
  maskedNote,
  percent,
  whole,
} from "@/utils/abundance";

const pStore = useSystemStore();

// View Mode: Overview vs Reviewing
const isReviewing = ref(false);
const adapter = ref<AbundanceAdapter | null>(null);

// Estimate State
const estimate = ref<AbundanceEstimate | null>(null);
const loadingEstimate = ref(false);
const estimateError = ref("");
const waitingMessage = ref<string | null>(null);

// Preparation State
const preparation = ref<AbundancePreparation | null>(null);

const REFRESH_MS = 15000;
let refreshTimer: ReturnType<typeof setInterval> | null = null;

// ---------------------------------------------------------------------------------------------------------------------------

async function refreshPreparation() {
  if (!pStore.CurrentSurvey) {
    preparation.value = null;
    return;
  }
  preparation.value = await api
    .get<AbundancePreparation>("active-measurements/status", {
      survey_id: pStore.CurrentSurvey.uuid,
    })
    .catch(() => null);
}

async function refreshEstimate() {
  if (!pStore.CurrentSurvey) {
    estimate.value = null;
    estimateError.value = "";
    preparation.value = null;
    return;
  }

  loadingEstimate.value = true;
  refreshPreparation();
  try {
    const before = estimate.value;
    const now = await api.get<AbundanceEstimate>("active-measurements/estimate", {
      survey_id: pStore.CurrentSurvey.uuid,
    });
    if (before?.uuid === now.uuid && before.phase === "detection check" && now.phase === "full review") {
      switchNotice.value = true;
    }
    estimate.value = now;
    estimateError.value = "";
  } catch (err) {
    estimate.value = null;
    estimateError.value = err instanceof Error ? err.message : "Could not load the estimate";
  } finally {
    loadingEstimate.value = false;
  }
}

// ---------------------------------------------------------------------------------------------------------------------------

function startReviewing() {
  if (!pStore.CurrentSurvey) return;

  adapter.value = new AbundanceAdapter({
    surveyUuid: pStore.CurrentSurvey.uuid,
    herdUnitId: pStore.CurrentHerdUnit?.herd_unit_id,
    onWaiting: (message) => {
      waitingMessage.value = message;
      // No tile follows the submit while the next one cannot be served
      if (message !== null) refreshDueEstimate();
    },
    onSubmitted: () => (estimateDue = true),
  });
  isReviewing.value = true;
}

async function onVerifierDone() {
  isReviewing.value = false;
  adapter.value = null;
  waitingMessage.value = null;
  switchNotice.value = false;
  finishArmed.value = false;
  activeTile.value = null;
  await refreshEstimate();
}

// Set when the review passes from the detection check to the full review
const switchNotice = ref(false);
const activeTile = ref<ReviewedArea | null>(null);

// Set by a submit; the estimate is refreshed once the next tile is on screen, so its seconds of
// replay are not spent while the reviewer waits for the tile
let estimateDue = false;

function refreshDueEstimate() {
  if (!estimateDue) return;
  estimateDue = false;
  refreshEstimate();
}

function onActiveCrop(item: VerifierItem) {
  activeTile.value = (item.rawItem as ReviewedArea) ?? null;
  refreshDueEstimate();
}

// The regressor's expected count of the tile. A small one reads <0.01, not 0.00, which would say
// the tile is empty.
const expectedText = computed(() => {
  const tile = activeTile.value;
  if (!tile || tile.expected_count === undefined) return "";
  const expected = tile.expected_count < 0.01 ? "<0.01" : tile.expected_count.toFixed(2);
  return `${expected} animals expected in this tile.`;
});

// The score the drafted boxes cleared, as the API reports it with each tile
const draftThreshold = computed(() => activeTile.value?.draft_threshold ?? null);
const thresholdText = computed(() =>
  draftThreshold.value === null ? "" : ` higher than ${draftThreshold.value.toFixed(3)} probability`,
);

// The figures are withheld during the detection check and until figures_from tiles
const showFigures = computed(() => figuresShown(estimate.value));
const figuresNote = computed(() => maskedNote(estimate.value));

const phaseLabel = computed(() => {
  const e = estimate.value;
  if (!e || !e.check_units || e.phase === null) return "";
  return e.phase === "detection check"
    ? `Detection check: tile ${Math.min(e.n_reviewed + 1, e.check_units)} of ${e.check_units}`
    : "Full review";
});

// Yellow until the interval reaches its target, then green
const precisionClass = computed(() => {
  const e = estimate.value;
  if (!e || e.relative_ci === null || e.target === null) return "";
  // Green only once the stop rule is met: the interval has stayed within the target
  return e.stop_recommended_at !== null ? "text-success" : "text-warning";
});

// ---------------------------------------------------------------------------------------------------------------------------
// Progress

const progress = computed(() => {
  if (!estimate.value || estimate.value.n_units === 0) return 0;
  return (100 * estimate.value.n_reviewed) / estimate.value.n_units;
});

// Share of the way from the first interval to the target interval
const precision = computed(() => {
  const e = estimate.value;
  if (!e || e.relative_ci === null || e.target === null || e.relative_ci <= 0) return 0;
  return Math.min(100, (100 * e.target) / e.relative_ci);
});

const statusVariant = computed(() => {
  switch (estimate.value?.status) {
    case "measuring":
      return "primary";
    case "waiting for refit":
    case "waiting for proposal":
      return "warning";
    case "target met":
    case "finished":
    case "exhausted":
      return "success";
    default:
      return "secondary";
  }
});

const completed = computed(
  () => estimate.value?.status === "finished" || estimate.value?.status === "exhausted",
);

const statusLabel = computed(() => {
  if (completed.value) return "Completed estimate";
  if (estimate.value?.status === "target met") return "Target reached";
  return estimate.value?.status ?? "";
});

const canReview = computed(() => {
  const status = estimate.value?.status;
  return (
    pStore.CurrentSurvey !== undefined &&
    (status === "measuring" || status === "waiting for refit" || status === "target met")
  );
});

// ---------------------------------------------------------------------------------------------------------------------------
// Finishing and resuming. The stop rule only recommends finishing; the reviewer finishes. Before
// the rule is met, a first click asks again.

const targetReached = computed(() => estimate.value?.stop_recommended_at != null);
const finishArmed = ref(false);

// Tiles left before stopping is recommended, while the interval is within the target but has
// not stayed there long enough
const stepsRemaining = computed(() => {
  const e = estimate.value;
  if (!e || e.stop_expected_at === null) return null;
  return Math.max(0, e.stop_expected_at - e.n_reviewed);
});
const finishing = ref(false);
const finishError = ref("");

async function finishMeasurement() {
  const uuid = estimate.value?.uuid;
  if (!uuid || finishing.value) return;
  if (!targetReached.value && !finishArmed.value) {
    finishArmed.value = true;
    return;
  }

  finishing.value = true;
  finishError.value = "";
  try {
    await api.post(`active-measurements/${uuid}/finish`);
    // The overview shows the completed estimate at once; the figures follow from the refresh
    if (estimate.value) estimate.value = { ...estimate.value, status: "finished", can_resume: true };
    onVerifierDone();
  } catch (err) {
    finishError.value = err instanceof Error ? err.message : "Could not finish the measurement";
  } finally {
    finishing.value = false;
  }
}

// The completed estimate as a CSV, offered on the overview once the measurement is finished
function exportCsv() {
  const survey = pStore.CurrentSurvey;
  if (!estimate.value || !survey) return;
  const day = new Date().toISOString().slice(0, 10);
  const name = survey.name.replace(/[^\w.-]+/g, "_");
  downloadText(
    `abundance_${name}_${day}.csv`,
    abundanceCsv(estimate.value, survey, preparation.value?.label ?? null),
  );
}

const resuming = ref(false);

async function continueRefining() {
  const uuid = estimate.value?.uuid;
  if (!uuid || resuming.value) return;
  resuming.value = true;
  estimateError.value = "";
  try {
    await api.post(`active-measurements/${uuid}/resume`);
    // The review opens at once; the estimate is refreshed behind it
    if (estimate.value) {
      const status = estimate.value.stop_recommended_at != null ? "target met" : "measuring";
      estimate.value = { ...estimate.value, status, can_resume: false };
    }
    startReviewing();
    refreshEstimate();
  } catch (err) {
    estimateError.value = err instanceof Error ? err.message : "Could not resume the measurement";
  } finally {
    resuming.value = false;
  }
}

const reviewDisabledReason = computed(() => {
  if (!pStore.CurrentProject) return "Select a project in the header";
  if (!pStore.CurrentHerdUnit) return "Select a herd unit in the header";
  if (!pStore.CurrentSurvey) return "Select a survey in the header";
  const missing = preparation.value?.steps.find((step) => !step.done);
  if (missing) return `Preparation is not finished: ${missing.label.toLowerCase()}`;
  if (estimateError.value) return "Could not load the estimate";
  switch (estimate.value?.status) {
    case "not prepared":
      return "This survey has not been prepared for abundance estimation";
    case "waiting for proposal":
      return "The survey is still being prepared";
    case "finished":
      return "The estimate is complete";
    case "exhausted":
      return "The estimate is complete: every tile has been reviewed";
    default:
      return "";
  }
});

// ---------------------------------------------------------------------------------------------------------------------------
// Reactivity Watchers

watch(
  () => pStore.CurrentProject,
  async (newProj) => {
    pStore.clear_models();
    if (newProj) {
      await pStore.get_project_models();
      if (!pStore.CurrentModel && pStore.models.length > 0) {
        pStore.set_current_model(pStore.models[0]);
      }
    }
  },
  { immediate: true },
);

watch(
  () => pStore.CurrentModel,
  async (newModel) => {
    pStore.clear_schemas();
    pStore.clear_labels();
    if (newModel) {
      await pStore.get_model_schema();
      await pStore.get_schema_labels();
    }
  },
  { immediate: true },
);

watch(() => pStore.CurrentSurvey, refreshEstimate, { immediate: true });

onMounted(async () => {
  if (pStore.projects.length === 0) {
    await pStore.get_projects();
  }
  refreshTimer = setInterval(() => {
    if (!isReviewing.value) refreshEstimate();
  }, REFRESH_MS);
});

onBeforeUnmount(() => {
  if (refreshTimer) clearInterval(refreshTimer);
});
</script>

<template>
  <!-- Reviewing Mode -->
  <div v-if="isReviewing && adapter" class="h-100 w-100 d-flex flex-column flex-grow-1 overflow-hidden" style="min-height: 0; flex: 1 1 0;">
    <!-- Running Estimate Strip: one line, so the tile below gets the height -->
    <div
      class="bg-body-secondary border border-secondary-subtle rounded-3 px-3 py-1 mb-2 shadow-sm d-flex align-items-center flex-wrap gap-3 flex-shrink-0 small"
    >
      <Icon icon="gis:measure-area" class="text-primary fs-5" />
      <span class="d-inline-flex align-items-baseline gap-1 text-nowrap">
        <span class="fw-semibold text-secondary">Tiles</span>
        <span class="font-monospace">{{ whole(estimate?.n_reviewed) }} / {{ whole(estimate?.n_units) }}</span>
      </span>
      <span class="d-inline-flex align-items-baseline gap-1 text-nowrap" :title="figuresNote">
        <span class="fw-semibold text-secondary">Count</span>
        <span class="font-monospace fw-bold" :class="precisionClass">{{ showFigures ? whole(estimate?.count) : "–" }}</span>
      </span>
      <span class="d-inline-flex align-items-baseline gap-1 text-nowrap" :title="figuresNote">
        <span class="fw-semibold text-secondary">95%</span>
        <span class="font-monospace">{{ showFigures ? `${whole(estimate?.ci_lower)} – ${whole(estimate?.ci_upper)}` : "–" }}</span>
      </span>
      <span class="d-inline-flex align-items-baseline gap-1 text-nowrap" :title="figuresNote">
        <span class="fw-semibold text-secondary">Interval / target</span>
        <span class="font-monospace">{{ showFigures ? `±${percent(estimate?.relative_ci)}` : "–" }} / ±{{ percent(estimate?.target) }}</span>
      </span>
      <!-- Finishing is offered once the figures are shown: not during the detection check or
           before figures_from tiles, when the estimate is too early to record -->
      <span
        v-if="estimate && estimate.n_reviewed > 0 && showFigures"
        class="d-inline-flex align-items-center gap-2 text-nowrap"
        title="The tile on screen counts only once it is submitted"
      >
        <span :class="targetReached ? 'text-success fw-semibold' : 'text-secondary'">
          {{ targetReached ? "Target reached, finish active measurement?" : "Finish active measurement?" }}
        </span>
        <BButton
          size="sm"
          class="py-0"
          :variant="targetReached ? 'success' : 'outline-secondary'"
          :disabled="finishing || finishArmed"
          @click="finishMeasurement"
        >
          <BSpinner v-if="finishing && !finishArmed" small class="me-1" />
          Yes
        </BButton>
      </span>
      <span v-if="figuresNote" class="text-secondary fst-italic">{{ figuresNote }}</span>
      <BBadge
        v-if="phaseLabel"
        :variant="estimate?.phase === 'detection check' ? 'info' : 'secondary'"
        class="ms-auto"
      >
        {{ phaseLabel }}
      </BBadge>
      <BBadge
        v-if="estimate"
        :variant="statusVariant"
        class="text-capitalize"
        :class="{ 'ms-auto': !phaseLabel }"
      >
        {{ statusLabel }}
      </BBadge>
    </div>

    <BAlert :model-value="finishArmed && !targetReached" variant="warning" class="mb-2 py-2 flex-shrink-0">
      <template v-if="stepsRemaining !== null">
        It's recommended to wait until the estimate has stabilized at the target
        ({{ whole(stepsRemaining) }} steps remaining). Are you sure you are ready to stop?
      </template>
      <template v-else>
        The confidence interval is still wider than the {{ percent(estimate?.target) }} target, are
        you sure you are ready to stop?
      </template>
      Stopping finalizes the estimate and prepares it for download, but you can continue afterwards
      if you want to make the bounds tighter.
      <span class="d-inline-flex gap-2 ms-2">
        <BButton size="sm" variant="warning" class="py-0" :disabled="finishing" @click="finishMeasurement">
          <BSpinner v-if="finishing" small class="me-1" />
          Finish anyway
        </BButton>
        <BButton size="sm" variant="outline-secondary" class="py-0" :disabled="finishing" @click="finishArmed = false">
          Keep reviewing
        </BButton>
      </span>
    </BAlert>

    <BAlert :model-value="finishError !== ''" variant="danger" dismissible class="mb-2 py-2 flex-shrink-0" @update:model-value="finishError = ''">
      <strong>The measurement was not finished.</strong> {{ finishError }}
    </BAlert>

    <BAlert :model-value="waitingMessage !== null" variant="warning" class="mb-2 py-2 flex-shrink-0">
      <BSpinner small class="me-2" />
      <strong>The next tile cannot be served yet.</strong> {{ waitingMessage }} The page keeps
      asking and loads the tile when it is ready.
    </BAlert>

    <BAlert v-model="switchNotice" variant="info" dismissible class="mb-2 py-2 flex-shrink-0">
      <strong>The detection check is complete.</strong> From here tiles are drawn across the whole
      survey. Most will be empty and open with no boxes. On every tile, delete boxes that are not
      animals and draw the animals the detector missed; an empty tile counts as much as an
      occupied one, so submit each as it is.
    </BAlert>

    <Verifier
      :adapter="adapter"
      :labels="pStore.labels"
      fit="height"
      :grid="4"
      @done="onVerifierDone"
      @update:active-crop="onActiveCrop"
    >
      <template #below-stage>
        <div class="small text-secondary mt-1 px-1 flex-shrink-0">
          <Icon icon="material-symbols:psychology-outline" class="me-1 text-primary" />
          <strong v-if="expectedText" class="text-body">{{ expectedText }}</strong>
          <span v-else>The expected count for this tile is not known.</span>
          The boxes mark where the detector scored{{ thresholdText }}: delete the ones that are not
          animals, draw the animals it missed, and search the whole tile, not only the boxes. B hides
          the boxes; ] and [ step through the grid's cells.
        </div>
      </template>
    </Verifier>
  </div>

  <!-- Overview Mode -->
  <BRow v-else g="3" class="mx-0 w-100 flex-grow-1 overflow-y-auto align-items-start" style="min-height: 0;">
    <!-- LEFT MENU: Context & Session Controls -->
    <BCol cols="12" lg="4" xl="3">
    <div
      class="bg-body-secondary border border-secondary-subtle rounded-3 p-3 shadow-sm d-flex flex-column gap-3"
    >
      <div class="d-flex align-items-center gap-2 flex-shrink-0">
        <Icon icon="gis:measure-area" class="text-primary fs-3" />
        <div>
          <h5 class="mb-0 fw-bold">Abundance Estimation</h5>
          <small class="text-secondary">
            Review sampled tiles to estimate the survey count
          </small>
        </div>
      </div>

      <hr class="my-0 border-secondary-subtle" />

      <div
        class="p-2 rounded-2 bg-body-tertiary border border-secondary-subtle small d-flex flex-column gap-1 flex-shrink-0"
      >
        <div class="d-flex justify-content-between align-items-center">
          <span class="text-secondary fw-semibold">Project:</span>
          <span
            class="fw-bold text-truncate ms-2"
            :class="pStore.CurrentProject ? 'text-primary' : 'text-danger'"
          >
            {{ pStore.CurrentProject?.name || "Select in header" }}
          </span>
        </div>
        <div class="d-flex justify-content-between align-items-center">
          <span class="text-secondary fw-semibold">Herd Unit:</span>
          <span
            class="fw-bold text-truncate ms-2"
            :class="pStore.CurrentHerdUnit ? 'text-primary' : 'text-danger'"
          >
            {{ pStore.CurrentHerdUnit?.name || "Select in header" }}
          </span>
        </div>
        <div class="d-flex justify-content-between align-items-center">
          <span class="text-secondary fw-semibold">Survey:</span>
          <span
            class="fw-bold text-truncate ms-2"
            :class="pStore.CurrentSurvey ? 'text-primary' : 'text-danger'"
          >
            {{ pStore.CurrentSurvey?.name || "Select in header" }}
          </span>
        </div>
      </div>

      <!-- Tiles Reviewed Stat Box -->
      <div
        class="p-3 rounded-2 bg-body-tertiary border border-secondary-subtle d-flex align-items-center justify-content-between flex-shrink-0"
      >
        <div>
          <div class="small fw-semibold text-secondary">Tiles Reviewed</div>
          <small class="text-muted">
            of {{ whole(estimate?.n_units) }} in the survey
          </small>
        </div>
        <div class="fs-4 fw-bold font-monospace text-primary">
          <BSpinner v-if="loadingEstimate && !estimate" small variant="primary" />
          <span v-else>{{ whole(estimate?.n_reviewed) }}</span>
        </div>
      </div>

      <div class="flex-shrink-0">
        <BButton variant="outline-secondary" size="sm" class="w-100" @click="refreshEstimate">
          <Icon icon="material-symbols:refresh" class="me-1" />
          Refresh Estimate
        </BButton>
        <BButton v-if="completed" variant="outline-secondary" size="sm" class="w-100 mt-2" @click="exportCsv">
          <Icon icon="material-symbols:download" class="me-1" />
          Download Abundance CSV
        </BButton>
      </div>

      <div class="mt-auto pt-2 flex-shrink-0">
        <BButton
          v-if="estimate?.can_resume"
          variant="primary"
          size="lg"
          class="w-100 py-2 fw-bold d-flex align-items-center justify-content-center gap-2 shadow-sm"
          :disabled="resuming"
          @click="continueRefining"
        >
          <BSpinner v-if="resuming" small />
          <Icon v-else icon="material-symbols:play-arrow-rounded" class="fs-4" />
          Continue Refining
        </BButton>
        <div v-if="estimate?.can_resume" class="text-muted small mt-2 text-center">
          The estimate is complete. Continuing reviews more tiles in the same order and refines it.
        </div>
        <BButton
          v-else
          variant="primary"
          size="lg"
          class="w-100 py-2 fw-bold d-flex align-items-center justify-content-center gap-2 shadow-sm"
          :disabled="!canReview"
          @click="startReviewing"
        >
          <Icon icon="material-symbols:play-arrow-rounded" class="fs-4" />
          {{ estimate && estimate.n_reviewed > 0 ? "Continue Reviewing" : "Start Reviewing" }}
        </BButton>
        <div
          v-if="!estimate?.can_resume && !canReview && reviewDisabledReason"
          class="text-muted small mt-2 text-center"
        >
          {{ reviewDisabledReason }}
        </div>
      </div>
    </div>
    </BCol>

    <!-- RIGHT MAIN: Estimate & Guide -->
    <BCol cols="12" lg="8" xl="9">
    <div
      class="d-flex flex-column bg-body-tertiary rounded-3 border border-secondary-subtle shadow-sm p-4 gap-4"
    >
      <!-- Running Estimate Card -->
      <BCard class="border-secondary-subtle shadow-sm bg-body flex-shrink-0" no-body>
        <BCardBody class="p-4">
          <div class="d-flex align-items-center gap-2 mb-3">
            <Icon icon="material-symbols:monitoring" class="text-primary fs-3" />
            <BCardTitle class="mb-0 fw-bold" title-tag="h5">
              {{ completed ? "Completed Estimate" : "Running Estimate" }}
            </BCardTitle>
            <BBadge v-if="estimate" :variant="statusVariant" class="ms-auto text-capitalize">
              {{ statusLabel }}
            </BBadge>
          </div>

          <BCardText v-if="!pStore.CurrentSurvey" class="text-secondary mb-0">
            Select a survey in the header to see its estimate.
          </BCardText>
          <BCardText v-else-if="estimateError" class="text-secondary mb-0">
            {{ estimateError }}
          </BCardText>
          <BCardText v-else-if="estimate?.status === 'not prepared'" class="text-secondary mb-0">
            The estimate starts once the survey's preparation is finished.
          </BCardText>
          <BCardText v-else-if="estimate && estimate.n_reviewed === 0" class="text-secondary mb-0">
            No tiles have been reviewed yet. The estimate appears after the first reviewed tile and
            tightens as more are reviewed.
          </BCardText>

          <template v-else-if="estimate">
            <BRow g="3" class="mb-3">
              <BCol cols="12" md="4">
                <BCard class="h-100 bg-body-tertiary border-secondary-subtle" body-class="p-3">
                  <div class="small fw-semibold text-secondary">Estimated count</div>
                  <template v-if="showFigures">
                    <div class="fs-2 fw-bold font-monospace" :class="precisionClass || 'text-primary'">{{ whole(estimate.count) }}</div>
                    <div class="small text-secondary">
                      95% interval {{ whole(estimate.ci_lower) }} – {{ whole(estimate.ci_upper) }}
                    </div>
                  </template>
                  <template v-else>
                    <div class="fs-2 fw-bold text-primary font-monospace">–</div>
                    <div class="small text-secondary">{{ figuresNote }}</div>
                  </template>
                </BCard>
              </BCol>
              <BCol cols="12" md="4">
                <BCard class="h-100 bg-body-tertiary border-secondary-subtle" body-class="p-3">
                  <div class="small fw-semibold text-secondary">Density</div>
                  <template v-if="showFigures">
                    <div class="fs-2 fw-bold text-primary font-monospace">
                      {{ decimal(estimate.density_per_km2, 2) }}
                      <span class="fs-6 fw-semibold text-secondary">per km²</span>
                    </div>
                    <div class="small text-secondary">
                      {{ decimal(estimate.density_ci_lower_per_km2, 2) }} –
                      {{ decimal(estimate.density_ci_upper_per_km2, 2) }} over
                      {{ estimate.area_m2 === null ? "—" : decimal(estimate.area_m2 / 1e6, 1) }} km²
                    </div>
                  </template>
                  <template v-else>
                    <div class="fs-2 fw-bold text-primary font-monospace">–</div>
                    <div class="small text-secondary">
                      over {{ estimate.area_m2 === null ? "—" : decimal(estimate.area_m2 / 1e6, 1) }} km²
                    </div>
                  </template>
                </BCard>
              </BCol>
              <BCol cols="12" md="4">
                <BCard class="h-100 bg-body-tertiary border-secondary-subtle" body-class="p-3">
                  <div class="small fw-semibold text-secondary">Interval half-width</div>
                  <div class="fs-2 fw-bold text-primary font-monospace">
                    {{ showFigures ? `±${percent(estimate.relative_ci)}` : "–" }}
                  </div>
                  <div class="small text-secondary">target ±{{ percent(estimate.target) }}</div>
                </BCard>
              </BCol>
            </BRow>

            <div class="small fw-semibold text-secondary mb-1">
              Tiles reviewed: {{ whole(estimate.n_reviewed) }} of {{ whole(estimate.n_units) }}
              ({{ decimal(progress, 1) }}%)
            </div>
            <BProgress :value="progress" :max="100" height="0.6rem" class="mb-3" />

            <div class="small fw-semibold text-secondary mb-1">Precision toward target</div>
            <BProgress :value="showFigures ? precision : 0" :max="100" variant="success" height="0.6rem" />
          </template>
        </BCardBody>
      </BCard>

      <!-- Overall Abundance Card -->
      <BCard
        v-if="estimate?.abundance && showFigures"
        class="border-secondary-subtle shadow-sm bg-body flex-shrink-0"
        no-body
      >
        <BCardBody class="p-4">
          <div class="d-flex align-items-center gap-2 mb-3">
            <Icon icon="material-symbols:landscape-outline" class="text-primary fs-3" />
            <BCardTitle class="mb-0 fw-bold" title-tag="h5">Overall Abundance</BCardTitle>
          </div>
          <BRow g="3" class="mb-3">
            <BCol cols="12" md="6">
              <BCard class="h-100 bg-body-tertiary border-secondary-subtle" body-class="p-3">
                <div class="small fw-semibold text-secondary">Abundance</div>
                <div class="fs-2 fw-bold text-primary font-monospace">
                  {{ whole(estimate.abundance.abundance) }}
                </div>
                <div class="small text-secondary">
                  95% interval {{ whole(estimate.abundance.ci_lower) }} –
                  {{ whole(estimate.abundance.ci_upper) }} over
                  {{ decimal(estimate.abundance.habitable_area_m2 / 1e6, 0) }} km² of habitat
                </div>
              </BCard>
            </BCol>
            <BCol cols="12" md="6">
              <BCard class="h-100 bg-body-tertiary border-secondary-subtle" body-class="p-3">
                <div class="small fw-semibold text-secondary">Animals in the surveyed area</div>
                <div class="fs-2 fw-bold text-primary font-monospace">
                  {{ whole(estimate.abundance.count.value) }}
                </div>
                <div class="small text-secondary">
                  the estimated count after an overlap factor of
                  {{ decimal(estimate.abundance.overlap_factor, 3) }} for animals seen twice
                </div>
              </BCard>
            </BCol>
          </BRow>
          <BTableSimple small responsive class="mb-0 small">
            <BThead>
              <BTr>
                <BTh>Source of uncertainty</BTh>
                <BTh class="text-end">Alone</BTh>
                <BTh class="text-end">Abundance interval from it alone</BTh>
              </BTr>
            </BThead>
            <BTbody>
              <BTr>
                <BTd>Count, from the tiles reviewed</BTd>
                <BTd class="text-end font-monospace">±{{ percent(estimate.abundance.count.relative_sigma) }}</BTd>
                <BTd class="text-end font-monospace">
                  {{ whole(estimate.abundance.count.abundance_interval[0]) }} –
                  {{ whole(estimate.abundance.count.abundance_interval[1]) }}
                </BTd>
              </BTr>
              <BTr>
                <BTd>Surveyed area, from the georeferencing</BTd>
                <BTd class="text-end font-monospace">±{{ percent(estimate.abundance.area.relative_sigma) }}</BTd>
                <BTd class="text-end font-monospace">
                  {{ whole(estimate.abundance.area.abundance_interval[0]) }} –
                  {{ whole(estimate.abundance.area.abundance_interval[1]) }}
                </BTd>
              </BTr>
              <BTr>
                <BTd>
                  Representation, {{ estimate.abundance.representation.n_transects }} transects
                  standing for the habitat
                </BTd>
                <BTd class="text-end font-monospace">
                  ±{{ percent(estimate.abundance.representation.relative_sigma) }}
                </BTd>
                <BTd class="text-end font-monospace">
                  {{ whole(estimate.abundance.representation.abundance_interval[0]) }} –
                  {{ whole(estimate.abundance.representation.abundance_interval[1]) }}
                </BTd>
              </BTr>
            </BTbody>
          </BTableSimple>
        </BCardBody>
      </BCard>

      <!-- Preparation Card -->
      <BCard
        v-if="preparation"
        class="border-secondary-subtle shadow-sm bg-body flex-shrink-0"
        no-body
      >
        <BCardBody class="p-4">
          <div class="d-flex align-items-center gap-2 mb-3">
            <Icon icon="material-symbols:checklist-rounded" class="text-primary fs-3" />
            <BCardTitle class="mb-0 fw-bold" title-tag="h5">Preparation</BCardTitle>
            <BBadge :variant="preparation.ready ? 'success' : 'warning'" class="ms-auto">
              {{ preparation.ready ? "Ready" : "In progress" }}
            </BBadge>
          </div>
          <BListGroup flush class="border border-secondary-subtle rounded-2 overflow-hidden">
            <BListGroupItem
              v-for="step in preparation.steps"
              :key="step.key"
              class="d-flex align-items-start gap-3 py-2 px-3 bg-body-tertiary"
            >
              <Icon
                :icon="step.done ? 'material-symbols:check-circle-rounded' : 'material-symbols:pending-outline'"
                :class="step.done ? 'text-success' : step.optional ? 'text-secondary' : 'text-warning'"
                width="22"
                class="flex-shrink-0"
              />
              <div class="d-flex flex-column">
                <span class="small fw-semibold">
                  {{ step.label }}
                  <BBadge v-if="step.optional" variant="secondary" class="ms-1">optional</BBadge>
                </span>
                <span class="small text-secondary">{{ step.detail }}</span>
              </div>
            </BListGroupItem>
          </BListGroup>
        </BCardBody>
      </BCard>

      <!-- Guide Card -->
      <BCard class="border-secondary-subtle shadow-sm bg-body flex-shrink-0" no-body>
        <BCardBody class="p-4">
          <div class="d-flex align-items-center gap-2 mb-3">
            <Icon icon="material-symbols:info-outline" class="text-primary fs-3" />
            <BCardTitle class="mb-0 fw-bold" title-tag="h5">About Abundance Estimation</BCardTitle>
          </div>
          <BCardText class="text-secondary">
            <strong>Abundance Estimation</strong> counts the animals in a survey from a sample of
            its imagery. Each image is cut into eight tiles, and tiles are served one at a time,
            chosen so that tiles likely to hold animals are reviewed more often. The estimate
            corrects for that choice, so it stays unbiased.
          </BCardText>
          <BCardText class="text-secondary">
            Each tile opens with the detector's boxes already drawn. Delete the boxes that are not
            animals, adjust the ones that are, and search the whole tile for animals the detector
            missed. Then press <kbd>Enter</kbd> to submit and load the next tile.
            Every box left on the tile is counted as an animal, so a tile with no animals is
            submitted with no boxes. Once the interval has stayed within its target, the page
            recommends finishing; you decide when to finish. A completed estimate can be refined
            further with <strong>Continue Refining</strong>.
          </BCardText>
          <BCardText v-if="estimate?.check_units" class="text-secondary mb-0">
            The review has two phases. In the <strong>detection check</strong>, the first
            {{ estimate.check_units }} tiles are the ones most likely to hold animals, and you
            confirm which of the detector's boxes are real. In the <strong>full review</strong>
            that follows, tiles are drawn across the whole survey and you look for both mistakes:
            boxes that are not animals, and animals with no box. The page tells you when the
            change happens. The estimate is shown in yellow until its interval reaches the target,
            then in green.
          </BCardText>
        </BCardBody>
      </BCard>
    </div>
    </BCol>
  </BRow>
</template>
