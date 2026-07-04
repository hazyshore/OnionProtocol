'use strict'

function registerMguawuTables(ctx) {
  if (!ctx || !ctx.model || typeof ctx.model.extend !== 'function') return

  ctx.model.extend('onion_mguawu_binding', {
    uid: 'unsigned',
    platform: 'string',
    platformUserId: 'string',
    wpUserId: 'unsigned',
    displayName: 'string',
    boundAt: 'timestamp',
    lastSignAt: 'timestamp',
  }, {
    primary: 'uid',
  })
}

async function routeMguawuCommand(ctx, config, argv, name, input) {
  const normalizedName = normalize(name)
  if (!isMguawuCommand(normalizedName)) return null

  const session = argv && argv.session
  const text = normalize(input)
  const [actionRaw, ...rest] = text.split(/\s+/).filter(Boolean)
  let action = normalize(actionRaw)
  let arg = rest.join(' ').trim()

  if (normalizedName === '麻瓜屋绑定') {
    action = 'bind'
    arg = text
  } else if (normalizedName === '麻瓜屋签到') {
    action = 'sign'
  } else if (normalizedName === '麻瓜屋状态') {
    action = 'status'
  } else if (normalizedName === '麻瓜屋解绑') {
    action = 'unbind'
  }

  if (!action) return handleMguawuHelp(ctx, config, session)
  if (action === 'bind' || action === '绑定') return handleBind(ctx, config, session, arg)
  if (action === 'sign' || action === '签到') return handleSign(ctx, config, session)
  if (action === 'status' || action === '状态') return handleStatus(ctx, config, session)
  if (action === 'unbind' || action === '解绑') return handleUnbind(ctx, config, session)
  return '用法：op mguawu bind <绑定码> | op mguawu sign | op mguawu status | op mguawu unbind'
}

async function handleMguawuHelp(ctx, config, session) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ready

  const binding = await getBinding(ctx, getUid(session))
  if (!binding) {
    return [
      '麻瓜屋账号：未绑定',
      '请先登录麻瓜屋生成绑定码，然后发送：op mguawu bind <绑定码>',
      '可用指令：op mguawu sign | op mguawu status | op mguawu unbind',
    ].join('\n')
  }

  return [
    `麻瓜屋账号：${binding.displayName || `用户 ${binding.wpUserId}`}`,
    '可用指令：op mguawu sign | op mguawu status | op mguawu unbind',
  ].join('\n')
}

async function handleBind(ctx, config, session, code) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ready

  const normalizedCode = normalize(code)
  if (!normalizedCode) return '用法：op mguawu bind <绑定码>'

  const uid = getUid(session)
  const payload = {
    code: normalizedCode,
    koishi_uid: uid,
    platform: session.platform || '',
    platform_user_id: String(session.userId || ''),
  }
  const result = await callMguawuApi(ctx, config, 'bind', payload)
  if (!result.ok) return result.message

  const user = result.data.user || result.data
  const wpUserId = Number(user.id || user.wp_user_id || result.data.wp_user_id)
  if (!Number.isFinite(wpUserId) || wpUserId <= 0) return '麻瓜屋绑定失败：网站返回的用户信息无效。'

  const displayName = String(user.display_name || user.displayName || user.user_login || `用户 ${wpUserId}`)
  await upsertBinding(ctx, {
    uid,
    platform: String(session.platform || ''),
    platformUserId: String(session.userId || ''),
    wpUserId,
    displayName,
    boundAt: new Date(),
    lastSignAt: null,
  })
  return `麻瓜屋绑定成功：${displayName}`
}

