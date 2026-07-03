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
    signClaimed: 'unsigned',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency', 'day'],
  })
  ctx.model.extend('onion_loan', {
    uid: 'unsigned',
    currency: 'string',
    debt: 'unsigned',
    interestRemainder: 'double',
    settledDay: 'integer',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency'],
  })
  ctx.model.extend('onion_lottery_state', {
    uid: 'unsigned',
    currency: 'string',
    missCount: 'unsigned',
    updatedAt: 'timestamp',
  }, {
    primary: ['uid', 'currency'],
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
  if (name === 'lottery' || name === '抽奖') return handleLottery(ctx, config, argv.session, arg)
  if (name === 'sign' || name === '签到') return handleSign(ctx, config, argv.session)
  if (name === 'loan' || name === '借钱') return handleLoan(ctx, config, argv.session, arg)
  if (name === 'repay' || name === '还款') return handleRepay(ctx, config, argv.session, arg)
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

async function handleLottery(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.lotteryEnabled) return '抽奖当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const cost = Math.max(1, Number(config.lotteryCost || 10))
  const count = parseLotteryCount(arg, config)
  if (!count) return '用法：op lottery 或 op lottery 10'

  return withUserLock(config, uid, async () => {
    await settleInterest(ctx, config, uid)
    await settleLoan(ctx, config, uid)
    const currency = getCurrency(config)
    const daily = await getDailyRecord(ctx, uid, currency)
    const limit = Math.max(0, Number(config.lotteryDailyLimit || 0))
    if (limit && Number(daily.lotteryCount || 0) + count > limit) {
      return `今日抽奖次数已用完。每日上限：${limit}`
    }
    const totalCost = cost * count

    try {
      await ctx.monetary.cost(uid, totalCost, currency)
    } catch (_) {
      return `货币不足，无法抽奖。本次需要 ${totalCost} 货币。`
    }

    try {
      const state = await getLotteryState(ctx, uid, currency)
      const draw = drawLottery(config, count, state)
      if (draw.totalReward > 0) await ctx.monetary.gain(uid, draw.totalReward, currency)
      await saveLotteryState(ctx, {
        ...state,
        missCount: draw.missCount,
        updatedAt: new Date(),
      })
      await saveDailyRecord(ctx, {
        ...daily,
        lotteryCount: Number(daily.lotteryCount || 0) + count,
        updatedAt: new Date(),
      })
      await logEconomy(ctx, {
        uid,
        currency,
        type: 'lottery',
        amount: draw.totalReward - totalCost,
        detail: formatLotterySummary(draw.prizes),
      })
      return formatLotteryReply(totalCost, count, draw)
    } catch (error) {
      await safeGain(ctx, uid, totalCost, currency)
      return `抽奖失败：${error && error.message || String(error)}`
    }
  })
}

async function handleSign(ctx, config, session) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.signEnabled) return '签到当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'

  return withUserLock(config, uid, async () => {
    await settleInterest(ctx, config, uid)
    const currency = getCurrency(config)
    const daily = await getDailyRecord(ctx, uid, currency)
    if (Number(daily.signClaimed || 0)) return '今日已签到。'

    const reward = randomInt(
      Math.max(0, Number(config.signMinReward || 0)),
      Math.max(0, Number(config.signMaxReward || 0)),
    )
    const loan = await settleLoan(ctx, config, uid)
    const repay = Math.min(Number(loan.debt || 0), reward)
    const income = reward - repay
    if (repay) await saveLoanRecord(ctx, {
      ...loan,
      debt: Number(loan.debt || 0) - repay,
      updatedAt: new Date(),
    })
    if (income) await ctx.monetary.gain(uid, income, currency)
    await saveDailyRecord(ctx, {
      ...daily,
      signClaimed: 1,
      updatedAt: new Date(),
    })
    await logEconomy(ctx, {
      uid,
      currency,
      type: 'sign',
      amount: income,
      detail: repay ? `reward=${reward};repay=${repay}` : `reward=${reward}`,
    })

    const currentLoan = await getLoanRecord(ctx, config, uid)
    return [
      `签到成功：获得 ${reward} 货币。`,
      repay ? `偿还欠款：${repay}` : '',
      `到账货币：${income}`,
      `当前欠款：${currentLoan.debt}`,
    ].filter(Boolean).join('\n')
  })
}

