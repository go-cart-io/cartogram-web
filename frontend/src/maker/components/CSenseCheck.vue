<script setup lang="ts">
import { ref, computed, nextTick } from 'vue'
import { Modal } from 'bootstrap'
import * as d3 from 'd3'
import type { FeatureCollection, Feature } from 'geojson'
import { useProjectStore } from '../stores/project'
import type { StudyEvent } from '../composables/useStudy'

const store = useProjectStore()

const props = defineProps<{
  onStudyEvent?: (event: StudyEvent) => void
  columns: Array<{
    index: number
    label: string
  }>
}>()

const emit = defineEmits<{
  proceed: [switchColumns: string[]]
  backToData: []
}>()

let modalInstance: Modal | null = null
const modalEl = ref<HTMLElement | null>(null)
const mapContainer = ref<HTMLElement | null>(null)
const currentStep = ref(0)

const columnsToSwitch = ref<string[]>([])

const currentCol = computed(() => props.columns[currentStep.value] ?? null)

const regionPair = computed(() => {
  if (!currentCol.value) return null
  const items = store.dataTable.items
  const label = currentCol.value.label
  const geojson = store.geojsonData
  const regionCol = store.geojsonRegionCol
  if (items.length < 2 || !geojson) return null

  const featuresByRegion = new Map<string, Feature>()
  for (const f of geojson.features) {
    if (f.properties) {
      featuresByRegion.set(f.properties[regionCol], f)
    }
  }

  const areaLabel = store.dataTable.fields.find(
    (f: any) => f.name === 'Geographic Area' || f.label === 'Geographic Area'
  )?.label ?? 'Geographic Area'

  const candidates = items
    .filter((item: any) => {
      const val = parseFloat(item[label] as string)
      const area = parseFloat(item[areaLabel])
      return !isNaN(val) && val > 0 && !isNaN(area) && area > 0
        && item.Region && featuresByRegion.has(item.Region as string)
    })
    .map((item: any) => ({
      region: item.Region as string,
      value: parseFloat(item[label] as string),
      feature: featuresByRegion.get(item.Region as string)!,
      area: parseFloat(item[areaLabel])
    }))

  let bestPair: typeof candidates[0] extends infer T ? { a: T; b: T; score: number } | null : never = null

  for (let i = 0; i < candidates.length; i++) {
    for (let j = i + 1; j < candidates.length; j++) {
      const a = candidates[i], b = candidates[j]
      const relDiff = Math.abs(a.value - b.value) / Math.min(a.value, b.value)
      const sizeScore = Math.min(a.area, b.area)
      const score = sizeScore * relDiff
      if (!bestPair || score > bestPair.score) {
        bestPair = { a, b, score }
      }
    }
  }

  if (bestPair) {
    return {
      regionA: bestPair.a.region, regionB: bestPair.b.region,
      valueA: bestPair.a.value, valueB: bestPair.b.value,
      featureA: bestPair.a.feature, featureB: bestPair.b.feature
    }
  }
  return null
})

const sumValue = computed(() => {
  if (!regionPair.value) return 0
  return regionPair.value.valueA + regionPair.value.valueB
})

const avgValue = computed(() => {
  if (!regionPair.value) return 0
  return (regionPair.value.valueA + regionPair.value.valueB) / 2
})

const mapTotal = computed(() => {
  if (!currentCol.value) return { sum: 0, avg: 0, count: 0 }
  const label = currentCol.value.label
  let sum = 0
  let count = 0
  for (const item of store.dataTable.items) {
    const val = parseFloat(item[label] as string)
    if (!isNaN(val)) {
      sum += val
      count++
    }
  }
  return { sum, avg: count > 0 ? sum / count : 0, count }
})

const questionPhase = ref<'merge' | 'total' | 'result'>('merge')

function formatNum(n: number): string {
  const abs = Math.abs(n)
  const sign = n < 0 ? '-' : ''
  if (abs >= 1_000_000_000) return sign + (abs / 1_000_000_000).toFixed(1).replace(/\.0$/, '') + 'B'
  if (abs >= 1_000_000) return sign + (abs / 1_000_000).toFixed(1).replace(/\.0$/, '') + 'M'
  if (abs >= 10_000) return sign + (abs / 1_000).toFixed(1).replace(/\.0$/, '') + 'K'
  if (Number.isInteger(n)) return n.toLocaleString()
  return n.toLocaleString(undefined, { maximumFractionDigits: 2 })
}

