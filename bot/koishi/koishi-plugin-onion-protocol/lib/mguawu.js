'use strict'

const { randomUUID } = require('node:crypto')
const http = require('node:http')
const https = require('node:https')

const EXCHANGE_RATE = 1000
const MAX_EXCHANGE_COINS = 100000000
const exchangeLocks = new Map()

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

  ctx.model.extend('onion_mguawu_exchange', {
    requestId: 'string',
    uid: 'unsigned',
    wpUserId: 'unsigned',
    currency: 'string',
    onionCoins: 'unsigned',
    websitePoints: 'unsigned',
    status: 'string',
    lastError: 'string',
    createdAt: 'timestamp',
    updatedAt: 'timestamp',
    completedAt: 'timestamp',
  }, {
    primary: 'requestId',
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
  } else if (normalizedName === '麻瓜屋兑换') {
    action = 'exchange'
    arg = text
  }

  if (!action) return handleMguawuHelp(ctx, config, session)
  if (action === 'bind' || action === '绑定') return handleBind(ctx, config, session, arg)
  if (action === 'sign' || action === '签到') return handleSign(ctx, config, session)
  if (action === 'status' || action === '状态') return handleStatus(ctx, config, session)
  if (action === 'exchange' || action === '兑换') return handleExchange(ctx, config, session, arg)
  if (action === 'unbind' || action === '解绑') return handleUnbind(ctx, config, session)
  return '用法：op mguawu bind <绑定码> | op mguawu sign | op mguawu exchange <洋葱币> | op mguawu status | op mguawu unbind'
}

async function handleMguawuHelp(ctx, config, session) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ready

  const binding = await getBinding(ctx, getUid(session))
  if (!binding) {
    return [
      '麻瓜屋账号：未绑定',
      '请先登录麻瓜屋生成绑定码，然后发送：op mguawu bind <绑定码>',
      '可用指令：op mguawu sign | op mguawu exchange <洋葱币> | op mguawu status | op mguawu unbind',
    ].join('\n')
  }

  return [
    `麻瓜屋账号：${binding.displayName || `用户 ${binding.wpUserId}`}`,
    `兑换比例：${EXCHANGE_RATE} 洋葱币 = 1 网站积分`,
    '可用指令：op mguawu sign | op mguawu exchange <洋葱币> | op mguawu status | op mguawu unbind',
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

async function signBoundAccountIfAvailable(ctx, config, session) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ''

  const uid = getUid(session)
  const binding = await getBinding(ctx, uid)
  if (!binding) return ''

  try {
    const reply = await handleSign(ctx, config, session)
    if (!reply) return ''
    if (/^今日已在麻瓜屋签到/.test(reply)) return '麻瓜屋签到：今日已签到。'
    if (/^麻瓜屋签到成功/.test(reply) || /^麻瓜屋请求失败/.test(reply)) return reply
    return `麻瓜屋签到：${reply}`
  } catch (error) {
    return `麻瓜屋签到失败：${formatFetchError(error)}`
  }
}