async function handleLoan(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.loanEnabled) return '借钱当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const amount = parsePositiveInteger(arg)

  return withUserLock(config, uid, async () => {
    const loan = await settleLoan(ctx, config, uid)
    if (!amount) {
      return [
        `可借额度：${Math.max(0, Number(config.loanMaxPrincipal || 50))}`,
        `当前欠款：${loan.debt}`,
        `每日利息：${formatLoanRate(config)}`,
      ].join('\n')
    }
    const maxPrincipal = Math.max(1, Number(config.loanMaxPrincipal || 50))
    const maxDebt = Math.max(maxPrincipal, Number(config.loanMaxDebt || 100))
    if (amount > maxPrincipal) return `单次最多借款 ${maxPrincipal} 货币。`
    if (Number(loan.debt || 0) > 0) return '还有欠款未还，不能继续借钱。'
    if (Number(loan.debt || 0) + amount > maxDebt) return `最高欠款不能超过 ${maxDebt} 货币。`

    const currency = getCurrency(config)
    try {
      await ctx.monetary.gain(uid, amount, currency)
      await saveLoanRecord(ctx, {
        ...loan,
        debt: Number(loan.debt || 0) + amount,
        updatedAt: new Date(),
      })
      await logEconomy(ctx, { uid, currency, type: 'loan_borrow', amount, balance: amount })
      return [
        `借款成功：${amount}`,
        `当前欠款：${amount}`,
        `每日利息：${formatLoanRate(config)}`,
        '每日签到收入会优先偿还欠款。',
      ].join('\n')
    } catch (error) {
      return `借款失败：${error && error.message || String(error)}`
    }
  })
}

async function handleRepay(ctx, config, session, arg) {
  const ready = requireEconomy(ctx, config)
  if (ready) return ready
  if (!config.loanEnabled) return '借钱当前未开启。'
  const uid = getSessionUid(session)
  if (uid == null) return '无法识别你的 Koishi 用户 ID。'
  const amount = parsePositiveInteger(arg)
  if (!amount) return '用法：op repay 20'

  return withUserLock(config, uid, async () => {
    const loan = await settleLoan(ctx, config, uid)
    if (!Number(loan.debt || 0)) return '当前没有欠款。'
    const repay = Math.min(amount, Number(loan.debt || 0))
    const currency = getCurrency(config)
    try {
      await ctx.monetary.cost(uid, repay, currency)
    } catch (_) {
      return `货币不足，无法还款。本次需要 ${repay} 货币。`
    }
    await saveLoanRecord(ctx, {
      ...loan,
      debt: Number(loan.debt || 0) - repay,
      updatedAt: new Date(),
    })
    await logEconomy(ctx, { uid, currency, type: 'loan_repay', amount: -repay, balance: loan.debt - repay })
    return [
      `还款成功：${repay}`,
      `剩余欠款：${Number(loan.debt || 0) - repay}`,
    ].join('\n')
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
    signClaimed: Number(record.signClaimed || 0),
    updatedAt: record.updatedAt || new Date(),
  }
  const fresh = { uid, currency, day, lotteryCount: 0, signClaimed: 0, updatedAt: new Date() }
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
    signClaimed: Number(record.signClaimed || 0),
    updatedAt: record.updatedAt || new Date(),
  })
}

async function getLoanRecord(ctx, config, uid) {
  const currency = getCurrency(config)
  const [record] = await ctx.database.get('onion_loan', { uid, currency })
  if (record) return normalizeLoanRecord(record, uid, currency)
  const fresh = normalizeLoanRecord({
    uid,
    currency,
    debt: 0,
    interestRemainder: 0,
    settledDay: currentDay(),
    updatedAt: new Date(),
  }, uid, currency)
  await ctx.database.create('onion_loan', fresh)
  return fresh
}

function normalizeLoanRecord(record, uid, currency) {
  return {
    uid,
    currency,
    debt: Math.max(0, Math.floor(Number(record.debt || 0))),
    interestRemainder: Number(record.interestRemainder || 0),
    settledDay: Number(record.settledDay || currentDay()),
    updatedAt: record.updatedAt || new Date(),
  }
}

async function saveLoanRecord(ctx, record) {
  await ctx.database.set('onion_loan', {
    uid: record.uid,
    currency: record.currency,
  }, {
    debt: Math.max(0, Math.floor(Number(record.debt || 0))),
    interestRemainder: Number(record.interestRemainder || 0),
    settledDay: Number(record.settledDay || currentDay()),
    updatedAt: record.updatedAt || new Date(),
  })
}

async function settleLoan(ctx, config, uid) {
  const record = await getLoanRecord(ctx, config, uid)
  const today = currentDay()
  const lastDay = Number(record.settledDay || today)
  const days = Math.min(Math.max(0, today - lastDay), Math.max(0, Number(config.loanMaxSettleDays || 30)))
  if (!days || !Number(record.debt || 0)) {
    if (days && !Number(record.debt || 0)) {
      const next = { ...record, settledDay: today, interestRemainder: 0, updatedAt: new Date() }
      await saveLoanRecord(ctx, next)
      return next
    }
    return record
  }

  const bps = Math.max(0, Number(config.loanDailyInterestBps || 0))
  const raw = Number(record.debt || 0) * bps * days / 10000 + Number(record.interestRemainder || 0)
  const interest = Math.floor(raw)
  const interestRemainder = raw - interest
  const maxDebt = Math.max(0, Number(config.loanMaxDebt || 100))
  const nextDebt = maxDebt ? Math.min(maxDebt, Number(record.debt || 0) + interest) : Number(record.debt || 0) + interest
  const next = {
    ...record,
    debt: nextDebt,
    interestRemainder,
    settledDay: today,
    updatedAt: new Date(),
  }
  await saveLoanRecord(ctx, next)
  if (interest) {
    await logEconomy(ctx, {
      uid,
      currency: getCurrency(config),
      type: 'loan_interest',
      amount: interest,
      balance: next.debt,
      detail: `${days}d`,
    })
  }
  return next
}

