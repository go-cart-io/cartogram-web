<script setup lang="ts">
import type { useStudy } from '../composables/useStudy'

const props = defineProps<{ study: ReturnType<typeof useStudy> }>()
const { code, busy, days, message, participate } = props.study
</script>

<template>
  <fieldset class="border rounded p-2 mb-3" v-bind:disabled="busy">
    <legend class="fs-6 fw-semibold">Optional suitability study demo</legend>
    <p>Use synthetic data only. Help us test how people respond to suitability warnings.</p>
    <p>
      If you join, the authors can review your selected data, regions, units, area and population
      inputs, map settings, checks, answers, and generation outcomes. We save custom shapes only for
      maps shown in a question. Test records expire after {{ days }} days.
    </p>
    <p>
      You can use every feature without joining. This choice is independent of analytics. To delete
      your study records, withdraw below or give your private code to the demo operator.
    </p>
    <template v-if="code">
      <p>
        Save your private withdrawal code <code class="text-break">{{ code }}</code>
      </p>
      <button type="button" class="btn btn-outline-secondary" v-on:click="participate(false)">
        Withdraw and delete
      </button>
    </template>
    <div v-else class="d-flex flex-wrap gap-2">
      <button type="button" class="btn btn-outline-primary" v-on:click="participate(true)">
        Join demo
      </button>
      <button type="button" class="btn btn-outline-secondary" v-on:click="participate(false)">
        No thanks
      </button>
    </div>
    <div role="status">{{ message }}</div>
  </fieldset>
</template>