const currentUnit = computed(() => {
  if (!currentCol.value) return ''
  const field = store.dataTable.fields[currentCol.value.index]
  return field?.unit ? ` ${field.unit}` : ''
})

function drawMiniMap() {
  if (!mapContainer.value || !store.geojsonData || !regionPair.value) return

  const container = mapContainer.value
  container.innerHTML = ''

  const width = container.clientWidth || 320
  const height = 180
  const pair = regionPair.value

  const svg = d3
    .select(container)
    .append('svg')
    .attr('width', width)
    .attr('height', height)
    .attr('viewBox', `0 0 ${width} ${height}`)

  const focusCollection: FeatureCollection = {
    type: 'FeatureCollection',
    features: [pair.featureA, pair.featureB]
  }

  const padding = 20
  const projection = d3.geoIdentity().reflectY(true).fitExtent(
    [[padding, padding], [width - padding, height - padding]],
    focusCollection
  )

  const path = d3.geoPath().projection(projection)

  svg
    .selectAll('path.bg')
    .data(store.geojsonData.features)
    .enter()
    .append('path')
    .attr('class', 'bg')
    .attr('d', path as any)
    .attr('fill', '#e9ecef')
    .attr('stroke', '#ccc')
    .attr('stroke-width', 0.5)

  svg.append('path').datum(pair.featureA).attr('d', path as any)
    .attr('fill', '#268bd2').attr('stroke', '#1a6aa5').attr('stroke-width', 1.5).attr('opacity', 0.85)

  svg.append('path').datum(pair.featureB).attr('d', path as any)
    .attr('fill', '#d76127').attr('stroke', '#a84b1e').attr('stroke-width', 1.5).attr('opacity', 0.85)

  function addLabel(cx: number, cy: number, text: string, bgColor: string) {
    if (!cx || !cy) return
    const g = svg.append('g').attr('transform', `translate(${cx},${cy})`)
    const textEl = g.append('text')
      .attr('text-anchor', 'middle').attr('dominant-baseline', 'central')
      .attr('font-size', '13px').attr('font-weight', 'bold')
      .attr('font-family', 'system-ui, sans-serif').attr('fill', '#fff')
      .text(text)
    const bbox = (textEl.node() as SVGTextElement).getBBox()
    g.insert('rect', 'text')
      .attr('x', bbox.x - 4).attr('y', bbox.y - 2)
      .attr('width', bbox.width + 8).attr('height', bbox.height + 4)
      .attr('rx', 3).attr('fill', bgColor).attr('opacity', 0.9)
  }

  const centroidA = path.centroid(pair.featureA as any)
  const centroidB = path.centroid(pair.featureB as any)
  addLabel(centroidA[0], centroidA[1], formatNum(pair.valueA), '#268bd2')
  addLabel(centroidB[0], centroidB[1], formatNum(pair.valueB), '#d76127')
}

