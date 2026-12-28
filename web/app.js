const $ = (id) => document.getElementById(id)

const TIER_MEANINGS = {
  A: 'Explicit country or GAZ evidence',
  B: 'Coordinates inside land, waters, or EEZ',
  C: 'Inferred from a national institution',
}
const VIEW_COPY = {
  discover: ['Discover genomic samples', 'Search accession, organism, institution, or study across the national catalogue.'],
  overview: ['National collection at a glance', 'Explore the evidence and content composition of the latest statistics snapshot.'],
  curation: ['Curation workbench', 'Inspect uncertain records, deterministic checks, and non-applied agent proposals.'],
}
const state = {
  limit: 20,
  offset: 0,
  total: 0,
  sort: 'accession',
  order: 'asc',
  sequence: 0,
  controller: null,
  config: null,
  stats: null,
  pendingContentBucket: null,
}

function node(tag, { className, text, attributes = {} } = {}) {
  const element = document.createElement(tag)
  if (className) element.className = className
  if (text !== undefined) element.textContent = text
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value)
  return element
}

async function getJson(url, options = {}) {
  const response = await fetch(url, options)
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`
    try {
      const body = await response.json()
      detail = body.detail || detail
    } catch {}
    throw new Error(detail)
  }
  return response.json()
}

function curationAuthHeaders() {
  const pw = sessionStorage.getItem('fhrs-curation-pw')
  return pw ? { Authorization: 'Basic ' + btoa('curator:' + pw) } : {}
}

async function curationGetJson(url) {
  let response = await fetch(url, { headers: curationAuthHeaders() })
  if (response.status === 401) {
    const pw = window.prompt('Curation password:')
    if (pw === null || pw === '') throw new Error('Curation password required')
    sessionStorage.setItem('fhrs-curation-pw', pw)
    response = await fetch(url, { headers: curationAuthHeaders() })
  }
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`
    try {
      const body = await response.json()
      detail = body.detail || detail
    } catch {}
    throw new Error(detail)
  }
  return response.json()
}

function number(value) {
  return Number(value || 0).toLocaleString()
}

function value(value) {
  return value === null || value === undefined || value === '' ? 'Not reported' : String(value)
}

function setView(view) {
  const selected = VIEW_COPY[view] ? view : 'discover'
  for (const name of Object.keys(VIEW_COPY)) {
    $(`view-${name}`).hidden = name !== selected
    const link = document.querySelector(`[data-view="${name}"]`)
    if (name === selected) link.setAttribute('aria-current', 'page')
    else link.removeAttribute('aria-current')
  }
  $('page-title').textContent = VIEW_COPY[selected][0]
  $('page-description').textContent = VIEW_COPY[selected][1]
  if (selected === 'curation') loadCuration()
}

function renderStats() {
  const stats = state.stats
  if (!stats) return
  $('n-total').textContent = number(stats.samples.public)
  $('n-studies').textContent = number(stats.studies)
  $('n-coords').textContent = number(stats.samples.with_coordinates)
  $('n-marine').textContent = number(stats.samples.marine_eez)
  $('n-curation').textContent = number(stats.samples.in_curation)
  $('snapshot-note').textContent = `Snapshot ${new Date(stats.built_at).toLocaleString()} · ${number(stats.source_events)} source events`

  const selected = state.pendingContentBucket || $('content-bucket').value
  const first = $('content-bucket').firstElementChild
  $('content-bucket').replaceChildren(first)
  for (const bucket of Object.keys(stats.samples.by_content_type).sort()) {
    const option = node('option', { text: bucket.replaceAll('_', ' ') })
    option.value = bucket
    $('content-bucket').append(option)
  }
  $('content-bucket').value = selected
  state.pendingContentBucket = null

  $('tiers-body').replaceChildren()
  for (const [tier, count] of Object.entries(stats.samples.by_tier)) {
    const row = node('tr')
    row.append(node('th', { text: tier, attributes: { scope: 'row' } }))
    row.append(node('td', { text: TIER_MEANINGS[tier] || 'Unknown tier' }))
    row.append(node('td', { text: number(count) }))
    $('tiers-body').append(row)
  }

  const buckets = Object.entries(stats.samples.by_content_type).sort((a, b) => b[1] - a[1])
  const maximum = Math.max(...buckets.map(([, count]) => count), 1)
  $('content-bars').replaceChildren()
  for (const [bucket, count] of buckets) {
    const row = node('div', { className: 'bar-row' })
    row.append(node('span', { text: bucket.replaceAll('_', ' ') }))
    const track = node('div', { className: 'bar-track', attributes: { 'aria-hidden': 'true' } })
    const fill = node('div', { className: 'bar-fill' })
    fill.style.inlineSize = `${Math.max(1, (count / maximum) * 100)}%`
    track.append(fill)
    row.append(track, node('span', { text: number(count) }))
    $('content-bars').append(row)
  }
}