async function handleExchange(ctx, config, session, input) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ready
  if (!ctx.monetary || typeof ctx.monetary.cost !== 'function' || typeof ctx.monetary.gain !== 'function') {
    return '洋葱币系统未启用，无法兑换。'
  }

  const onionCoins = parseExchangeCoins(input)
  if (!onionCoins) {
    return `用法：op mguawu exchange <洋葱币>（必须是 ${EXCHANGE_RATE} 的整数倍）`
  }
  if (onionCoins > MAX_EXCHANGE_COINS) {
    return `单次最多兑换 ${MAX_EXCHANGE_COINS} 洋葱币。`
  }

  const uid = getUid(session)
  return withExchangeLock(uid, async () => {
    const binding = await getBinding(ctx, uid)
    if (!binding) return '请先登录麻瓜屋生成绑定码，然后发送：op mguawu bind <绑定码>'

    const unfinished = await getUnfinishedExchange(ctx, uid)
    if (unfinished) {
      return resumeExchange(ctx, config, session, binding, unfinished)
    }

    const currency = getCurrency(config)
    const websitePoints = onionCoins / EXCHANGE_RATE
    const limitReply = await checkExchangeQuota(ctx, config, uid, currency, websitePoints)
    if (limitReply) return limitReply

    const balance = await getWalletBalance(ctx, uid, currency)
    if (balance < onionCoins) {
      return `洋葱币不足：当前 ${balance}，兑换 ${websitePoints} 网站积分需要 ${onionCoins} 洋葱币。`
    }

    const now = new Date()
    const exchange = {
      requestId: `opx-${randomUUID()}`,
      uid,
      wpUserId: Number(binding.wpUserId),
      currency,
      onionCoins,
      websitePoints,
      status: 'pending',
      lastError: '',
      createdAt: now,
      updatedAt: now,
      completedAt: null,
    }
    await ctx.database.create('onion_mguawu_exchange', exchange)

    try {
      await ctx.monetary.cost(uid, onionCoins, currency)
    } catch (_) {
      await ctx.database.set('onion_mguawu_exchange', { requestId: exchange.requestId }, {
        status: 'failed',
        lastError: '洋葱币扣除失败',
        updatedAt: new Date(),
      })
      return '洋葱币扣除失败，请确认余额后重试。'
    }

    exchange.status = 'charged'
    await ctx.database.set('onion_mguawu_exchange', { requestId: exchange.requestId }, {
      status: 'charged',
      updatedAt: new Date(),
    })
    return completeExchange(ctx, config, session, binding, exchange)
  })
}

async function resumeExchange(ctx, config, session, binding, exchange) {
  if (exchange.status === 'refund_pending') {
    try {
      await ctx.monetary.gain(exchange.uid, exchange.onionCoins, exchange.currency)
      await ctx.database.set('onion_mguawu_exchange', { requestId: exchange.requestId }, {
        status: 'refunded',
        lastError: '',
        updatedAt: new Date(),
        completedAt: new Date(),
      })
      return `上一笔兑换失败，${exchange.onionCoins} 洋葱币现已退回，请重新发起兑换。`
    } catch (_) {
      return '上一笔兑换退款仍未完成，本次没有再次扣币，请联系管理员。'
    }
  }
  if (exchange.status !== 'charged') {
    return '检测到一笔状态不明的兑换，本次没有再次扣币，请联系管理员核对。'
  }
  return completeExchange(ctx, config, session, binding, exchange)
}

async function completeExchange(ctx, config, session, binding, exchange) {
  const result = await callMguawuApi(ctx, config, 'exchange', {
    request_id: exchange.requestId,
    wp_user_id: exchange.wpUserId,
    koishi_uid: exchange.uid,
    platform: session.platform || '',
    platform_user_id: String(session.userId || ''),
    onion_coins: exchange.onionCoins,
  })

  if (result.ok) {
    const websitePoints = Number(result.data.website_points || exchange.websitePoints)
    const pointsBalance = Number(result.data.points_balance || 0)
    await ctx.database.set('onion_mguawu_exchange', { requestId: exchange.requestId }, {
      status: 'completed',
      lastError: '',
      updatedAt: new Date(),
      completedAt: new Date(),
    })
    return [
      `兑换成功：-${exchange.onionCoins} 洋葱币，+${websitePoints} 网站积分。`,
      pointsBalance >= 0 ? `网站积分余额：${pointsBalance}` : '',
    ].filter(Boolean).join('\n')
  }

  if (!result.definitive) {
    await ctx.database.set('onion_mguawu_exchange', { requestId: exchange.requestId }, {
      status: 'charged',
      lastError: result.message || '网站响应状态不明',
      updatedAt: new Date(),
    })
    return [
      '洋葱币已扣除，但网站到账状态暂未确认。请稍后再次发送同一兑换命令；系统会先恢复这笔记录，不会重复扣币。',
      `待确认请求：${exchange.requestId}`,
      result.message ? `网络原因：${result.message}` : '',
    ].filter(Boolean).join('\n')
  }

  try {
    await ctx.monetary.gain(exchange.uid, exchange.onionCoins, exchange.currency)
    await ctx.database.set('onion_mguawu_exchange', { requestId: exchange.requestId }, {
      status: 'refunded',
      lastError: result.message || '网站拒绝兑换',
      updatedAt: new Date(),
      completedAt: new Date(),
    })
    return `${result.message}\n兑换未完成，${exchange.onionCoins} 洋葱币已退回。`
  } catch (_) {
    await ctx.database.set('onion_mguawu_exchange', { requestId: exchange.requestId }, {
      status: 'refund_pending',
      lastError: result.message || '网站拒绝兑换',
      updatedAt: new Date(),
    })
    return `${result.message}\n退款暂未完成，本次记录已保留，请稍后再次发送兑换命令。`
  }
}

