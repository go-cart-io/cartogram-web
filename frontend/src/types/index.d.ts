export {}

interface CartogramConfig {
  studyDays?: number
  mode?: string
  maps: CMapHandlers
  mapName?: string
  mapTitle?: string
  mapDBKey?: string
  cartoVersions: {
    [key: string]: {
      header: string
      key: string
      name: string
      unit: string
      type?: 'noncontiguous' | 'contiguous' | 'choropleth' // 'type' is optional as seen in key "0"
    }
  }
  cartoEqualAreaBg?: boolean
  cartoColorScheme?: string
  choroVersions?: Array<string>
  choroSpec?: any
  maxCartogram?: number
}

declare global {
  interface Window {
    Tracking?: {
      download: (extension: 'svg' | 'json' | 'csv') => void
      generation: (map: string, outcome: string) => void
      beforePreview: () => Promise<void> | void
    }
    CARTOGRAM_CONFIG: CartogramConfig
  }
}
