'use strict'

const { DEFAULT_LOTTERY_PRIZES } = require('./config')

const DAY_MS = 24 * 60 * 60 * 1000
const bankLocks = new Map()

function normalizeArg(value) {
  return String(value || '').trim()
}

function registerEconomyTables(ctx) {
  if (!ctx || !ctx.model || typeof ctx.model.extend !== 'function') return
  ctx.model.extend('onion_bank', {
    uid: 'unsigned',
    currency: 'string',
    balance: 'unsigned',
    interestRemainder: 'double',
    settledDay: 'integer',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency'],
  })
  ctx.model.extend('onion_economy_daily', {
    uid: 'unsigned',
    currency: 'string',
    day: 'integer',
    lotteryCount: 'unsigned',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency', 'day'],
  })
  ctx.model.extend('onion_economy_log', {
    id: 'unsigned',
    uid: 'unsigned',
    targetUid: 'unsigned',
    currency: 'string',
    type: 'string',
    amount: 'integer',
    balance: 'integer',
    detail: 'text',
    createdAt: 'timestamp',
  }, {
    autoInc: true,
  })
}

async function routeEconomyCommand(ctx, config, argv, name, arg) {
  if (name === 'coin') return handleBalance(ctx, config, argv.session)
  if (name === 'bank') return handleBank(ctx, config, argv.session, arg)
  if (name === 'pay' || name === '转账') return handleTransfer(ctx, config, argv.session, arg)
  if (name === 'lottery' || name === '抽奖') return handleLottery(ctx, config, argv.session)
  return ''
}

async function handleBalance(ctx, config, session) {
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID，无法查询货币。'
  if (!ctx || !ctx.database || typeof ctx.database.get !== 'function') {
    return '货币系统未启用，无法查询货币。'
  }

  const currency = getCurrency(config)
  try {
    const value = await getWalletBalance(ctx, uid, currency)
    return `当前货币：${value}`
  } catch (error) {
    return `货币查询失败：${error && error.message || String(error)}`
  }
}

async function chargeMonetary(ctx, config, session, amount, actionName) {
  if (!config.enableMonetary || !amount) return ''
  const ready = requireMonetary(ctx, false)
  if (ready) return ready
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID，无法扣除货币。'
  try {
    await ctx.monetary.cost(uid, amount, getCurrency(config))
    return ''
  } catch (_) {
    return `货币不足，无法${actionName}。本次需要 ${amount} 货币。`
  }
}

async function chargeQuery(ctx, config, session) {
  return chargeMonetary(ctx, config, session, Number(config.queryCost || 0), '查询')
}

async function chargeDownload(ctx, config, session) {
  return chargeMonetary(ctx, config, session, Number(config.downloadCost || 0), '下载')
}

async function refundDownload(ctx, config, session, amount) {
  if (!config.enableMonetary || !amount) return true
  if (!ctx || !ctx.monetary || typeof ctx.monetary.gain !== 'function') return false
  const uid = getSessionUid(session)
  if (uid == null) return false
  try {
    await ctx.monetary.gain(uid, amount, getCurrency(config))
    return true
  } catch (_) {
    return false
  }
}

async function handleBank(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'

  const text = normalizeArg(arg)
  if (!text) {
    return withUserLock(config, uid, async () => {
      await settleInterest(ctx, config, uid)
      const currency = getCurrency(config)
      const wallet = await getWalletBalance(ctx, uid, currency)
      const bank = await getBankRecord(ctx, config, uid)
      return [
        `钱包：${wallet}`,
        `银行：${bank.balance}`,
        `日利率：${formatInterestRate(config)}`,
      ].join('\n')
    })
  }

  const [action, ...rest] = text.split(/\s+/)
  const lowered = action.toLowerCase()
  const depositActions = ['in', 'op.bank.in', 'bank.in', '存', '存入', 'deposit']
  const withdrawActions = ['out', 'op.bank.out', 'bank.out', '取', '取出', 'withdraw']
  const aliasOnlyAction = depositActions.includes(lowered) || withdrawActions.includes(lowered)
  const amount = parsePositiveInteger(rest.join(' ') || action)
    || aliasOnlyAction && parseTrailingAmount(session && session.content)
  if (depositActions.includes(lowered)) {
    return depositBank(ctx, config, session, amount)
  }
  if (withdrawActions.includes(lowered)) {
    return withdrawBank(ctx, config, session, amount)
  }
  return '用法：op bank | op bank in 100 | op bank out 100'
}