function formParams({ paginate = true } = {}) {
  const params = new URLSearchParams()
  const data = new FormData($('discovery-form'))
  for (const [key, item] of data.entries()) {
    if (item) params.set(key, item)
  }
  if (!params.has('sort')) params.set('sort', state.sort)
  if (!params.has('order')) params.set('order', state.order)
  if (paginate) {
    params.set('limit', String(state.limit))
    params.set('offset', String(state.offset))
  }
  return params
}

function syncUrl() {
  const params = formParams({ paginate: false })
  const url = new URL(window.location.href)
  url.search = params.toString()
  if (state.offset) url.searchParams.set('offset', String(state.offset))
  window.history.replaceState({}, '', url)
  $('export-link').href = `/api/v1/samples.csv?${params.toString()}`
}

function readUrl() {
  const params = new URLSearchParams(window.location.search)
  state.pendingContentBucket = params.get('content_bucket')
  for (const [key, selector] of Object.entries({
    q: 'query', tier: 'tier', content_bucket: 'content-bucket', has_coords: 'has-coords',
    marine_eez: 'marine', study_linked: 'study-linked', sort: 'sort', order: 'order',
  })) {
    if (params.has(key)) $(selector).value = params.get(key)
  }
  state.sort = $('sort').value
  state.order = $('order').value
  state.offset = Math.max(0, Number.parseInt(params.get('offset') || '0', 10) || 0)
}

function addResultCell(row, label, content, className = '') {
  const cell = node('td', { className, attributes: { 'data-label': label } })
  if (content instanceof Node) cell.append(content)
  else cell.textContent = content
  row.append(cell)
}

function renderResults(data) {
  state.total = data.total
  $('results-body').replaceChildren()
  for (const sample of data.hits) {
    const row = node('tr')
    const header = node('th', { attributes: { scope: 'row' } })
    const button = node('button', { className: 'record-link', text: sample.accession, attributes: { type: 'button' } })
    button.addEventListener('click', () => openRecord(sample.accession, 'public'))
    header.append(button)
    row.append(header)
    addResultCell(row, 'Scientific name', value(sample.scientific_name))
    addResultCell(row, 'Tier', node('span', { className: 'badge', text: `Tier ${sample.tier}` }))
    addResultCell(row, 'Content type', value(sample.content_bucket).replaceAll('_', ' '))
    addResultCell(row, 'Institution', value(sample.center_name))
    addResultCell(row, 'Collected', value(sample.collection_date))
    const coordinates = sample.lat === null || sample.lon === null
      ? 'Not reported' : `${sample.lat.toFixed(4)}, ${sample.lon.toFixed(4)}`
    addResultCell(row, 'Coordinates', coordinates, 'coordinates')
    $('results-body').append(row)
  }
  const hasResults = data.hits.length > 0
  $('results-wrapper').hidden = !hasResults
  $('empty-results').hidden = hasResults
  const start = hasResults ? state.offset + 1 : 0
  const end = state.offset + data.hits.length
  $('results-summary').textContent = `${number(start)}–${number(end)} of ${number(data.total)} matching public samples`
  $('previous-page').disabled = state.offset === 0
  $('next-page').disabled = state.offset + state.limit >= data.total
  $('page-status').textContent = `Page ${Math.floor(state.offset / state.limit) + 1}`
  for (const header of document.querySelectorAll('th[data-field]')) {
    if (header.dataset.field === state.sort) {
      header.setAttribute('aria-sort', state.order === 'asc' ? 'ascending' : 'descending')
    } else header.removeAttribute('aria-sort')
  }
}