function parseExchangeCoins(input) {
  const text = normalize(input)
  if (!/^\d+$/.test(text)) return 0
  const amount = Number(text)
  if (!Number.isSafeInteger(amount) || amount < EXCHANGE_RATE || amount % EXCHANGE_RATE !== 0) return 0
  return amount
}

async function getUnfinishedExchange(ctx, uid) {
  const records = await ctx.database.get('onion_mguawu_exchange', { uid })
  return records
    .filter((item) => ['pending', 'charged', 'refund_pending'].includes(item.status))
    .sort((left, right) => new Date(left.createdAt || 0) - new Date(right.createdAt || 0))[0] || null
}

async function getWalletBalance(ctx, uid, currency) {
  const [record] = await ctx.database.get('monetary', { uid, currency }, ['value'])
  return Math.max(0, Math.floor(Number(record && record.value || 0)))
}

function getCurrency(config) {
  return normalize(config.monetaryCurrency) || 'default'
}

async function withExchangeLock(uid, task) {
  const key = String(uid)
  const previous = exchangeLocks.get(key) || Promise.resolve()
  let release
  const current = new Promise((resolve) => {
    release = resolve
  })
  const chained = previous.then(() => current, () => current)
  exchangeLocks.set(key, chained)
  try {
    await previous.catch(() => {})
    return await task()
  } finally {
    release()
    if (exchangeLocks.get(key) === chained) exchangeLocks.delete(key)
  }
}

async function handleStatus(ctx, config, session) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ready

  const binding = await getBinding(ctx, getUid(session))
  if (!binding) return '请先登录麻瓜屋生成绑定码，然后发送：op mguawu bind <绑定码>'

  const result = await callMguawuApi(ctx, config, 'status', {
    wp_user_id: binding.wpUserId,
  })
  if (!result.ok) {
    const unfinished = await getUnfinishedExchange(ctx, getUid(session))
    return [
      result.message,
      unfinished ? `待确认兑换：${unfinished.onionCoins} 洋葱币（请求 ${unfinished.requestId}）` : '',
      unfinished ? '待确认记录仍在，本次状态查询没有再次扣币。' : '',
    ].filter(Boolean).join('\n')
  }

  const signed = result.data.signed_today || result.data.already_signed
  const unfinished = await getUnfinishedExchange(ctx, getUid(session))
  const quota = await getExchangeQuota(ctx, config, getUid(session), getCurrency(config))
  return [
    `麻瓜屋账号：${binding.displayName || `用户 ${binding.wpUserId}`}`,
    `今日签到：${signed ? '已签到' : '未签到'}`,
    `兑换比例：${EXCHANGE_RATE} 洋葱币 = 1 网站积分`,
    formatQuotaLine('今日可兑换', quota.daily),
    formatQuotaLine('本月可兑换', quota.monthly),
    unfinished ? '兑换状态：有一笔待确认记录，再次发送兑换命令可继续处理' : '兑换状态：正常',
  ].join('\n')
}

async function checkExchangeQuota(ctx, config, uid, currency, websitePoints) {
  const singleLimit = getPositiveLimit(config.mguawuExchangeSinglePointLimit)
  if (singleLimit && websitePoints > singleLimit) {
    return `单次最多兑换 ${singleLimit} 网站积分（需要 ${singleLimit * EXCHANGE_RATE} 洋葱币）。`
  }

  const quota = await getExchangeQuota(ctx, config, uid, currency)
  if (quota.daily.limit && websitePoints > quota.daily.remaining) {
    return `今日最多还可兑换 ${quota.daily.remaining} 网站积分。`
  }
  if (quota.monthly.limit && websitePoints > quota.monthly.remaining) {
    return `本月最多还可兑换 ${quota.monthly.remaining} 网站积分。`
  }
  return ''
}