async function handleSign(ctx, config, session) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ready

  const uid = getUid(session)
  const binding = await getBinding(ctx, uid)
  if (!binding) return '请先登录麻瓜屋生成绑定码，然后发送：op mguawu bind <绑定码>'
  if (isToday(binding.lastSignAt)) return '今日已在麻瓜屋签到。'

  const result = await callMguawuApi(ctx, config, 'sign', {
    wp_user_id: binding.wpUserId,
    koishi_uid: uid,
    platform: session.platform || '',
    platform_user_id: String(session.userId || ''),
  })
  if (!result.ok) return result.message

  if (result.data.already_signed || /已签到/.test(String(result.data.message || result.data.msg || ''))) {
    await ctx.database.set('onion_mguawu_binding', { uid }, { lastSignAt: new Date() })
    return '今日已在麻瓜屋签到。'
  }

  await ctx.database.set('onion_mguawu_binding', { uid }, { lastSignAt: new Date() })
  const points = Number(result.data.points || (result.data.data && result.data.data.points) || 0)
  const integral = Number(result.data.integral || (result.data.data && result.data.data.integral) || 0)
  const reward = []
  if (points) reward.push(`积分+${points}`)
  if (integral) reward.push(`经验值+${integral}`)
  return `麻瓜屋签到成功${reward.length ? `：${reward.join(' ')}` : '。'}`
}

async function handleStatus(ctx, config, session) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ready

  const binding = await getBinding(ctx, getUid(session))
  if (!binding) return '请先登录麻瓜屋生成绑定码，然后发送：op mguawu bind <绑定码>'

  const result = await callMguawuApi(ctx, config, 'status', {
    wp_user_id: binding.wpUserId,
  })
  if (!result.ok) return result.message

  const signed = result.data.signed_today || result.data.already_signed
  return [
    `麻瓜屋账号：${binding.displayName || `用户 ${binding.wpUserId}`}`,
    `今日签到：${signed ? '已签到' : '未签到'}`,
  ].join('\n')
}

async function handleUnbind(ctx, config, session) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ready

  const uid = getUid(session)
  const binding = await getBinding(ctx, uid)
  if (!binding) return '当前未绑定麻瓜屋账号。'

  const result = await callMguawuApi(ctx, config, 'unbind', {
    wp_user_id: binding.wpUserId,
    koishi_uid: uid,
  })
  if (!result.ok) return result.message

  if (ctx.database && typeof ctx.database.remove === 'function') {
    await ctx.database.remove('onion_mguawu_binding', { uid })
  } else {
    await ctx.database.set('onion_mguawu_binding', { uid }, {
      platform: '',
      platformUserId: '',
      wpUserId: 0,
      displayName: '',
      boundAt: null,
      lastSignAt: null,
    })
  }
  return '麻瓜屋解绑成功。'
}

function ensureReady(ctx, config, session) {
  if (!config.mguawuEnabled || !config.mguawuApiBaseUrl || !config.mguawuApiSecret) return '麻瓜屋签到未配置。'
  if (!ctx.database) return '麻瓜屋签到需要启用数据库。'
  if (!getUid(session)) return '无法识别当前用户。'
  return ''
}

async function getBinding(ctx, uid) {
  const [record] = await ctx.database.get('onion_mguawu_binding', { uid })
  if (!record || !Number(record.wpUserId || 0)) return null
  return record
}

async function upsertBinding(ctx, data) {
  const existing = await getBinding(ctx, data.uid)
  if (existing) {
    await ctx.database.set('onion_mguawu_binding', { uid: data.uid }, data)
    return
  }
  await ctx.database.create('onion_mguawu_binding', data)
}

async function callMguawuApi(ctx, config, action, payload) {
  const baseUrl = String(config.mguawuApiBaseUrl || '').replace(/\/+$/, '')
  const endpoint = `${baseUrl}/wp-json/mguawu-koishi/v1/${action}`
  const maxAttempts = 3
  let lastError = null

  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), Math.max(1000, Number(config.mguawuTimeoutMs || 20000)))
    try {
      const result = await postJson(ctx, endpoint, payload, getMguawuHeaders(config, baseUrl), {
        timeoutMs: Math.max(1000, Number(config.mguawuTimeoutMs || 20000)),
        signal: controller.signal,
        attempt,
      })
      if (!result.ok && result.retryable && attempt < maxAttempts) {
        await sleep(300 * attempt)
        continue
      }
      if (!result.ok) return result
      if (result.data.success === false || result.data.error) {
        return { ok: false, message: `麻瓜屋请求失败：${result.data.message || result.data.msg || '网站返回失败'}` }
      }
      return result
    } catch (error) {
      lastError = error
      if (attempt < maxAttempts) {
        await sleep(300 * attempt)
        continue
      }
  } finally {
    clearTimeout(timeout)
  }
  }

  return { ok: false, message: `麻瓜屋请求失败：${formatFetchError(lastError)}` }
}