async function loadSamples() {
  state.sequence += 1
  const sequence = state.sequence
  if (state.controller) state.controller.abort()
  state.controller = new AbortController()
  state.sort = $('sort').value
  state.order = $('order').value
  syncUrl()
  $('results-loading').hidden = false
  $('results-wrapper').hidden = true
  $('empty-results').hidden = true
  $('search-error').hidden = true
  $('results-summary').textContent = 'Searching public samples…'
  try {
    const data = await getJson(`/api/v1/samples?${formParams().toString()}`, { signal: state.controller.signal })
    if (sequence !== state.sequence) return
    renderResults(data)
  } catch (error) {
    if (error.name === 'AbortError' || sequence !== state.sequence) return
    $('search-error').textContent = `Search could not complete: ${error.message}. Check your connection and try again.`
    $('search-error').hidden = false
    $('results-summary').textContent = 'Search unavailable'
  } finally {
    if (sequence === state.sequence) $('results-loading').hidden = true
  }
}

function appendDefinition(container, fields) {
  const list = node('dl', { className: 'detail-grid' })
  for (const [label, item] of fields) {
    const group = node('div')
    group.append(node('dt', { text: label }), node('dd', { text: value(item) }))
    list.append(group)
  }
  container.append(list)
}

function recordSection(title) {
  const section = node('section', { className: 'record-section' })
  section.append(node('h2', { text: title }))
  return section
}

function archiveUrl(alias) {
  if (!/^[A-Za-z0-9_.:-]+$/.test(alias.accession)) return null
  const accession = encodeURIComponent(alias.accession)
  if (alias.source === 'ncbi') return `https://www.ncbi.nlm.nih.gov/biosample/${accession}`
  if (alias.source === 'ddbj') return `https://ddbj.nig.ac.jp/resource/biosample/${accession}`
  return `https://www.ebi.ac.uk/ena/browser/view/${accession}`
}