function drawPieChart() {
  if (!mapContainer.value || !currentCol.value) return

  const container = mapContainer.value
  container.innerHTML = ''

  const label = currentCol.value.label

  // Collect region/value pairs
  const allData: Array<{ region: string; value: number; color: string }> = []
  for (const item of store.dataTable.items) {
    const val = parseFloat(item[label] as string)
    if (!isNaN(val) && val > 0 && item.Region) {
      allData.push({ region: item.Region as string, value: val, color: '' })
    }
  }
  allData.sort((a, b) => b.value - a.value)

  // Top 8 slices + Others
  const TOP_N = 8

  const colors = d3.schemeTableau10
  const main = allData.slice(0, TOP_N).map((d, i) => ({
    ...d,
    color: colors[i % colors.length]
  }))
  const rest = allData.slice(TOP_N)
  const othersValue = rest.reduce((s, d) => s + d.value, 0)
  const othersCount = rest.length

  // Smart color reordering: avoid adjacent slices with the same color
  for (let i = 0; i < main.length; i++) {
    if (main[i].color === main[(i + 1) % main.length]?.color) {
      for (let j = i + 2; j < main.length; j++) {
        if (main[j].color !== main[i].color &&
            main[(j + 1) % main.length]?.color !== main[(i + 1) % main.length]?.color) {
          const temp = main[j]
          main[j] = main[(i + 1) % main.length]
          main[(i + 1) % main.length] = temp
          break
        }
      }
    }
  }

  const pieData = [...main]
  if (othersValue > 0) {
    pieData.push({ region: `Others (${othersCount})`, value: othersValue, color: '#aaaaaa' })
  }

  const width = container.clientWidth || 320
  const height = 200
  const radius = Math.min(width / 2, height) / 2 - 10

  const svg = d3
    .select(container)
    .append('svg')
    .attr('width', width)
    .attr('height', height)
    .attr('viewBox', `0 0 ${width} ${height}`)

  const g = svg.append('g')
    .attr('transform', `translate(${width / 3},${height / 2})`)

  const pie = d3.pie<typeof pieData[0]>()
    .value(d => d.value)
    .sort(null)
  const arc = d3.arc<d3.PieArcDatum<typeof pieData[0]>>()
    .innerRadius(0)
    .outerRadius(radius)

  g.selectAll('path')
    .data(pie(pieData))
    .enter()
    .append('path')
    .attr('d', arc as any)
    .attr('fill', d => d.data.color)
    .attr('stroke', '#fff')
    .attr('stroke-width', 1.5)

  // Legend on the right side (scrollable via limiting entries)
  const legendX = width * 2 / 3 - 20
  const legendY = 6
  const lineHeight = 15
  const maxLegendItems = Math.floor((height - 12) / lineHeight)

  pieData.slice(0, maxLegendItems).forEach((d, i) => {
    const y = legendY + i * lineHeight

    svg.append('rect')
      .attr('x', legendX).attr('y', y)
      .attr('width', 10).attr('height', 10)
      .attr('rx', 2)
      .attr('fill', d.color)

    svg.append('text')
      .attr('x', legendX + 14).attr('y', y + 9)
      .attr('font-size', '10px')
      .attr('fill', '#333')
      .text(`${d.region}: ${formatNum(d.value)}`)
  })
}

function drawMiniMapAll() {
  if (!mapContainer.value || !store.geojsonData) return

  const container = mapContainer.value
  container.innerHTML = ''

  const width = container.clientWidth || 320
  const height = 180

  const svg = d3
    .select(container)
    .append('svg')
    .attr('width', width)
    .attr('height', height)
    .attr('viewBox', `0 0 ${width} ${height}`)

  const projection = d3.geoIdentity().reflectY(true).fitSize([width - 16, height - 16], store.geojsonData)
  const path = d3.geoPath().projection(projection)

  svg
    .selectAll('path')
    .data(store.geojsonData.features)
    .enter()
    .append('path')
    .attr('d', path as any)
    .attr('fill', '#268bd2')
    .attr('stroke', '#1a6aa5')
    .attr('stroke-width', 0.5)
    .attr('opacity', 0.7)
}

function record(kind: string, fields: Record<string, unknown> = {}) {
  if (currentCol.value) props.onStudyEvent?.({ kind, variable: currentCol.value.label, ...fields })
}

function showWarning() {
  questionPhase.value = 'merge'
  nextTick(() => {
    record('warning')
    const pair = regionPair.value
    if (!pair) {
      record('no_pair')
      return
    }
    if (props.onStudyEvent) record('merge', {
      pair: [pair.regionA, pair.regionB],
      a: formatNum(pair.valueA), b: formatNum(pair.valueB),
      sum: formatNum(sumValue.value), average: formatNum(avgValue.value)
    })
    drawMiniMap()
  })
}

function open() {
  currentStep.value = 0
  questionPhase.value = 'merge'
  columnsToSwitch.value = []
  if (modalEl.value) {
    modalInstance = new Modal(modalEl.value, { backdrop: 'static', keyboard: false })
    modalInstance.show()
    showWarning()
  }
}

function close() {
  modalInstance?.hide()
}

function finish() {
  close()
  emit('proceed', columnsToSwitch.value)
}