async function depositBank(ctx, config, session, amount) {
  const uid = getSessionUid(session)
  if (!amount) return '金额必须是正整数。'
  return withUserLock(config, uid, async () => {
    await settleInterest(ctx, config, uid)
    const currency = getCurrency(config)
    try {
      await ctx.monetary.cost(uid, amount, currency)
    } catch (_) {
      return `货币不足，无法存款。本次需要 ${amount} 货币。`
    }
    try {
      const record = await getBankRecord(ctx, config, uid)
      await saveBankRecord(ctx, {
        ...record,
        balance: Number(record.balance || 0) + amount,
        updatedAt: new Date(),
      })
      await logEconomy(ctx, { uid, currency, type: 'bank_deposit', amount, balance: record.balance + amount })
      return `存款成功：${amount}`
    } catch (error) {
      await safeGain(ctx, uid, amount, currency)
      return `存款失败：${error && error.message || String(error)}`
    }
  })
}

async function withdrawBank(ctx, config, session, amount) {
  const uid = getSessionUid(session)
  if (!amount) return '金额必须是正整数。'
  return withUserLock(config, uid, async () => {
    await settleInterest(ctx, config, uid)
    const currency = getCurrency(config)
    const record = await getBankRecord(ctx, config, uid)
    if (Number(record.balance || 0) < amount) return '银行余额不足。'
    const next = {
      ...record,
      balance: Number(record.balance || 0) - amount,
      updatedAt: new Date(),
    }
    await saveBankRecord(ctx, next)
    try {
      await ctx.monetary.gain(uid, amount, currency)
      await logEconomy(ctx, { uid, currency, type: 'bank_withdraw', amount: -amount, balance: next.balance })
      return `取款成功：${amount}`
    } catch (error) {
      await saveBankRecord(ctx, record)
      return `取款失败：${error && error.message || String(error)}`
    }
  })
}

async function handleTransfer(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'

  const parsed = parseTransferArg(arg)
  if (!parsed) return '用法：op pay @用户 100'
  const minAmount = Math.max(1, Number(config.transferMinAmount || 1))
  if (parsed.amount < minAmount) return `转账金额不能低于 ${minAmount}。`

  const target = await resolveTargetUid(ctx, session, parsed.target)
  if (!target.uid) return '未找到转账目标。请使用 @用户 或 Koishi 用户 ID。'
  if (target.uid === uid) return '不能给自己转账。'

  return withMultiUserLock(config, [uid, target.uid], async () => {
    await settleInterest(ctx, config, uid)
    const currency = getCurrency(config)
    try {
      await ctx.monetary.cost(uid, parsed.amount, currency)
    } catch (_) {
      return `货币不足，无法转账。本次需要 ${parsed.amount} 货币。`
    }
    try {
      await ctx.monetary.gain(target.uid, parsed.amount, currency)
      await logEconomy(ctx, {
        uid,
        targetUid: target.uid,
        currency,
        type: 'transfer',
        amount: parsed.amount,
        detail: target.label,
      })
      return `转账成功：已向目标转账 ${parsed.amount}`
    } catch (error) {
      await safeGain(ctx, uid, parsed.amount, currency)
      return `转账失败：${error && error.message || String(error)}`
    }
  })
}

async function handleLottery(ctx, config, session) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.lotteryEnabled) return '抽奖当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const cost = Math.max(1, Number(config.lotteryCost || 10))

  return withUserLock(config, uid, async () => {
    await settleInterest(ctx, config, uid)
    const currency = getCurrency(config)
    const daily = await getDailyRecord(ctx, uid, currency)
    const limit = Math.max(0, Number(config.lotteryDailyLimit || 0))
    if (limit && Number(daily.lotteryCount || 0) >= limit) {
      return `今日抽奖次数已用完。每日上限：${limit}`
    }

    try {
      await ctx.monetary.cost(uid, cost, currency)
    } catch (_) {
      return `货币不足，无法抽奖。本次需要 ${cost} 货币。`
    }

    const prize = pickLotteryPrize(config)
    try {
      if (prize.reward > 0) await ctx.monetary.gain(uid, prize.reward, currency)
      await saveDailyRecord(ctx, {
        ...daily,
        lotteryCount: Number(daily.lotteryCount || 0) + 1,
        updatedAt: new Date(),
      })
      await logEconomy(ctx, {
        uid,
        currency,
        type: 'lottery',
        amount: Number(prize.reward || 0) - cost,
        detail: prize.name,
      })
      return [
        `花费 ${cost} 货币进行抽奖。`,
        `抽奖结果：${prize.name}，获得 ${prize.reward}`,
      ].join('\n')
    } catch (error) {
      await safeGain(ctx, uid, cost, currency)
      return `抽奖失败：${error && error.message || String(error)}`
    }
  })
}