async function getExchangeQuota(ctx, config, uid, currency) {
  const dailyLimit = getPositiveLimit(config.mguawuExchangeDailyPointLimit)
  const monthlyLimit = getPositiveLimit(config.mguawuExchangeMonthlyPointLimit)
  const records = await ctx.database.get('onion_mguawu_exchange', { uid, currency })
  const counted = records.filter((item) => ['pending', 'charged', 'completed'].includes(item.status))
  const dailyUsed = sumExchangePoints(counted, (item) => isCurrentExchangeDay(item.createdAt, config))
  const monthlyUsed = sumExchangePoints(counted, (item) => isCurrentExchangeMonth(item.createdAt, config))

  return {
    daily: buildQuota(dailyLimit, dailyUsed),
    monthly: buildQuota(monthlyLimit, monthlyUsed),
  }
}

function sumExchangePoints(records, predicate) {
  return records.reduce((sum, item) => {
    if (!predicate(item)) return sum
    return sum + Math.max(0, Math.floor(Number(item.websitePoints || 0)))
  }, 0)
}

function buildQuota(limit, used) {
  const normalizedUsed = Math.max(0, Math.floor(Number(used || 0)))
  if (!limit) return { limit: 0, used: normalizedUsed, remaining: Number.MAX_SAFE_INTEGER }
  return {
    limit,
    used: normalizedUsed,
    remaining: Math.max(0, limit - normalizedUsed),
  }
}

function formatQuotaLine(label, quota) {
  if (!quota.limit) return `${label}：不限制`
  return `${label}：${quota.remaining}/${quota.limit} 网站积分`
}

function getPositiveLimit(value) {
  const amount = Math.floor(Number(value || 0))
  return Number.isFinite(amount) && amount > 0 ? amount : 0
}

function isCurrentExchangeDay(value, config) {
  const date = toDate(value)
  if (!date) return false
  return getExchangeDay(date, config) === getExchangeDay(new Date(), config)
}

function isCurrentExchangeMonth(value, config) {
  const date = toDate(value)
  if (!date) return false
  const left = getExchangeLocalDate(date, config)
  const right = getExchangeLocalDate(new Date(), config)
  return left.getUTCFullYear() === right.getUTCFullYear() && left.getUTCMonth() === right.getUTCMonth()
}

function getExchangeDay(date, config) {
  const local = getExchangeLocalDate(date, config)
  return Math.floor(local.getTime() / (24 * 60 * 60 * 1000))
}

function getExchangeLocalDate(date, config) {
  const offsetMinutes = Number.isFinite(Number(config.economyTimezoneOffsetMinutes))
    ? Number(config.economyTimezoneOffsetMinutes)
    : 480
  const resetHour = Number.isFinite(Number(config.economyDailyResetHour))
    ? Math.min(23, Math.max(0, Number(config.economyDailyResetHour)))
    : 0
  return new Date(date.getTime() + offsetMinutes * 60 * 1000 - resetHour * 60 * 60 * 1000)
}

