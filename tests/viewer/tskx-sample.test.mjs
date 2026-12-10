import { existsSync } from 'node:fs'

const sampleTestUrl = new URL('../../../samples/tskx/sample.test.mjs', import.meta.url)
if (existsSync(sampleTestUrl)) await import(sampleTestUrl.href)