function appendRecord(record, kind) {
  const content = $('record-content')
  content.replaceChildren()
  content.append(node('p', { text: value(record.scientific_name) }))
  appendDefinition(content, [
    ['Canonical accession', record.accession],
    ['Inclusion tier', `Tier ${record.tier}`],
    ['Content type', record.content_bucket],
    ['Institution', record.center_name],
    ['Country metadata', record.country_raw],
    ['Collection date', record.collection_date],
    ['Coordinates', record.lat === null || record.lon === null ? null : `${record.lat}, ${record.lon}`],
    ['Marine EEZ', record.marine_eez === null ? null : record.marine_eez ? 'Yes' : 'No'],
    ['Checklist', record.checklist_id],
    ['Library strategy', record.library_strategy],
    ['Study', record.study ? `${record.study.accession} — ${record.study.title || 'Untitled'}` : null],
  ])

  const archives = recordSection('Archive records')
  const links = node('div', { className: 'archive-links' })
  for (const alias of record.aliases || []) {
    const url = archiveUrl(alias)
    if (!url) continue
    const link = node('a', { text: `${alias.source.toUpperCase()} · ${alias.accession}` })
    link.href = url
    link.target = '_blank'
    link.rel = 'noopener noreferrer'
    links.append(link)
  }
  archives.append(links)
  content.append(archives)

  const evidence = recordSection('National inclusion evidence')
  const evidenceList = node('ul', { className: 'evidence-list' })
  for (const item of record.evidence || []) {
    evidenceList.append(node('li', { text: `${item.rule || 'evidence'} · ${item.field || 'record'} · ${value(item.matched || item.value)}` }))
  }
  if (!evidenceList.children.length) evidenceList.append(node('li', { text: 'No structured evidence recorded.' }))
  evidence.append(evidenceList)
  content.append(evidence)

  if (kind === 'curation') {
    const findings = recordSection('Deterministic sanity findings')
    const list = node('ul', { className: 'audit-list' })
    for (const finding of record.findings || []) {
      list.append(node('li', { text: `${finding.severity.toUpperCase()} · ${finding.field} · ${finding.message}` }))
    }
    if (!list.children.length) list.append(node('li', { text: 'No deterministic findings.' }))
    findings.append(list)
    content.append(findings)

    const reviews = recordSection('Curation events and agent proposals')
    for (const event of record.curation_events || []) {
      const proposal = node('article', { className: 'proposal' })
      proposal.append(node('h3', { text: `${event.action} · ${event.status}` }))
      proposal.append(node('p', { text: `${event.actor} · ${new Date(event.created_at).toLocaleString()}` }))
      const rationale = event.rationale
      if (rationale.proposal) {
        proposal.append(node('p', { text: rationale.proposal.rationale }))
        proposal.append(node('p', { text: `Model confidence: ${rationale.proposal.confidence}` }))
      } else {
        proposal.append(node('p', { text: rationale.legacy || JSON.stringify(rationale.value || rationale) }))
      }
      for (const violation of rationale.guard_violations || []) {
        proposal.append(node('p', { text: `Guard: ${violation}` }))
      }
      reviews.append(proposal)
    }
    content.append(reviews)
  }

  const provenance = recordSection('Attribute provenance')
  const attributes = node('ul', { className: 'audit-list' })
  for (const attribute of record.attributes || []) {
    attributes.append(node('li', { text: `${attribute.key}: ${attribute.value} · ${attribute.source}` }))
  }
  provenance.append(attributes)
  content.append(provenance)

  const events = recordSection('Source events')
  const sources = node('ul', { className: 'audit-list' })
  for (const event of record.source_events || []) {
    sources.append(node('li', { text: `${event.source} · ${event.accession} · ${new Date(event.fetched_at).toLocaleString()}` }))
  }
  events.append(sources)
  content.append(events)
}

async function openRecord(accession, kind) {
  const dialog = $('record-dialog')
  $('record-title').textContent = accession
  $('record-content').replaceChildren(node('p', { text: 'Loading record…', attributes: { role: 'status' } }))
  if (!dialog.open) dialog.showModal()
  try {
    const path = kind === 'curation' ? `/api/v1/curation/${accession}` : `/api/v1/samples/${accession}`
    const record = kind === 'curation' ? await curationGetJson(path) : await getJson(path)
    appendRecord(record, kind)
  } catch (error) {
    $('record-content').replaceChildren(node('p', { className: 'alert error', text: `Record could not load: ${error.message}` }))
  }
}

function renderAgentConfiguration() {
  const configured = state.config?.features?.agent_curation_configured
  $('agent-configuration').textContent = configured
    ? 'OpenAI review is configured. Run fhrs-curation review ACCESSION to create a non-applied proposal, then resolve it as a named human.'
    : 'Model review is not configured. Deterministic checks remain available. Set FHRS_OPENAI_API_KEY and FHRS_OPENAI_MODEL to enable live proposals.'
}

