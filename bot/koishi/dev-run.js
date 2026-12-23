'use strict'

const plugin = require('./koishi-plugin-onion-protocol/lib/index.js')

function createDevContext() {
  const commands = new Map()

  function makeCommand(name, description) {
    const record = {
      name,
      description,
      authorityValue: 0,
      usageText: '',
      actionHandler: null,
    }
    commands.set(name, record)

    return {
      authority(value) {
        record.authorityValue = value
        return this
      },
      usage(value) {
        record.usageText = value
        return this
      },
      alias() { return this },
      action(handler) {
        record.actionHandler = handler
        return this
      },
    }
  }

  return {
    commands,
    command(name, description) {
      return makeCommand(name, description)
    },
  }
}

async function main() {
  const args = process.argv.slice(2)
  if (args[0] === '--') args.shift()
  const input = args.join(' ').trim() || 'op ping'
  const ctx = createDevContext()
  const config = {
    publicAuthority: 0,
    adminAuthority: 3,
    browserBaseUrl: process.env.ONION_BROWSER_BASE_URL || '',
    browserApiKey: process.env.ONION_BROWSER_API_KEY || '',
    requestTimeoutMs: 10000,
    allowGroupFileSend: false,
  }

  plugin.apply(ctx, config)

  const argv = {
    session: {
      platform: 'dev',
      userId: 'local-user',
      channelId: 'local-channel',
      user: { authority: Number(process.env.ONION_DEV_AUTHORITY || 0) },
    },
  }

  const output = await dispatch(ctx, argv, input)
  console.log(output)
}

async function dispatch(ctx, argv, input) {
  const normalized = input.trim()

  if (normalized.startsWith('op ')) {
    const handler = ctx.commands.get('op [input:text]')?.actionHandler
    if (!handler) throw new Error('op router command is not registered.')
    return handler(argv, normalized.slice(3))
  }

  const exact = ctx.commands.get(normalized)
  if (exact && exact.actionHandler) return exact.actionHandler(argv)

  for (const [name, record] of ctx.commands) {
    const base = name.replace(/\s+<.*$/, '')
    if (normalized === base && record.actionHandler) return record.actionHandler(argv)
    if (normalized.startsWith(base + ' ') && record.actionHandler) {
      return record.actionHandler(argv, normalized.slice(base.length + 1))
    }
  }

  return `Unknown local command: ${input}`
}

main().catch((error) => {
  console.error(error)
  process.exit(1)
})
