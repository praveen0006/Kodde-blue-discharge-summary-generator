import { useState, useEffect, useRef } from 'react'
import './App.css'
import { generateSummary, getHealth, getJobResult, getJobStatus } from './api'

/* ─────────────────────────────────────────────────────────────── */
/* Utility helpers                                                  */
/* ─────────────────────────────────────────────────────────────── */
const fmt = (v) => (!v || v === 'NOT_FOUND' ? null : v)
const fmtSize = (b) =>
  b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(1)} KB` : `${(b / 1048576).toFixed(2)} MB`
const getFileIcon = (name) => {
  const ext = name.split('.').pop().toLowerCase()
  if (ext === 'pdf') return '📄'
  if (['png','jpg','jpeg','tiff','bmp'].includes(ext)) return '🖼️'
  return '📎'
}
const scoreColor = (s) => {
  if (s >= 0.8) return 'var(--accent-green)'
  if (s >= 0.6) return 'var(--accent-amber)'
  return 'var(--accent-red)'
}

/* ─────────────────────────────────────────────────────────────── */
/* ScoreRing                                                        */
/* ─────────────────────────────────────────────────────────────── */
function ScoreRing({ score }) {
  const r = 28, circ = 2 * Math.PI * r
  const offset = circ * (1 - score)
  const color = scoreColor(score)
  const pct = Math.round(score * 100)

  return (
    <div className="score-ring-wrap">
      <div className="score-ring">
        <svg viewBox="0 0 64 64">
          <circle className="score-ring-bg" cx="32" cy="32" r={r} />
          <circle
            className="score-ring-fg"
            cx="32" cy="32" r={r}
            strokeDasharray={circ}
            strokeDashoffset={offset}
            stroke={color}
          />
        </svg>
        <div className="score-text" style={{ color }}>{pct}%</div>
      </div>
      <div className="score-info">
        <div className="score-label">Confidence Score</div>
        <div className="score-value" style={{ color }}>{score.toFixed(2)}</div>
      </div>
    </div>
  )
}

/* ─────────────────────────────────────────────────────────────── */
/* AlertCard                                                        */
/* ─────────────────────────────────────────────────────────────── */
function AlertCard({ item, type = 'conflict' }) {
  const sev = (item.severity || 'MEDIUM').toLowerCase()
  const icons = { high: '🚨', medium: '⚠️', low: 'ℹ️' }
  return (
    <div className={`alert-card ${sev}`}>
      <span className="alert-icon">{icons[sev] || '⚠️'}</span>
      <div className="alert-body">
        <div className="alert-rule">{item.rule}</div>
        <div className="alert-msg">{item.message}</div>
        {item.source_document && (
          <div className="alert-src">📎 {item.source_document}</div>
        )}
        {type === 'conflict' && item.confidence_impact != null && (
          <div className="alert-src" style={{ color: 'var(--accent-red)' }}>
            Score impact: {item.confidence_impact}
          </div>
        )}
      </div>
    </div>
  )
}

/* ─────────────────────────────────────────────────────────────── */
/* FieldBlock                                                       */
/* ─────────────────────────────────────────────────────────────── */
function FieldBlock({ label, value, icon }) {
  const display = fmt(value)
  return (
    <div className="field-block">
      <div className="field-label">{icon && `${icon} `}{label}</div>
      <div className={`field-value${!display ? ' not-found' : ''}`}>
        {display || 'Not found'}
      </div>
    </div>
  )
}

/* ─────────────────────────────────────────────────────────────── */
/* ProcessingCard                                                   */
/* ─────────────────────────────────────────────────────────────── */
const STEPS = [
  { id: 'ingest',   label: 'L1 — OCR & Ingestion' },
  { id: 'classify', label: 'L2 — Document Classification' },
  { id: 'ner',      label: 'L3 — Clinical NER' },
  { id: 'llm',      label: 'L4 — LLM Synthesis (Ollama)' },
  { id: 'validate', label: 'L5 — Deterministic Validation' },
]

function ProcessingCard({ elapsed }) {
  const activeIdx = Math.min(Math.floor(elapsed / 3), STEPS.length - 1)
  const prog = Math.min((elapsed / 25) * 100, 95)

  return (
    <div className="glass-card processing-card fade-in-up">
      <div className="spinner spinner-lg" />
      <div>
        <div className="processing-title">Processing Documents…</div>
        <div className="processing-sub">Running 5-layer clinical pipeline. Images: ~30s · Single-page PDFs: ~2min · Multi-page PDFs: ~4–8min on CPU.</div>
      </div>
      <div className="processing-progress">
        <div className="progress-bar-track">
          <div className="progress-bar-fill" style={{ width: `${prog}%` }} />
        </div>
      </div>
      <div className="processing-steps">
        {STEPS.map((s, i) => (
          <div
            key={s.id}
            className={`processing-step${i === activeIdx ? ' active' : i < activeIdx ? ' done' : ''}`}
          >
            <span className="step-icon">
              {i < activeIdx ? '✓' : i === activeIdx ? '›' : '·'}
            </span>
            {s.label}
          </div>
        ))}
      </div>
      <div className="mono" style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>
        {elapsed}s elapsed
      </div>
    </div>
  )
}

/* ─────────────────────────────────────────────────────────────── */
/* ResultView                                                       */
/* ─────────────────────────────────────────────────────────────── */
function ResultView({ result }) {
  const [tab, setTab] = useState('summary')
  const { structured_data: sd, validation: v, meta } = result
  const conflicts = v.conflicts || []
  const warnings  = v.warnings  || []
  const meds      = sd.medications || []
  const diags     = sd.diagnosis   || []
  const procs     = sd.procedures  || []

  return (
    <div className="result-panel fade-in-up">
      {/* Meta bar */}
      <div className="meta-bar">
        <div className="meta-item">⚡ <strong>{meta.processing_time_ms.toLocaleString()} ms</strong></div>
        <span className="meta-sep">·</span>
        <div className="meta-item">🤖 <strong className="mono" style={{fontSize:'0.72rem'}}>{meta.model_used}</strong></div>
        <span className="meta-sep">·</span>
        <div className="meta-item">📄 <strong>{meta.documents_processed} docs</strong></div>
        <span className="meta-sep">·</span>
        <div className="meta-item">
          {meta.scispacy_used
            ? <><span style={{color:'var(--accent-green)'}}>●</span> scispaCy NER</>
            : <><span style={{color:'var(--accent-amber)'}}>●</span> Keyword NER</>}
        </div>
        <div style={{marginLeft:'auto'}}>
          {v.requires_review
            ? <span className="badge badge-red">⚠ Review Required</span>
            : <span className="badge badge-green">✓ Verified</span>}
        </div>
      </div>

      {/* Score + validation summary */}
      <div className="glass-card" style={{ padding: '24px 28px' }}>
        <div style={{ display:'flex', alignItems:'center', justifyContent:'space-between', flexWrap:'wrap', gap:16, marginBottom: conflicts.length || warnings.length ? 24 : 0 }}>
          <ScoreRing score={v.confidence_score} />
          <div style={{ display:'flex', gap:10, flexWrap:'wrap' }}>
            {conflicts.length > 0 && <span className="badge badge-red">🚨 {conflicts.length} Conflict{conflicts.length>1?'s':''}</span>}
            {warnings.length  > 0 && <span className="badge badge-amber">⚠️ {warnings.length} Warning{warnings.length>1?'s':''}</span>}
            {conflicts.length === 0 && warnings.length === 0 && <span className="badge badge-green">✓ No Issues</span>}
          </div>
        </div>

        {(conflicts.length > 0 || warnings.length > 0) && (
          <div style={{ display:'flex', flexDirection:'column', gap:8 }}>
            {conflicts.map((c, i) => <AlertCard key={i} item={c} type="conflict" />)}
            {warnings.map((w, i)  => <AlertCard key={i} item={w} type="warning"  />)}
          </div>
        )}
      </div>

      {/* Tab navigation */}
      <div className="tab-nav">
        {['summary','medications','clinical','raw'].map(t => (
          <button key={t} className={`tab-btn${tab===t?' active':''}`} onClick={() => setTab(t)}>
            {t === 'summary'     && '📋 Summary'}
            {t === 'medications' && '💊 Medications'}
            {t === 'clinical'    && '🔬 Clinical'}
            {t === 'raw'         && '{ } JSON'}
          </button>
        ))}
      </div>

      {/* ── Tab: Summary ──────────────────────────────────────── */}
      {tab === 'summary' && (
        <div className="glass-card summary-card fade-in-up">
          <div className="summary-header">
            <div className="summary-header-left">
              <div className="patient-name">{fmt(sd.patient_name) || 'Unknown Patient'}</div>
              <div className="patient-meta">
                {fmt(sd.patient_id)     && <div className="patient-meta-item">🪪 ID: <strong>{sd.patient_id}</strong></div>}
                {fmt(sd.doctor_name)    && <div className="patient-meta-item">👨‍⚕️ <strong>{sd.doctor_name}</strong></div>}
                {fmt(sd.hospital_name)  && <div className="patient-meta-item">🏥 <strong>{sd.hospital_name}</strong></div>}
              </div>
            </div>
            <div style={{ display:'flex', flexDirection:'column', gap:6, alignItems:'flex-end' }}>
              {fmt(sd.admission_date)  && <span className="badge badge-blue">Admitted: {sd.admission_date}</span>}
              {fmt(sd.discharge_date)  && <span className="badge badge-purple">Discharged: {sd.discharge_date}</span>}
            </div>
          </div>

          <div className="summary-fields">
            <FieldBlock label="Discharge Condition" value={sd.discharge_condition} icon="🩺" />
            <FieldBlock label="Follow-Up"            value={sd.follow_up_instructions} icon="📅" />
            <FieldBlock label="Dietary"              value={sd.dietary_recommendations} icon="🥗" />
          </div>

          {diags.length > 0 && (
            <div style={{ marginBottom:20 }}>
              <div className="section-label">Diagnoses</div>
              <div className="tag-list">
                {diags.map((d,i) => <span key={i} className="tag">{d}</span>)}
              </div>
            </div>
          )}

          {fmt(sd.generated_discharge_summary) && (
            <>
              <div className="section-label">Discharge Narrative</div>
              <div className="narrative-box">{sd.generated_discharge_summary}</div>
            </>
          )}
        </div>
      )}

      {/* ── Tab: Medications ──────────────────────────────────── */}
      {tab === 'medications' && (
        <div className="glass-card fade-in-up" style={{ padding:28, overflowX:'auto' }}>
          <div className="section-label" style={{marginBottom:16}}>Active Medications ({meds.length})</div>
          {meds.length === 0
            ? (() => {
                // Detect if this is a lab/radiology report by checking lab_summary
                const isLabReport = fmt(sd.lab_summary) != null ||
                  (sd.discharge_condition === 'NOT_FOUND' && !fmt(sd.hospital_course))
                return (
                  <div style={{textAlign:'center', padding:'32px 0'}}>
                    <div style={{fontSize:'2rem', marginBottom:12}}>
                      {isLabReport ? '🧪' : '💊'}
                    </div>
                    <div style={{color:'var(--text-secondary)', fontWeight:600, marginBottom:6}}>
                      {isLabReport ? 'Lab Report — No Prescriptions' : 'No Medications Found'}
                    </div>
                    <div style={{color:'var(--text-muted)', fontSize:'0.82rem', maxWidth:340, margin:'0 auto'}}>
                      {isLabReport
                        ? 'This is a diagnostic lab report. Prescription medications are not recorded in lab results — check a discharge summary or prescription document for medication details.'
                        : 'No prescription medications were found in the uploaded documents.'}
                    </div>
                  </div>
                )
              })()
            : (
              <table className="med-table">
                <thead>
                  <tr>
                    <th>Medication</th>
                    <th>Dosage</th>
                    <th>Frequency</th>
                    <th>Duration</th>
                  </tr>
                </thead>
                <tbody>
                  {meds.map((m, i) => (
                    <tr key={i}>
                      <td><span className="med-name">{m.medicine_name}</span></td>
                      <td><span className="med-dosage-badge">{m.dosage}</span></td>
                      <td>{m.frequency}</td>
                      <td>{m.duration}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          }
        </div>
      )}


      {/* ── Tab: Clinical ─────────────────────────────────────── */}
      {tab === 'clinical' && (
        <div className="glass-card fade-in-up" style={{ padding:28 }}>
          <div style={{ display:'flex', flexDirection:'column', gap:24 }}>
            {fmt(sd.lab_summary) && (
              <div>
                <div className="section-label">🧪 Lab Summary</div>
                <div className="narrative-box">{sd.lab_summary}</div>
              </div>
            )}
            {fmt(sd.treatment_summary) && (
              <div>
                <div className="section-label">💉 Treatment Summary</div>
                <div className="narrative-box">{sd.treatment_summary}</div>
              </div>
            )}
            {fmt(sd.hospital_course) && (
              <div>
                <div className="section-label">🏥 Hospital Course</div>
                <div className="narrative-box">{sd.hospital_course}</div>
              </div>
            )}
            {procs.length > 0 && (
              <div>
                <div className="section-label">⚕️ Procedures</div>
                <div className="tag-list">
                  {procs.map((p,i) => <span key={i} className="tag">{p}</span>)}
                </div>
              </div>
            )}
            {!fmt(sd.lab_summary) && !fmt(sd.treatment_summary) && !fmt(sd.hospital_course) && procs.length === 0 && (
              <div style={{color:'var(--text-muted)',fontSize:'0.88rem',textAlign:'center',padding:'32px 0'}}>No clinical detail extracted</div>
            )}
          </div>
        </div>
      )}

      {/* ── Tab: Raw JSON ─────────────────────────────────────── */}
      {tab === 'raw' && (
        <div className="glass-card fade-in-up" style={{ padding:28 }}>
          <div style={{ display:'flex', justifyContent:'space-between', alignItems:'center', marginBottom:12 }}>
            <div className="section-label">Raw JSON Response</div>
            <button
              className="btn btn-ghost"
              style={{ padding:'6px 12px', fontSize:'0.75rem' }}
              onClick={() => {
                navigator.clipboard.writeText(JSON.stringify(result, null, 2))
              }}
            >
              📋 Copy
            </button>
          </div>
          <pre className="scroll-box mono" style={{
            background:'var(--bg-surface)',
            border:'1px solid var(--border-subtle)',
            borderRadius:'var(--radius-md)',
            padding:'16px',
            fontSize:'0.74rem',
            color:'var(--text-secondary)',
            overflowX:'auto',
            whiteSpace:'pre-wrap',
            wordBreak:'break-word',
          }}>
            {JSON.stringify(result, null, 2)}
          </pre>
        </div>
      )}
    </div>
  )
}

/* ─────────────────────────────────────────────────────────────── */
/* HealthWidget                                                     */
/* ─────────────────────────────────────────────────────────────── */
function HealthWidget({ health }) {
  if (!health) return null
  return (
    <div style={{ display:'flex', alignItems:'center', gap:10, flexWrap:'wrap' }}>
      <div className="header-pill">
        <div className={`pulse-dot ${health.ollama_available ? 'pulse-dot-green' : 'pulse-dot-red'}`} />
        Ollama {health.ollama_available ? 'online' : 'offline'}
      </div>
      <div className="header-pill">
        <div className="pulse-dot pulse-dot-amber" />
        RAM {health.ram_usage_gb.toFixed(2)} / {health.ram_ceiling_gb} GB
      </div>
      <div className="header-pill">
        ⚡ Queue {health.queue_depth}
      </div>
    </div>
  )
}

/* ─────────────────────────────────────────────────────────────── */
/* App                                                              */
/* ─────────────────────────────────────────────────────────────── */
export default function App() {
  const [files, setFiles]         = useState([])
  const [patientId, setPatientId] = useState('')
  const [dragOver, setDragOver]   = useState(false)
  const [state, setState]         = useState('idle') // idle | processing | done | error
  const [result, setResult]       = useState(null)
  const [error, setError]         = useState('')
  const [elapsed, setElapsed]     = useState(0)
  const [health, setHealth]       = useState(null)

  const timerRef = useRef(null)
  const fileInputRef = useRef(null)

  /* Fetch health on mount + every 10s */
  useEffect(() => {
    const poll = async () => {
      const h = await getHealth()
      setHealth(h)
    }
    poll()
    const id = setInterval(poll, 10000)
    return () => clearInterval(id)
  }, [])

  /* Elapsed timer during processing */
  useEffect(() => {
    if (state === 'processing') {
      setElapsed(0)
      timerRef.current = setInterval(() => setElapsed(e => e + 1), 1000)
    } else {
      clearInterval(timerRef.current)
    }
    return () => clearInterval(timerRef.current)
  }, [state])

  /* Drag & drop */
  const handleDrop = (e) => {
    e.preventDefault()
    setDragOver(false)
    const dropped = Array.from(e.dataTransfer.files).filter(
      f => /\.(pdf|png|jpg|jpeg|tiff|tif|bmp)$/i.test(f.name)
    )
    if (dropped.length) setFiles(prev => [...prev, ...dropped])
  }

  const handleFileInput = (e) => {
    const picked = Array.from(e.target.files)
    setFiles(prev => [...prev, ...picked])
    e.target.value = ''
  }

  const removeFile = (idx) => setFiles(prev => prev.filter((_, i) => i !== idx))

  /* Submit */
  const handleSubmit = async () => {
    if (!files.length) return
    setState('processing')
    setError('')
    setResult(null)

    try {
      // sync=true → blocks and returns full result inline
      const data = await generateSummary(files, patientId, true)
      setResult(data)
      setState('done')
    } catch (err) {
      setError(err.message || 'An unexpected error occurred.')
      setState('error')
    }
  }

  const handleReset = () => {
    setFiles([])
    setPatientId('')
    setState('idle')
    setResult(null)
    setError('')
    setElapsed(0)
  }

  return (
    <div className="app-wrapper">
      {/* ── Header ────────────────────────────────────────────── */}
      <header className="header">
        <div className="header-inner">
          <div className="header-brand">
            <div className="header-logo">BLU+</div>
            <div>
              <div className="header-title">Discharge Summary AI</div>
              <div className="header-subtitle">Local · Offline · CPU-Optimised</div>
            </div>
          </div>
          <HealthWidget health={health} />
        </div>
      </header>

      {/* ── Hero ──────────────────────────────────────────────── */}
      <section className="hero">
        <div className="hero-eyebrow fade-in-up">
          <span>🔒</span> Air-gapped · Zero Network Egress · HIPAA-Ready
        </div>
        <h1 className="hero-title fade-in-up fade-in-up-delay-1">
          Clinical Discharge Summary<br />Generated by Local AI
        </h1>
        <p className="hero-desc fade-in-up fade-in-up-delay-2">
          Upload hospital documents — admissions, nursing notes, labs, radiology — and receive a
          validated, structured discharge summary powered entirely by on-device models.
        </p>
        <div className="hero-stats fade-in-up fade-in-up-delay-3">
          {[
            ['≤ 4 GB', 'Peak RAM'],
            ['CPU Only', 'No GPU Required'],
            ['5 Layers', 'Clinical Pipeline'],
            ['100%', 'Offline'],
          ].map(([val, label]) => (
            <div key={label} className="hero-stat">
              <div className="hero-stat-val">{val}</div>
              <div className="hero-stat-label">{label}</div>
            </div>
          ))}
        </div>
      </section>

      {/* ── Main Grid ─────────────────────────────────────────── */}
      <main className="main-grid">
        {/* LEFT: Upload Panel */}
        <aside>
          <div className="glass-card upload-panel fade-in-up fade-in-up-delay-1">
            <div className="upload-panel-title">
              <div className="upload-panel-icon">📂</div>
              <div>
                <h3 style={{ margin: 0 }}>Document Upload</h3>
                <p style={{ fontSize: '0.75rem', margin: 0 }}>PDF, PNG, JPG, TIFF supported</p>
              </div>
            </div>

            {/* Drop zone */}
            <div
              id="drop-zone"
              className={`drop-zone${dragOver ? ' drag-over' : ''}`}
              onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
              onDragLeave={() => setDragOver(false)}
              onDrop={handleDrop}
            >
              <span className="drop-zone-icon">📋</span>
              <div className="drop-zone-text">Drag & drop files here</div>
              <div className="drop-zone-hint">or click to browse — PDF, PNG, JPG, TIFF</div>
              <input
                id="file-input"
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.png,.jpg,.jpeg,.tiff,.tif,.bmp"
                onChange={handleFileInput}
              />
            </div>

            {/* File list */}
            {files.length > 0 && (
              <div className="file-list">
                {files.map((f, i) => (
                  <div key={i} className="file-item">
                    <span className="file-icon">{getFileIcon(f.name)}</span>
                    <div className="file-info">
                      <div className="file-name" title={f.name}>{f.name}</div>
                      <div className="file-size">{fmtSize(f.size)}</div>
                    </div>
                    <button
                      id={`remove-file-${i}`}
                      className="file-remove"
                      onClick={() => removeFile(i)}
                      aria-label="Remove file"
                    >✕</button>
                  </div>
                ))}
              </div>
            )}

            {/* Patient ID */}
            <div className="form-group">
              <label className="form-label" htmlFor="patient-id-input">
                🪪 Patient ID <span style={{ color:'var(--text-muted)', fontWeight:400 }}>(optional)</span>
              </label>
              <input
                id="patient-id-input"
                className="input"
                type="text"
                placeholder="e.g. P99322"
                value={patientId}
                onChange={(e) => setPatientId(e.target.value)}
              />
            </div>

            {/* Submit / Reset */}
            <div className="submit-btn-wrap">
              {state === 'idle' || state === 'error' ? (
                <button
                  id="generate-btn"
                  className="btn btn-primary"
                  onClick={handleSubmit}
                  disabled={files.length === 0 || (health && !health.ollama_available)}
                >
                  {files.length === 0
                    ? '📋 Add documents to begin'
                    : health && !health.ollama_available
                      ? '⚠ Ollama Offline'
                      : `✨ Generate Summary (${files.length} file${files.length>1?'s':''})`}
                </button>
              ) : state === 'processing' ? (
                <button className="btn btn-ghost" disabled>
                  <div className="spinner" /> Processing…
                </button>
              ) : (
                <button id="reset-btn" className="btn btn-ghost" onClick={handleReset}>
                  ↺ New Analysis
                </button>
              )}
            </div>

            {/* Ollama warning */}
            {health && !health.ollama_available && (
              <div className="alert-card medium" style={{ marginTop:16 }}>
                <span className="alert-icon">⚠️</span>
                <div className="alert-body">
                  <div className="alert-rule">Ollama Offline</div>
                  <div className="alert-msg">
                    Run <code style={{fontFamily:'var(--font-mono)',fontSize:'0.78rem',background:'rgba(251,191,36,0.1)',padding:'1px 5px',borderRadius:4}}>ollama serve</code> and pull the required models.
                  </div>
                </div>
              </div>
            )}

            {/* Error display */}
            {state === 'error' && error && (
              <div className="alert-card high" style={{ marginTop:16 }}>
                <span className="alert-icon">🚨</span>
                <div className="alert-body">
                  <div className="alert-rule">Error</div>
                  <div className="alert-msg">{error}</div>
                </div>
              </div>
            )}
          </div>
        </aside>

        {/* RIGHT: Result Panel */}
        <section>
          {state === 'idle' && (
            <div className="glass-card empty-state fade-in-up">
              <div className="empty-icon">🏥</div>
              <div className="empty-title">Ready to Analyse</div>
              <div className="empty-desc">
                Upload one or more hospital documents on the left and click Generate Summary to begin.
              </div>
            </div>
          )}

          {state === 'processing' && <ProcessingCard elapsed={elapsed} />}

          {state === 'done' && result && <ResultView result={result} />}

          {state === 'error' && (
            <div className="glass-card empty-state fade-in-up">
              <div className="empty-icon">❌</div>
              <div className="empty-title">Processing Failed</div>
              <div className="empty-desc">{error}</div>
              <button className="btn btn-ghost" onClick={handleReset}>↺ Try Again</button>
            </div>
          )}
        </section>
      </main>
    </div>
  )
}