async function postJson(ctx, url, payload, headers, options) {
  const requestUrl = appendCacheBust(url, options.attempt)
  if (ctx && ctx.http && typeof ctx.http.post === 'function') {
    try {
      const data = await ctx.http.post(requestUrl, payload || {}, {
        headers,
        timeout: options.timeoutMs,
      })
      return { ok: true, data: normalizeResponseData(data) }
    } catch (error) {
      const status = error && error.response && error.response.status
      const data = normalizeResponseData(error && error.response && error.response.data)
      if (status || data.message || data.msg) {
        return {
          ok: false,
          retryable: status >= 500,
          message: `麻瓜屋请求失败：${data.message || data.msg || `HTTP ${status}`}`,
        }
      }
      return {
        ok: false,
        retryable: true,
        message: `麻瓜屋请求失败：${formatFetchError(error)}`,
      }
    }
  }

  const response = await fetch(requestUrl, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload || {}),
    signal: options.signal,
  })
  const text = await response.text()
  let data = {}
  try {
    data = text ? JSON.parse(text) : {}
  } catch (error) {
    return { ok: false, message: '麻瓜屋请求失败：网站返回内容无法解析。' }
  }
  if (!response.ok) {
    return {
      ok: false,
      retryable: response.status >= 500,
      message: `麻瓜屋请求失败：${data.message || data.msg || `HTTP ${response.status}`}`,
    }
  }
  return { ok: true, data }
}

function getMguawuHeaders(config, baseUrl) {
  return {
    'content-type': 'application/json',
    accept: 'application/json, text/plain, */*',
    'accept-language': 'zh-CN,zh;q=0.9,en;q=0.8',
    'cache-control': 'no-cache',
    connection: 'close',
    pragma: 'no-cache',
    referer: `${baseUrl}/`,
    'user-agent': 'Mozilla/5.0',
    'x-mguawu-secret': config.mguawuApiSecret,
  }
}

function appendCacheBust(url, attempt) {
  const separator = url.includes('?') ? '&' : '?'
  return `${url}${separator}_op=${Date.now()}_${attempt || 1}_${Math.random().toString(16).slice(2)}`
}

function normalizeResponseData(value) {
  if (!value) return {}
  if (typeof value === 'string') {
    try {
      return JSON.parse(value)
    } catch (error) {
      return { message: value }
    }
  }
  return value
}

function getUid(session) {
  return Number(session && session.user && session.user.id || 0)
}

function isMguawuCommand(name) {
  return ['mguawu', '麻瓜屋', '麻瓜屋绑定', '麻瓜屋签到', '麻瓜屋状态', '麻瓜屋解绑'].includes(name)
}

function normalize(value) {
  return String(value || '').trim()
}

function isToday(value) {
  if (!value) return false
  const date = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(date.getTime())) return false
  const now = new Date()
  return date.getFullYear() === now.getFullYear()
    && date.getMonth() === now.getMonth()
    && date.getDate() === now.getDate()
}

function formatFetchError(error) {
  if (!error) return '未知网络错误'
  if (error.name === 'AbortError') return '请求超时'
  const cause = error.cause
  if (cause && cause.code) return `${error.message}（${cause.code}）`
  if (cause && Array.isArray(cause.errors) && cause.errors.length) {
    const codes = [...new Set(cause.errors.map((item) => item && item.code).filter(Boolean))]
    if (codes.length) return `${error.message}（${codes.join('/')}）`
  }
  return error.message || String(error)
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

module.exports = {
  registerMguawuTables,
  routeMguawuCommand,
}