async function settleInterest(ctx, config, uid) {
  const record = await getBankRecord(ctx, config, uid)
  const today = currentDay()
  const lastDay = Number(record.settledDay || today)
  const days = Math.min(Math.max(0, today - lastDay), Math.max(0, Number(config.bankMaxSettleDays || 30)))
  if (!days) return { credited: 0, record }

  const bps = Math.max(0, Number(config.bankDailyInterestBps || 0))
  const raw = Number(record.balance || 0) * bps * days / 10000 + Number(record.interestRemainder || 0)
  const credited = Math.floor(raw)
  const interestRemainder = raw - credited
  const next = {
    ...record,
    balance: Number(record.balance || 0) + credited,
    interestRemainder,
    settledDay: today,
    updatedAt: new Date(),
  }
  await saveBankRecord(ctx, next)
  if (credited) {
    await logEconomy(ctx, {
      uid,
      currency: getCurrency(config),
      type: 'bank_interest',
      amount: credited,
      balance: next.balance,
      detail: `${days}d`,
    })
  }
  return { credited, record: next }
}

async function getWalletBalance(ctx, uid, currency) {
  const [data] = await ctx.database.get('monetary', { uid, currency }, ['value'])
  return data && Number.isFinite(Number(data.value)) ? Number(data.value) : 0
}

async function getBankRecord(ctx, config, uid) {
  const currency = getCurrency(config)
  const [record] = await ctx.database.get('onion_bank', { uid, currency })
  if (record) return normalizeBankRecord(record, uid, currency)
  const fresh = normalizeBankRecord({
    uid,
    currency,
    balance: 0,
    interestRemainder: 0,
    settledDay: currentDay(),
    updatedAt: new Date(),
  }, uid, currency)
  await ctx.database.create('onion_bank', fresh)
  return fresh
}

function normalizeBankRecord(record, uid, currency) {
  return {
    uid,
    currency,
    balance: Math.max(0, Number(record.balance || 0)),
    interestRemainder: Number(record.interestRemainder || 0),
    settledDay: Number(record.settledDay || currentDay()),
    updatedAt: record.updatedAt || new Date(),
  }
}

async function saveBankRecord(ctx, record) {
  await ctx.database.set('onion_bank', {
    uid: record.uid,
    currency: record.currency,
  }, {
    balance: Math.max(0, Math.floor(Number(record.balance || 0))),
    interestRemainder: Number(record.interestRemainder || 0),
    settledDay: Number(record.settledDay || currentDay()),
    updatedAt: record.updatedAt || new Date(),
  })
}

async function getDailyRecord(ctx, uid, currency) {
  const day = currentDay()
  const [record] = await ctx.database.get('onion_economy_daily', { uid, currency, day })
  if (record) return {
    uid,
    currency,
    day,
    lotteryCount: Number(record.lotteryCount || 0),
    updatedAt: record.updatedAt || new Date(),
  }
  const fresh = { uid, currency, day, lotteryCount: 0, updatedAt: new Date() }
  await ctx.database.create('onion_economy_daily', fresh)
  return fresh
}

async function saveDailyRecord(ctx, record) {
  await ctx.database.set('onion_economy_daily', {
    uid: record.uid,
    currency: record.currency,
    day: record.day,
  }, {
    lotteryCount: Number(record.lotteryCount || 0),
    updatedAt: record.updatedAt || new Date(),
  })
}

async function logEconomy(ctx, entry) {
  if (!ctx || !ctx.database || typeof ctx.database.create !== 'function') return
  try {
    await ctx.database.create('onion_economy_log', {
      uid: Number(entry.uid || 0),
      targetUid: Number(entry.targetUid || 0),
      currency: String(entry.currency || 'default'),
      type: String(entry.type || ''),
      amount: Math.trunc(Number(entry.amount || 0)),
      balance: Math.trunc(Number(entry.balance || 0)),
      detail: String(entry.detail || ''),
      createdAt: new Date(),
    })
  } catch (_) {}
}

function parseTransferArg(arg) {
  const text = normalizeArg(arg)
  const at = text.match(/<at\s+[^>]*id=["']?([^"'\s/>]+)["']?[^>]*>/i)
  if (at) {
    const rest = text.replace(at[0], ' ').trim()
    const amount = parsePositiveInteger(rest)
    return amount ? { target: at[1], amount } : null
  }
  const parts = text.split(/\s+/).filter(Boolean)
  if (parts.length < 2) return null
  const amount = parsePositiveInteger(parts[parts.length - 1])
  if (!amount) return null
  return { target: parts.slice(0, -1).join(' '), amount }
}

