const errorDetail = (value: any): string => {
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.map(errorDetail).filter(Boolean).join('；')
  if (value && typeof value === 'object') {
    if (value.message) return errorDetail(value.message)
    if (value.detail) return errorDetail(value.detail)
    try { return JSON.stringify(value) } catch { return String(value) }
  }
  return value == null ? '' : String(value)
}

const J = async (r: Response) => {
  const raw = await r.text()
  let payload: any
  if (raw) {
    try { payload = JSON.parse(raw) } catch { payload = undefined }
  }
  if (!r.ok) {
    const detail = errorDetail(payload?.detail ?? payload?.message ?? payload ?? raw)
    const error: any = new Error(detail ? `HTTP ${r.status}：${detail}` : `HTTP ${r.status}`)
    error.status = r.status
    error.payload = payload
    throw error
  }
  if (!raw) return null
  if (payload !== undefined) return payload
  throw new Error(`HTTP ${r.status}：服务返回了无法解析的数据`)
}


export const api = {
  tgOfficialPickDirectory: () => fetch('/api/tg/official-exports/pick-directory', {method: 'POST'}).then(J),
  tgOfficialPreview: (payload: any) => fetch('/api/tg/official-exports/preview', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)}).then(J),
  tgOfficialImport: (payload: any) => fetch('/api/tg/official-exports/import', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)}).then(J),
  tgOfficialImportStatus: (id: string) => fetch(`/api/tg/official-exports/jobs/${encodeURIComponent(id)}`).then(J),
  tgOfficialImportCancel: (id: string) => fetch(`/api/tg/official-exports/jobs/${encodeURIComponent(id)}/cancel`, {method: 'POST'}).then(J),
  tgDelivery:(name:string)=>fetch(`/api/tg/delivery/${encodeURIComponent(name)}`).then(J),
  tgDeliveryPreview:(name:string,payload:any)=>fetch(`/api/tg/delivery/${encodeURIComponent(name)}/preview`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}).then(J),
  tgDeliveryStart:(name:string,token:string)=>fetch(`/api/tg/delivery/${encodeURIComponent(name)}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token})}).then(J),
  tgDeliveryAction:(name:string,action:string)=>fetch(`/api/tg/delivery/${encodeURIComponent(name)}/${action}`,{method:'POST'}).then(J),
  tgRetention:(name:string)=>fetch(`/api/tg/retention/${encodeURIComponent(name)}`).then(J),
  tgRetentionStart:(name:string,payload:any)=>fetch(`/api/tg/retention/${encodeURIComponent(name)}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}).then(J),
  tgRetentionStop:(name:string)=>fetch(`/api/tg/retention/${encodeURIComponent(name)}/stop`,{method:'POST'}).then(J),
  tgEvents:(name:string,before='')=>fetch(`/api/tg/events/${encodeURIComponent(name)}?before=${encodeURIComponent(before)}`).then(J),
  tgEventBatch:(name:string,id:string)=>fetch(`/api/tg/events/${encodeURIComponent(name)}/${encodeURIComponent(id)}`).then(J),
  tgIndex:(name:string)=>fetch(`/api/tg/index/${encodeURIComponent(name)}`).then(J),
  tgIndexBuild:(name:string,rebuild=false)=>fetch(`/api/tg/index/${encodeURIComponent(name)}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({rebuild})}).then(J),
  tgIndexDialogs:(name:string)=>fetch(`/api/tg/index/${encodeURIComponent(name)}/dialogs`).then(J),
  tgIndexSearch:(name:string,params:Record<string,string>)=>fetch(`/api/tg/index/${encodeURIComponent(name)}/messages?${new URLSearchParams(params)}`).then(J),
  tgIndexDetail:(name:string,did:number,mid:number)=>fetch(`/api/tg/index/${encodeURIComponent(name)}/messages/${did}/${mid}`).then(J),
  tgSelectionPreview: (name:string,payload:any) => fetch(`/api/tg/live/${encodeURIComponent(name)}/selection-preview`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}).then(J),
  tgSaveSelection: (name:string,token:string) => fetch(`/api/tg/live/${encodeURIComponent(name)}/save-selection`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token})}).then(J),
  tgTaskCenter: () => fetch('/api/tg/task-center').then(J),
  tgTaskParallel: (parallel:number) => fetch('/api/tg/task-center/config',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({parallel})}).then(J),
  tgTaskAction: (name:string,id:string,action:'pause'|'retry') => fetch(`/api/tg/tasks/${encodeURIComponent(name)}/${encodeURIComponent(id)}/${action}`,{method:'POST'}).then(J),
  tgSyncResume: (name:string) => fetch(`/api/tg/sync/${encodeURIComponent(name)}/resume`,{method:'POST'}).then(J),
  tgAssociate:(name:string,case_id:string)=>fetch(`/api/tg/accounts/${encodeURIComponent(name)}/associate`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({case_id})}).then(J),
  tgSetAssociation:(name:string,linked:boolean)=>fetch(`/api/tg/accounts/${encodeURIComponent(name)}/association`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({linked})}).then(J),
  tgStorage:()=>fetch('/api/local/storage').then(J),
  tgStorageOperation:()=>fetch('/api/local/storage/operation').then(J),
  tgStorageAction:(action:string,payload:any,method='POST')=>fetch(`/api/local/storage/${action}`,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}).then(J),
  tgIncompleteBatches:(name:string)=>fetch(`/api/tg/accounts/${encodeURIComponent(name)}/incomplete-batches`).then(J),
  tgQuality:(name:string,id:string)=>fetch(`/api/tg/accounts/${encodeURIComponent(name)}/quality/${encodeURIComponent(id)}`).then(J),
  tgVerifyBatch:(name:string,id:string)=>fetch(`/api/tg/accounts/${encodeURIComponent(name)}/quality/${encodeURIComponent(id)}/verify`,{method:'POST'}).then(J),
  tgRestartProcess:(name:string)=>fetch(`/api/tg/accounts/${encodeURIComponent(name)}/restart-process`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirm:true})}).then(J),
  tgAccountCenter: () => fetch('/api/tg/account-center').then(J),
  tgCreateAccount: (case_id:string,display_name:string) => fetch('/api/tg/accounts',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({case_id,display_name})}).then(J),
  tgRenameAccount: (name:string,display_name:string) => fetch(`/api/tg/accounts/${encodeURIComponent(name)}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({display_name})}).then(J),
  tgVerifyAccount: (name:string) => fetch(`/api/tg/accounts/${encodeURIComponent(name)}/verify`,{method:'POST'}).then(J),
  tgAccountConnection: (name:string) => fetch(`/api/tg/accounts/${encodeURIComponent(name)}/connection`).then(J),
  tgSaveAccountConnection: (name:string,proxy_url:string) => fetch(`/api/tg/accounts/${encodeURIComponent(name)}/connection`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({proxy_url})}).then(J),
  tgLiveDialogs: (name:string,limit=500) => fetch(`/api/tg/live/${encodeURIComponent(name)}/dialogs?limit=${limit}`).then(J),
  tgLiveMessages: (name:string,dialogId:number,before=0) => fetch(`/api/tg/live/${encodeURIComponent(name)}/messages/${dialogId}?before=${before}`).then(J),
  tgSyncStatus: (name:string) => fetch(`/api/tg/sync/${encodeURIComponent(name)}`).then(J),
  tgSyncStart: (name:string,payload:any) => fetch(`/api/tg/sync/${encodeURIComponent(name)}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}).then(J),
  tgSyncStop: (name:string) => fetch(`/api/tg/sync/${encodeURIComponent(name)}/stop`,{method:'POST'}).then(J),
  tgAccounts: () => fetch('/api/tg/accounts').then(J),
  tgCases: () => fetch('/api/tg/cases').then(J),
  tgCreateCase: (case_id: string, title = '', save_path = '') => {
    const f = new FormData(); f.append('case_id', case_id); f.append('title', title); f.append('save_path', save_path)
    return fetch('/api/tg/cases', { method: 'POST', body: f }).then(J)
  },
  tgVictimAnchors: (caseId: string) => fetch(`/api/tg/cases/${encodeURIComponent(caseId)}/victim-anchors`).then(J),
  tgSaveVictimAnchors: (caseId: string, payload: any) => fetch(`/api/tg/cases/${encodeURIComponent(caseId)}/victim-anchors`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }).then(J),
  tgAccountVictimMatches: (name: string, payload: any = {}) => fetch(`/api/tg/accounts/${encodeURIComponent(name)}/victim-matches`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }).then(J),
  tgSensitiveFindings: (name: string, opts: Record<string, string | number> = {}) => {
    const qs = new URLSearchParams()
    Object.entries(opts).forEach(([key, value]) => {
      if (value !== '' && value !== undefined && value !== null) qs.set(key, String(value))
    })
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return fetch(`/api/tg/accounts/${encodeURIComponent(name)}/sensitive-findings${suffix}`).then(J)
  },
  tgSensitiveFindingsExportUrl: (name: string, opts: Record<string, string | number> = {}) => {
    const qs = new URLSearchParams()
    Object.entries(opts).forEach(([key, value]) => {
      if (value !== '' && value !== undefined && value !== null) qs.set(key, String(value))
    })
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return `/api/tg/accounts/${encodeURIComponent(name)}/sensitive-findings/export${suffix}`
  },
  tgCaseVictimMatches: (caseId: string, payload: any = {}) => fetch(`/api/tg/cases/${encodeURIComponent(caseId)}/victim-matches`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }).then(J),
  tgRequirements: () => fetch('/api/tg/requirements').then(J),
  tgAccountAcquisitions: (name: string) => fetch(`/api/tg/accounts/${encodeURIComponent(name)}/acquisitions`).then(J),
  tgJobs: (name = '') => fetch(`/api/tg/jobs${name ? `?name=${encodeURIComponent(name)}` : ''}`).then(J),
  tgJobStatus: (jobId: string,name:string) => fetch(`/api/tg/jobs/${encodeURIComponent(jobId)}?name=${encodeURIComponent(name)}`).then(J),
  tgJobCancel: (jobId: string,name:string) => fetch(`/api/tg/jobs/${encodeURIComponent(jobId)}/cancel?name=${encodeURIComponent(name)}`, { method: 'POST' }).then(J),
  tgDialogPreview: (name: string, selection: {
    include_profile?: boolean
    include_entity_details?: boolean
    include_profile_photos?: boolean
    include_contacts?: boolean
    include_dialogs?: boolean
    include_messages?: boolean
    include_group_members?: boolean
    include_forum_topics?: boolean
    include_referenced_messages?: boolean
    include_album_groups?: boolean
    include_media_details?: boolean
    include_admin_log?: boolean
    include_join_requests?: boolean
    include_invite_history?: boolean
    include_group_member_management?: boolean
    include_group_calls?: boolean
    include_scheduled_messages?: boolean
    include_drafts?: boolean
    include_dialog_folders?: boolean
    dialog_types?: string[]
    media_types?: string[]
    dialog_limit?: number
    msg_limit?: number
    media_cap?: number
    profile_photo_limit?: number
    forum_topic_limit?: number
    forum_reply_limit?: number
    reference_limit?: number
    admin_log_limit?: number
    join_request_limit?: number
    invite_limit?: number
    invite_importer_limit?: number
    group_call_participant_limit?: number
    dialog_ids?: number[]
    date_from?: string
    date_to?: string
    dialog_workers?: number
    media_workers?: number
    resume_from_cursor?: boolean
    update_cursors?: boolean
    max_flood_wait_seconds?: number
    preview_msg_limit?: number
  }) => fetch(`/api/tg/accounts/${encodeURIComponent(name)}/dialogs/preview`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(selection),
  }).then(J),
  tgStartAcquisition: (name: string, selection: {
    include_profile?: boolean
    include_entity_details?: boolean
    include_profile_photos?: boolean
    include_contacts?: boolean
    include_dialogs?: boolean
    include_messages?: boolean
    include_group_members?: boolean
    include_forum_topics?: boolean
    include_referenced_messages?: boolean
    include_album_groups?: boolean
    include_media_details?: boolean
    include_admin_log?: boolean
    include_join_requests?: boolean
    include_invite_history?: boolean
    include_group_member_management?: boolean
    include_group_calls?: boolean
    include_scheduled_messages?: boolean
    include_drafts?: boolean
    include_dialog_folders?: boolean
    dialog_types?: string[]
    media_types?: string[]
    dialog_limit?: number
    msg_limit?: number
    media_cap?: number
    profile_photo_limit?: number
    forum_topic_limit?: number
    forum_reply_limit?: number
    reference_limit?: number
    admin_log_limit?: number
    join_request_limit?: number
    invite_limit?: number
    invite_importer_limit?: number
    group_call_participant_limit?: number
    dialog_ids?: number[]
    date_from?: string
    date_to?: string
    dialog_workers?: number
    media_workers?: number
    resume_from_cursor?: boolean
    update_cursors?: boolean
    max_flood_wait_seconds?: number
  }) => fetch(`/api/tg/accounts/${encodeURIComponent(name)}/acquisitions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(selection),
  }).then(J),
  tgImportTgnet: (name: string, dc_id: number, imcase: string, case_id = '', save_path = '') => {
    const f = new FormData(); f.append('name', name); f.append('dc_id', String(dc_id)); f.append('imcase', imcase); f.append('case_id', case_id); f.append('save_path', save_path)
    return fetch(`/api/tg/import-tgnet?name=${encodeURIComponent(name)}`, { method: 'POST', body: f }).then(J)
  },
  tgImportBackup: (name: string, dc_id: number, file: File, case_id = '', save_path = '') => {
    const f = new FormData(); f.append('name', name); f.append('dc_id', String(dc_id)); f.append('file', file); f.append('case_id', case_id); f.append('save_path', save_path)
    return fetch(`/api/tg/import-backup?name=${encodeURIComponent(name)}`, { method: 'POST', body: f }).then(J)
  },
  tgImportKey: (name: string, dc_id: number, auth_key: string, case_id = '', save_path = '') => {
    const f = new FormData(); f.append('name', name); f.append('dc_id', String(dc_id)); f.append('auth_key', auth_key); f.append('case_id', case_id); f.append('save_path', save_path)
    return fetch(`/api/tg/import-key?name=${encodeURIComponent(name)}`, { method: 'POST', body: f }).then(J)
  },
  tgDumpAuthkey: (pkg: string, serial: string) => {
    const f = new FormData(); f.append('pkg', pkg); f.append('serial', serial)
    return fetch('/api/tg/dump-authkey', { method: 'POST', body: f }).then(J)
  },
  tgQrStart: (name: string, case_id = '', save_path = '') => { const f = new FormData(); f.append('name', name); f.append('case_id', case_id); f.append('save_path', save_path); return fetch(`/api/tg/qr/start?name=${encodeURIComponent(name)}`, { method: 'POST', body: f }).then(J) },
  tgQrStatus: (name: string) => fetch(`/api/tg/qr/status?name=${encodeURIComponent(name)}`).then(J),
  tgQrPassword: (name: string, password: string) => { const f = new FormData(); f.append('name', name); f.append('password', password); return fetch(`/api/tg/qr/password?name=${encodeURIComponent(name)}`, { method: 'POST', body: f }).then(J) },
  tgQrImageUrl: (name: string) => `/api/tg/qr/image?name=${encodeURIComponent(name)}`,
  tgQrDevice: (serial: string, name: string, pkg: string, case_id = '', save_path = '') => { const f = new FormData(); f.append('serial', serial); f.append('name', name); f.append('pkg', pkg); f.append('case_id', case_id); f.append('save_path', save_path); return fetch('/api/tg/qr/device', { method: 'POST', body: f }).then(J) },
  tgPhoneSend: (name: string, phone: string, case_id = '', save_path = '') => {
    const f = new FormData(); f.append('name', name); f.append('phone', phone); f.append('case_id', case_id); f.append('save_path', save_path)
    return fetch(`/api/tg/phone/send?name=${encodeURIComponent(name)}`, { method: 'POST', body: f }).then(J)
  },
  tgPhoneVerify: (name: string, code: string, password = '') => {
    const f = new FormData(); f.append('name', name); f.append('code', code); if (password) f.append('password', password)
    return fetch(`/api/tg/phone/verify?name=${encodeURIComponent(name)}`, { method: 'POST', body: f }).then(J)
  },
  tgDump: (name: string, media = false) => {
    const f = new FormData(); f.append('name', name); if (media) f.append('media', 'true')
    return fetch(`/api/tg/dump?name=${encodeURIComponent(name)}`, { method: 'POST', body: f }).then(J)
  },
  tgMediaUrl: (p: string) => `/api/tg/media?p=${encodeURIComponent(p)}&name=${encodeURIComponent(new URLSearchParams(location.hash.split('?')[1]||'').get('name')||'')}`,
  tgData: (name: string, opts: { messages?: boolean; groupMembers?: boolean } = {}) => {
    const qs = new URLSearchParams()
    if (opts.messages === false) qs.set('messages', 'false')
    if (opts.groupMembers === false) qs.set('group_members', 'false')
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return fetch(`/api/tg/data/${encodeURIComponent(name)}${suffix}`).then(J)
  },
  tgDialogData: (name: string, dialogId: number | string) => fetch(`/api/tg/data/${encodeURIComponent(name)}/dialogs/${encodeURIComponent(String(dialogId))}`).then(J),
  tgMessageContext: (name: string, dialogId: number | string, messageId: number | string, opts: { before?: number; after?: number; acquisitionId?: string } = {}) => {
    const qs = new URLSearchParams()
    if (opts.before !== undefined) qs.set('before', String(opts.before))
    if (opts.after !== undefined) qs.set('after', String(opts.after))
    if (opts.acquisitionId) qs.set('acquisition_id', opts.acquisitionId)
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return fetch(`/api/tg/data/${encodeURIComponent(name)}/dialogs/${encodeURIComponent(String(dialogId))}/messages/${encodeURIComponent(String(messageId))}/context${suffix}`).then(J)
  },
  tgGroupMembers: (name: string, dialogId: number | string, opts: Record<string, string | number> = {}) => {
    const qs = new URLSearchParams()
    Object.entries(opts).forEach(([key, value]) => {
      if (value !== '' && value !== undefined && value !== null) qs.set(key, String(value))
    })
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return fetch(`/api/tg/data/${encodeURIComponent(name)}/group-members/${encodeURIComponent(String(dialogId))}${suffix}`).then(J)
  },
  tgSearch: (name: string, q: string, acquisitionId = '') => {
    const extra = acquisitionId ? `&acquisition_id=${encodeURIComponent(acquisitionId)}` : ''
    return fetch(`/api/tg/search/${encodeURIComponent(name)}?q=${encodeURIComponent(q)}${extra}`).then(J)
  },
  tgBuildOcr: (name: string, opts: { acquisitionId?: string; lang?: string; force?: boolean; limit?: number; timeout?: number } = {}) => {
    const qs = new URLSearchParams()
    if (opts.acquisitionId) qs.set('acquisition_id', opts.acquisitionId)
    if (opts.lang) qs.set('lang', opts.lang)
    if (opts.force) qs.set('force', 'true')
    if (opts.limit) qs.set('limit', String(opts.limit))
    if (opts.timeout) qs.set('timeout', String(opts.timeout))
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return fetch(`/api/tg/ocr/${encodeURIComponent(name)}${suffix}`, { method: 'POST' }).then(J)
  },
  tgExportUrl: (name: string) => `/api/tg/export/${encodeURIComponent(name)}`,
  tgAcquisitionExportUrl: (name: string, acquisitionId: string) => `/api/tg/export/${encodeURIComponent(name)}/${encodeURIComponent(acquisitionId)}`,
  tgDeleteAccount: (name: string) => fetch(`/api/tg/accounts/${encodeURIComponent(name)}`, { method: 'DELETE' }).then(J),
  tgDumpFileUrl: (name: string, ts: string, fmt: 'md' | 'json' | 'html') => `/api/tg/dump-file?name=${encodeURIComponent(name)}&ts=${encodeURIComponent(ts)}&fmt=${encodeURIComponent(fmt)}`,

  pathPicker: (path = '') => fetch(`/api/path-picker?path=${encodeURIComponent(path)}`).then(J),
  pathPickerMkdir: (path: string, name: string) => {
    const f = new FormData(); f.append('path', path); f.append('name', name)
    return fetch('/api/path-picker/mkdir', { method: 'POST', body: f }).then(J)
  },
}