function backToData() {
  record('back')
  close()
  emit('backToData')
}

function advanceToNextColumn() {
  if (currentStep.value < props.columns.length - 1) {
    currentStep.value++
    showWarning()
  } else {
    finish()
  }
}

function answer(userAnswer: 'sum' | 'average') {
  if (!currentCol.value) return

  if (questionPhase.value === 'merge') {
    record('answer_merge', { choice: userAnswer })
    questionPhase.value = 'total'
    nextTick(() => {
      if (props.onStudyEvent) record('total', {
        count: mapTotal.value.count,
        sum: formatNum(mapTotal.value.sum), average: formatNum(mapTotal.value.avg)
      })
      drawMiniMapAll()
    })
    return
  }

  // Phase 'total' — the second answer is authoritative
  record('answer_total', { choice: userAnswer })
  if (userAnswer === 'average') {
    columnsToSwitch.value.push(currentCol.value.label)
    questionPhase.value = 'result'
    nextTick(() => {
      drawPieChart()
      record('recommendation', { pie: !!mapContainer.value?.querySelector('svg path') })
    })
  } else {
    advanceToNextColumn()
  }
}

function onResultChoropleth() {
  record('choose', { choice: 'choropleth' })
  advanceToNextColumn()
}

function onResultCartogram() {
  record('choose', { choice: 'cartogram' })
  if (currentCol.value) {
    const idx = columnsToSwitch.value.indexOf(currentCol.value.label)
    if (idx >= 0) columnsToSwitch.value.splice(idx, 1)
  }
  advanceToNextColumn()
}

function skipChoropleth() {
  record('skip', { choice: 'choropleth' })
  // Mark all columns for choropleth switch and finish
  for (const col of props.columns) {
    if (!columnsToSwitch.value.includes(col.label)) {
      columnsToSwitch.value.push(col.label)
    }
  }
  finish()
}

function skipCartogram() {
  record('skip', { choice: 'cartogram' })
  // Keep all as cartogram and finish
  columnsToSwitch.value = []
  finish()
}

defineExpose({ open })
</script>