async function getLotteryState(ctx, uid, currency) {
  const [record] = await ctx.database.get('onion_lottery_state', { uid, currency })
  if (record) return {
    uid,
    currency,
    missCount: Number(record.missCount || 0),
    updatedAt: record.updatedAt || new Date(),
  }
  const fresh = { uid, currency, missCount: 0, updatedAt: new Date() }
  await ctx.database.create('onion_lottery_state', fresh)
  return fresh
}

async function saveLotteryState(ctx, record) {
  await ctx.database.set('onion_lottery_state', {
    uid: record.uid,
    currency: record.currency,
  }, {
    missCount: Number(record.missCount || 0),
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
  return pickWeightedPrize(prizes)
}

function pickLotteryWinPrize(config) {
  const prizes = normalizePrizes(config.lotteryPrizes).filter((item) => item.reward > 0)
  return prizes.length ? pickWeightedPrize(prizes) : pickLotteryPrize(config)
}

function pickWeightedPrize(prizes) {
  const total = prizes.reduce((sum, item) => sum + item.weight, 0)
  let roll = Math.random() * total
  for (const prize of prizes) {
    roll -= prize.weight
    if (roll < 0) return prize
  }
  return prizes[prizes.length - 1]
}

function drawLottery(config, count, state) {
  let missCount = Number(state.missCount || 0)
  let pityCount = 0
  const prizes = []
  for (let index = 0; index < count; index++) {
    const pityReady = Number(config.lotteryPityMisses || 0) > 0 && missCount >= Number(config.lotteryPityMisses || 0)
    const prize = pityReady ? pickLotteryWinPrize(config) : pickLotteryPrize(config)
    if (pityReady) pityCount += 1
    prizes.push(prize)
    missCount = Number(prize.reward || 0) > 0 ? 0 : missCount + 1
  }
  return {
    missCount,
    pityCount,
    prizes,
    totalReward: prizes.reduce((sum, item) => sum + Number(item.reward || 0), 0),
  }
}

function formatLotteryReply(cost, count, draw) {
  const lines = [
    count > 1 ? `花费 ${cost} 货币进行 ${count} 连抽。` : `花费 ${cost} 货币进行抽奖。`,
  ]
  if (count === 1) {
    lines.push(`抽奖结果：${draw.prizes[0].name}，获得 ${draw.totalReward}`)
  } else {
    lines.push(`抽奖结果：${formatLotterySummary(draw.prizes)}，获得 ${draw.totalReward}`)
  }
  if (draw.pityCount) lines.push(`保底触发：${draw.pityCount} 次`)
  const rare = draw.prizes.find((item) => isRarePrize(item, draw.prizes))
  if (rare) lines.push(`欧皇降临！获得 ${rare.reward} 货币。`)
  return lines.join('\n')
}

function formatLotterySummary(prizes) {
  const groups = []
  for (const prize of prizes) {
    const group = groups.find((item) => item.name === prize.name)
    if (group) {
      group.count += 1
    } else {
      groups.push({ name: prize.name, count: 1 })
    }
  }
  return groups.map((item) => `${item.name} x${item.count}`).join('，')
}

function isRarePrize(prize, prizes) {
  const maxReward = Math.max(...prizes.map((item) => Number(item.reward || 0)))
  return Number(prize.reward || 0) > 0 && (String(prize.name || '').includes('欧皇') || Number(prize.reward || 0) >= maxReward && maxReward >= 100)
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

function parseLotteryCount(value, config) {
  const text = normalizeArg(value)
  if (!text) return 1
  if (/^(10|十连|十连抽|10连|10连抽)$/i.test(text)) return Math.max(1, Number(config.lotteryTenDrawCount || 10))
  const count = parsePositiveInteger(text)
  const ten = Math.max(1, Number(config.lotteryTenDrawCount || 10))
  return count === 1 || count === ten ? count : 0
}

function parseTrailingAmount(value) {
  const match = normalizeArg(value).match(/(\d+)\s*$/)
  if (!match) return 0
  return parsePositiveInteger(match[1])
}

function randomInt(min, max) {
  const low = Math.floor(Math.min(min, max))
  const high = Math.floor(Math.max(min, max))
  return low + Math.floor(Math.random() * (high - low + 1))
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

function formatLoanRate(config) {
  return `${(Number(config.loanDailyInterestBps || 0) / 100).toFixed(2)}%`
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