async function loadCuration() {
  renderAgentConfiguration()
  $('curation-summary').textContent = 'Loading curation queue…'
  $('curation-error').hidden = true
  try {
    const data = await curationGetJson('/api/v1/curation?limit=50')
    $('curation-summary').textContent = `${number(data.total)} samples in curation · showing ${data.hits.length}`
    $('curation-list').replaceChildren()
    for (const sample of data.hits) {
      const item = node('li', { className: 'curation-item' })
      const identity = node('div')
      identity.append(node('h3', { text: sample.accession }), node('p', { text: value(sample.center_name) }))
      const errors = sample.findings.filter((finding) => finding.severity === 'error').length
      const warnings = sample.findings.filter((finding) => finding.severity === 'warning').length
      const findings = node('div', { className: 'finding-summary' })
      findings.append(node('strong', { text: `${errors} errors · ${warnings} warnings` }))
      const event = sample.latest_event
      findings.append(node('p', { text: event ? `${event.action} · ${event.status} · ${event.actor}` : 'No curation events' }))
      const inspect = node('button', { className: 'button secondary', text: 'Inspect record', attributes: { type: 'button' } })
      inspect.addEventListener('click', () => openRecord(sample.accession, 'curation'))
      item.append(identity, findings, inspect)
      $('curation-list').append(item)
    }
    $('empty-curation').hidden = data.hits.length > 0
  } catch (error) {
    $('curation-summary').textContent = 'Curation queue unavailable'
    $('curation-error').textContent = `Curation could not load: ${error.message}`
    $('curation-error').hidden = false
  }
}

function bindSearch() {
  $('discovery-form').addEventListener('submit', (event) => {
    event.preventDefault()
    state.offset = 0
    loadSamples()
  })
  $('reset-search').addEventListener('click', () => {
    $('discovery-form').reset()
    state.offset = 0
    state.sort = 'accession'
    state.order = 'asc'
    loadSamples()
  })
  $('previous-page').addEventListener('click', () => {
    state.offset = Math.max(0, state.offset - state.limit)
    loadSamples()
  })
  $('next-page').addEventListener('click', () => {
    if (state.offset + state.limit < state.total) {
      state.offset += state.limit
      loadSamples()
    }
  })
  for (const button of document.querySelectorAll('[data-sort]')) {
    button.addEventListener('click', () => {
      const field = button.dataset.sort
      if (state.sort === field) state.order = state.order === 'asc' ? 'desc' : 'asc'
      else state.order = 'asc'
      state.sort = field
      $('sort').value = field
      $('order').value = state.order
      state.offset = 0
      loadSamples()
    })
  }

  let timer
  let composing = false
  $('query').addEventListener('compositionstart', () => { composing = true })
  $('query').addEventListener('compositionend', () => { composing = false })
  $('query').addEventListener('input', () => {
    if (composing) return
    window.clearTimeout(timer)
    timer = window.setTimeout(() => {
      state.offset = 0
      loadSamples()
    }, 400)
  })
}

async function main() {
  bindSearch()
  readUrl()
  for (const link of document.querySelectorAll('[data-view]')) {
    link.addEventListener('click', () => setView(link.dataset.view))
  }
  window.addEventListener('hashchange', () => setView(window.location.hash.slice(1)))
  setView(window.location.hash.slice(1))
  $('record-dialog').addEventListener('close', () => { $('record-dialog').returnValue = '' })

  try {
    ;[state.config, state.stats] = await Promise.all([getJson('/config'), getJson('/api/v1/stats')])
    document.title = state.config.branding.site_name
    $('site-name').textContent = state.config.branding.site_name
    $('local-name').textContent = state.config.name_local
    if (state.config.languages.includes('ar')) {
      $('local-name').lang = 'ar'
      $('local-name').dir = 'rtl'
    }
    $('mark').textContent = `FHRS · ${state.config.country_code}`
    renderStats()
    renderAgentConfiguration()
  } catch (error) {
    $('snapshot-note').textContent = `Snapshot unavailable: ${error.message}`
  }
  await loadSamples()
}

main()
