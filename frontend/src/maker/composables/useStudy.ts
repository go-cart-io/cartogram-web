import { ref } from 'vue'
import { getVisTypes } from '../lib/datatable'
import type { useProjectStore } from '../stores/project'

export type StudyEvent = { kind: string; variable: string; [key: string]: unknown }

async function send(operation: string, body: object) {
  const response = await fetch('/study/' + operation, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    credentials: 'omit',
    referrerPolicy: 'no-referrer',
    signal: AbortSignal.timeout(5000)
  })
  if (!response.ok) throw Error()
  return response
}

// The launcher provides studyDays only in the isolated synthetic demo.
// No persistent browser identifier. A fresh maker page starts without a choice.
export function useStudy(store: ReturnType<typeof useProjectStore>) {
  const days = window.CARTOGRAM_CONFIG.studyDays
  const code = ref('')
  const busy = ref(false)
  const message = ref('')
  const source = new Set<string>()
  let custom = false
  let currentCase: string | undefined
  let queue = Promise.resolve()

  function reset(origin: 'sample' | 'project' | 'upload') {
    currentCase = undefined
    source.clear()
    source.add(origin)
  }

  function uploaded() {
    source.delete('sample')
    source.delete('edit')
    source.add('upload')
  }

  async function participate(accept: boolean) {
    if (!days || busy.value) return
    busy.value = true
    try {
      if (accept) {
        const response = await send('enrol', { participate: true })
        code.value = (await response.json()).code
        message.value = ''
      } else {
        if (code.value) await send('withdraw', { code: code.value })
        currentCase = undefined
        code.value = ''
        message.value = 'Recording is off.'
      }
    } catch {
      message.value = code.value
        ? 'Withdrawal failed. Keep your code and try again.'
        : 'Recording is unavailable. You can still make a map.'
    } finally {
      busy.value = false
    }
  }

  function geometry() {
    return store.geojsonData?.features.map((f) => ({
      region: String(f.properties?.[store.geojsonRegionCol]),
      type: f.geometry.type,
      coordinates: 'coordinates' in f.geometry ? f.geometry.coordinates : []
    }))
  }

  function enqueue(operation: string, body: object) {
    queue = queue
      .then(async () => {
        await send(operation, body)
      })
      .catch(() => {
        message.value = 'Some test actions could not be recorded.'
      })
  }

  function record(event: StudyEvent) {
    if (!code.value || !currentCase) return
    if (event.kind === 'merge' && custom) event.geometry = geometry()
    enqueue('event', { code: code.value, case: currentCase, event })
  }

  async function prepare(kind: 'screening' | 'generation', map: string) {
    if (!code.value) return
    try {
      await queue
      if (!code.value) return
      const id = crypto.randomUUID()
      const linked = kind === 'generation' ? currentCase : undefined
      if (kind === 'screening') currentCase = id
      custom = map === 'custom'
      const bytes = new TextEncoder().encode(JSON.stringify(geometry()))
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
      const choro = store.choroSettings
      return {
        code: code.value,
        id,
        case: linked,
        map,
        mapVersion: Array.from(hash, (n) => n.toString(16).padStart(2, '0')).join(''),
        vis: getVisTypes(store.dataTable),
        source: [...source],
        settings: {
          cartogram: store.cartoColorScheme,
          choropleth: choro.scheme,
          advanced: choro.isAdvanceMode,
          insets: store.useInset,
          steps: choro.step,
          scale: choro.type
        }
      }
    } catch {
      message.value = 'Some test actions could not be recorded.'
    }
  }

  function failed(
    kind: 'screening' | 'generation',
    study: object | undefined,
    csv: string | undefined,
    cause: string
  ) {
    if (study && ['network', 'timeout', 'rate_limit', 'request'].includes(cause)) {
      enqueue('failure', { kind, study, csv, cause })
    }
  }

  return {
    days,
    code,
    busy,
    message,
    participate,
    reset,
    uploaded,
    edited: () => source.add('edit'),
    prepare,
    record,
    failed
  }
}