<template>
  <div ref="modalEl" class="modal" tabindex="-1" aria-hidden="true">
    <div class="modal-dialog modal-lg modal-dialog-centered">
      <div class="modal-content" v-if="currentCol">
        <div class="modal-header bg-warning-subtle border-warning">
          <h5 class="modal-title">
            <i class="fa-solid fa-triangle-exclamation text-warning me-2"></i>
            <strong>{{ currentCol.label }}</strong> may not be suitable for a cartogram
          </h5>
        </div>
        <div class="modal-body">
          <!-- Phases 1 & 2: question flow with map -->
          <template v-if="questionPhase !== 'result'">
            <p class="mb-1">
              In a cartogram, each region's area represents its data value.
              When two regions are combined, their areas add up — so the data
              must also add up for the map to remain meaningful. This property
              is called <strong>extensivity</strong>.
            </p>
            <p class="mb-2">
              Our statistical model suggests <strong>{{ currentCol.label }}</strong>
              may violate extensivity. Please verify:
            </p>

            <div v-if="regionPair">
              <div
                ref="mapContainer"
                class="sense-check-map border rounded mb-3"
              ></div>

              <!-- PHASE 1: Merge question -->
              <template v-if="questionPhase === 'merge'">
                <div class="d-flex gap-3 mb-3">
                  <span>
                    <span class="sense-dot sense-dot-a"></span>
                    {{ regionPair.regionA }}:
                    <strong>{{ formatNum(regionPair.valueA) }}{{ currentUnit }}</strong>
                  </span>
                  <span>
                    <span class="sense-dot sense-dot-b"></span>
                    {{ regionPair.regionB }}:
                    <strong>{{ formatNum(regionPair.valueB) }}{{ currentUnit }}</strong>
                  </span>
                </div>

                <p class="mb-2">
                  <strong>If these two regions merged, would the combined
                  <em>{{ currentCol.label }}</em> be closer to…</strong>
                </p>

                <div class="d-flex flex-column gap-2">
                  <button class="btn btn-outline-primary text-start sense-btn" v-on:click="answer('sum')">
                    <span class="sense-btn-value">~{{ formatNum(sumValue) }}{{ currentUnit }}</span>
                    <span class="sense-btn-hint">
                      The sum — like total population, regionwide GDP, number of hospitals
                    </span>
                  </button>
                  <button class="btn btn-outline-primary text-start sense-btn" v-on:click="answer('average')">
                    <span class="sense-btn-value">~{{ formatNum(avgValue) }}{{ currentUnit }}</span>
                    <span class="sense-btn-hint">
                      Somewhere between the two — like temperature, population density (people per km²), average life expectancy
                    </span>
                  </button>
                </div>
              </template>

              <!-- PHASE 2: Total for the entire map -->
              <template v-else-if="questionPhase === 'total'">
                <p class="mb-2">
                  <strong>Now consider all {{ mapTotal.count }} regions together.
                  Is <em>{{ currentCol.label }}</em> for the whole map closer to…</strong>
                </p>

                <div class="d-flex flex-column gap-2">
                  <button class="btn btn-outline-primary text-start sense-btn" v-on:click="answer('sum')">
                    <span class="sense-btn-value">
                      ~{{ formatNum(mapTotal.sum) }}{{ currentUnit }} (the sum)
                    </span>
                    <span class="sense-btn-hint">
                      Adding up makes sense — e.g. total CO₂ emissions, total land area, number of schools
                    </span>
                  </button>
                  <button class="btn btn-outline-primary text-start sense-btn" v-on:click="answer('average')">
                    <span class="sense-btn-value">
                      ~{{ formatNum(mapTotal.avg) }}{{ currentUnit }} (the average)
                    </span>
                    <span class="sense-btn-hint">
                      Summing doesn't make sense — e.g. average rainfall, literacy rate, median income
                    </span>
                  </button>
                </div>
              </template>
            </div>

            <div v-else class="text-muted">
              Not enough data to generate a question for this column.
              <button class="btn btn-link" v-on:click="record('continue'); advanceToNextColumn()">Continue</button>
            </div>
          </template>

          <!-- PHASE 3: Result — own layout with pie chart -->
          <template v-else>
            <p class="mb-2">
              Based on your answers, <strong>{{ currentCol.label }}</strong>
              does not add up when regions are combined — it behaves more like
              an average. Both a cartogram and a pie chart represent values as
              proportional area. If the pie chart below is not meaningful for
              your data, then a cartogram will not be either.
            </p>

            <div
              ref="mapContainer"
              class="sense-check-map border rounded mb-3"
            ></div>

            <p class="mb-3 text-muted small">
              Total: <strong>{{ formatNum(mapTotal.sum) }}{{ currentUnit }}</strong>
            </p>

            <div class="d-flex flex-column gap-2">
              <button class="btn btn-primary" v-on:click="onResultChoropleth()">
                Try a choropleth instead
              </button>
              <button class="btn btn-outline-secondary" v-on:click="onResultCartogram()">
                Create cartogram anyway
              </button>
            </div>
          </template>
        </div>
        <div class="modal-footer justify-content-between">
          <button class="btn btn-outline-secondary btn-sm" v-on:click="backToData()">
            Back to data
          </button>
          <div class="d-flex gap-2" v-if="questionPhase !== 'result'">
            <button class="btn btn-outline-secondary btn-sm" v-on:click="skipChoropleth()">
              Skip — Try a Choropleth Instead
            </button>
            <button class="btn btn-outline-secondary btn-sm" v-on:click="skipCartogram()">
              Skip — Make Cartogram Anyway
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.sense-check-map {
  width: 100%;
  min-height: 180px;
  background: #f8f9fa;
  overflow: hidden;
}

.sense-dot {
  display: inline-block;
  width: 12px;
  height: 12px;
  border-radius: 2px;
  vertical-align: middle;
  margin-right: 4px;
}

.sense-dot-a {
  background: #268bd2;
}

.sense-dot-b {
  background: #d76127;
}

.sense-btn {
  padding: 0.6rem 1rem;
}

.sense-btn-value {
  display: block;
  font-size: 1.1em;
  font-weight: 600;
}

.sense-btn-hint {
  display: block;
  font-size: 0.85em;
  color: #6c757d;
  margin-top: 2px;
}
</style>