function toDate(value) {
  if (!value) return null
  const date = value instanceof Date ? value : new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

async function handleUnbind(ctx, config, session) {
  const ready = ensureReady(ctx, config, session)
  if (ready) return ready

  const uid = getUid(session)
  const binding = await getBinding(ctx, uid)
  if (!binding) return '当前未绑定麻瓜屋账号。'
  if (await getUnfinishedExchange(ctx, uid)) {
    return '当前有未完成的积分兑换，请先再次发送兑换命令完成确认后再解绑。'
  }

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
  if (!config.mguawuEnabled || !config.mguawuApiBaseUrl || !config.mguawuApiSecret) return '麻瓜屋桥接未配置。'
  if (!ctx.database) return '麻瓜屋桥接需要启用数据库。'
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
        return {
          ok: false,
          definitive: true,
          message: `麻瓜屋请求失败：${result.data.message || result.data.msg || '网站返回失败'}`,
        }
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
          definitive: Boolean(status && status < 500),
          message: `麻瓜屋请求失败：${data.message || data.msg || `HTTP ${status}`}`,
        }
      }
      const primary = {
        ok: false,
        retryable: true,
        definitive: false,
        message: `麻瓜屋请求失败：${formatFetchError(error)}`,
      }
      const fallback = await postJsonIpv4(requestUrl, payload, headers, options)
      return fallback.ok || fallback.definitive
        ? fallback
        : mergeTransportErrors(primary, fallback)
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
      definitive: response.status < 500,
      message: `麻瓜屋请求失败：${data.message || data.msg || `HTTP ${response.status}`}`,
    }
  }
  return { ok: true, data }
}

/**
 * Bypass Koishi/global proxy resolution after an ambiguous transport failure.
 * The website bridge is idempotent, so retrying the same payload through a
 * fresh IPv4 socket cannot grant points twice.
 */
function postJsonIpv4(requestUrl, payload, headers, options) {
  return new Promise((resolve) => {
    let target
    try {
      target = new URL(requestUrl)
    } catch (error) {
      resolve({
        ok: false,
        retryable: false,
        definitive: true,
        message: `麻瓜屋IPv4请求失败：地址无效（${formatFetchError(error)}）`,
      })
      return
    }

    const transport = target.protocol === 'https:' ? https : target.protocol === 'http:' ? http : null
    if (!transport) {
      resolve({
        ok: false,
        retryable: false,
        definitive: true,
        message: `麻瓜屋IPv4请求失败：不支持 ${target.protocol} 协议`,
      })
      return
    }

    const body = Buffer.from(JSON.stringify(payload || {}))
    const requestHeaders = {
      ...headers,
      'content-length': String(body.length),
    }
    const request = transport.request(target, {
      method: 'POST',
      headers: requestHeaders,
      family: 4,
      agent: false,
    }, (response) => {
      const chunks = []
      let size = 0
      response.on('data', (chunk) => {
        size += chunk.length
        if (size > 1024 * 1024) {
          request.destroy(new Error('网站响应超过 1MB 限制'))
          return
        }
        chunks.push(chunk)
      })
      response.on('end', () => {
        const text = Buffer.concat(chunks).toString('utf8')
        let data = {}
        try {
          data = text ? JSON.parse(text) : {}
        } catch (_) {
          resolve({
            ok: false,
            retryable: false,
            definitive: false,
            message: `麻瓜屋IPv4请求失败：网站返回内容无法解析（HTTP ${response.statusCode || 0}）`,
          })
          return
        }
        const status = Number(response.statusCode || 0)
        if (status < 200 || status >= 300) {
          resolve({
            ok: false,
            retryable: status >= 500 || status === 0,
            definitive: status > 0 && status < 500,
            message: `麻瓜屋IPv4请求失败：${data.message || data.msg || `HTTP ${status}`}`,
          })
          return
        }
        resolve({ ok: true, data })
      })
    })

    request.setTimeout(Math.max(1000, Number(options.timeoutMs || 20000)), () => {
      const error = new Error('请求超时')
      error.code = 'ETIMEDOUT'
      request.destroy(error)
    })
    request.on('error', (error) => {
      resolve({
        ok: false,
        retryable: true,
        definitive: false,
        message: `麻瓜屋IPv4请求失败：${formatFetchError(error)}`,
      })
    })
    request.end(body)
  })
}

function mergeTransportErrors(primary, fallback) {
  return {
    ok: false,
    retryable: true,
    definitive: false,
    message: `${primary.message}；备用IPv4通道：${fallback.message}`,
  }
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
  return ['mguawu', '麻瓜屋', '麻瓜屋绑定', '麻瓜屋签到', '麻瓜屋兑换', '麻瓜屋状态', '麻瓜屋解绑'].includes(name)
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
  signBoundAccountIfAvailable,
}