async function resolveTargetUid(ctx, session, target) {
  const raw = normalizeArg(target)
  const numeric = raw.match(/^\d+$/) ? Number(raw) : 0
  if (numeric && ctx && ctx.database && typeof ctx.database.get === 'function') {
    const [user] = await ctx.database.get('user', { id: numeric }, ['id'])
    if (user && user.id != null) return { uid: numeric, label: `用户 ${numeric}` }
  } else if (numeric && numeric <= 2147483647) {
    return { uid: numeric, label: `用户 ${numeric}` }
  }
  if (ctx && ctx.database && typeof ctx.database.getUser === 'function' && session && session.platform) {
    const user = await ctx.database.getUser(session.platform, raw, ['id'])
    if (user && user.id != null) return { uid: Number(user.id), label: `<at id="${raw}"/>` }
  }
  return { uid: 0, label: raw }
}

function pickLotteryPrize(config) {
  const prizes = normalizePrizes(config.lotteryPrizes)
  const total = prizes.reduce((sum, item) => sum + item.weight, 0)
  let roll = Math.random() * total
  for (const prize of prizes) {
    roll -= prize.weight
    if (roll < 0) return prize
  }
  return prizes[prizes.length - 1]
}

function normalizePrizes(prizes) {
  const source = Array.isArray(prizes) && prizes.length ? prizes : DEFAULT_LOTTERY_PRIZES
  const normalized = source
    .map((item) => ({
      name: normalizeArg(item && item.name) || '奖项',
      weight: Math.max(0, Number(item && item.weight || 0)),
      reward: Math.max(0, Math.floor(Number(item && item.reward || 0))),
    }))
    .filter((item) => item.weight > 0)
  return normalized.length ? normalized : DEFAULT_LOTTERY_PRIZES
}

function parsePositiveInteger(value) {
  const match = normalizeArg(value).match(/^\d+$/)
  if (!match) return 0
  const amount = Number(match[0])
  return Number.isSafeInteger(amount) && amount > 0 ? amount : 0
}

function parseTrailingAmount(value) {
  const match = normalizeArg(value).match(/(\d+)\s*$/)
  if (!match) return 0
  return parsePositiveInteger(match[1])
}

function requireEconomy(ctx, config) {
  if (!config.enableEconomy) return '经济系统当前未开启。'
  return requireMonetary(ctx, true)
}

function requireMonetary(ctx, needDatabase) {
  if (!ctx || !ctx.monetary || typeof ctx.monetary.cost !== 'function' || typeof ctx.monetary.gain !== 'function') {
    return '货币系统未启用，无法执行该操作。请先启用 monetary 插件。'
  }
  if (needDatabase && (!ctx.database || typeof ctx.database.get !== 'function' || typeof ctx.database.set !== 'function' || typeof ctx.database.create !== 'function')) {
    return '数据库未启用，无法使用经济系统。'
  }
  return ''
}

async function safeGain(ctx, uid, amount, currency) {
  try {
    await ctx.monetary.gain(uid, amount, currency)
    return true
  } catch (_) {
    return false
  }
}

async function withUserLock(config, uid, task) {
  return withLock(lockKey(config, uid), task)
}

async function withMultiUserLock(config, uids, task) {
  const keys = [...new Set(uids.map((uid) => lockKey(config, uid)))].sort()
  let run = task
  for (const key of keys.reverse()) {
    const next = run
    run = () => withLock(key, next)
  }
  return run()
}

async function withLock(key, task) {
  const previous = bankLocks.get(key) || Promise.resolve()
  let release
  const current = new Promise((resolve) => {
    release = resolve
  })
  const chained = previous.then(() => current, () => current)
  bankLocks.set(key, chained)
  try {
    await previous.catch(() => {})
    return await task()
  } finally {
    release()
    if (bankLocks.get(key) === chained) bankLocks.delete(key)
  }
}

function lockKey(config, uid) {
  return `${getCurrency(config)}:${uid}`
}

function getSessionUid(session) {
  const uid = session && session.user && session.user.id
  return uid == null ? null : Number(uid)
}

function getCurrency(config) {
  return normalizeArg(config.monetaryCurrency) || 'default'
}

function currentDay() {
  return Math.floor(Date.now() / DAY_MS)
}

function formatInterestRate(config) {
  return `${(Number(config.bankDailyInterestBps || 0) / 100).toFixed(2)}%`
}

module.exports = {
  chargeDownload,
  chargeQuery,
  chargeMonetary,
  handleBalance,
  registerEconomyTables,
  refundDownload,
  routeEconomyCommand,
}
