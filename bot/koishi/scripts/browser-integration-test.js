'use strict'

// Called by onionprotocol-browser/tests/bot_integration.py against a real server.
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const path = require('node:path')
const crypto = require('node:crypto')
const { fileURLToPath } = require('node:url')
const plugin = require('../koishi-plugin-onion-protocol/lib')

async function main() {
  const base = process.env.ONION_BROWSER_BASE_URL
  const key = process.env.ONION_BROWSER_API_KEY
  assert.ok(base && key, 'Set browser test URL and Key')
  const commands = new Map()
  const middlewares = []
  const ctx = {
    model: { extend() {} },
    middleware(fn) { middlewares.push(fn) },
    command(name) {
      const command = { usage() { return this }, alias() { return this }, action(fn) { commands.set(name, fn); return this } }
      return command
    },
  }
  const config = {
    browserBaseUrl: base, browserApiKey: key, publicAuthority: 0, adminAuthority: 3,
    cloudBaseUrl: 'https://retired.invalid', memberKey: 'unused-legacy-key',
    requestTimeoutMs: 10000, requestRetryCount: 0, downloadTimeoutMs: 10000,
    allowGroupFileSend: true, sendFileMode: 'koishi-file', sendFilenameMode: 'original',
    sentFileKeepMs: 1000, enableMonetary: false, preferIpv4: true,
  }
  plugin.apply(ctx, config)
  const originalFetch = global.fetch
  global.fetch = (url, options) => {
    assert.equal(new URL(url).origin, new URL(base).origin, 'Bot attempted a request outside the browser')
    return originalFetch(url, options)
  }
  const expected = new Map()
  for (const filename of ['one.zipmod', 'two.zipmod']) {
    const buffer = await fs.readFile(path.join(process.env.ONION_BROWSER_TEST_FIXTURES, filename))
    expected.set(crypto.createHash('sha256').update(buffer).digest('hex'), filename)
  }
  const sent = []
  const paths = new Set()
  const session = {
    platform: 'qq', userId: 'integration-user', channelId: 'integration-channel', user: { authority: 3 },
    async send(fragment) {
      if (fragment?.attrs?.src?.startsWith('file:')) {
        const filename = fileURLToPath(fragment.attrs.src)
        paths.add(path.dirname(filename))
        const buffer = await fs.readFile(filename)
        const hash = crypto.createHash('sha256').update(buffer).digest('hex')
        assert.ok(expected.has(hash), 'Bot sent bytes outside local fixture files')
        sent.push(expected.get(hash))
      }
      return ['integration-message']
    },
  }
  const op = commands.get('op [input:text]')
  const run = input => op({ session }, input)
  async function download(reply, number) {
    const result = await middlewares[0]({ ...session, content: `下载 ${number}`, quote: { content: reply } }, async () => 'NEXT')
    assert.match(result, /已提交发送/)
  }
  try {
    let reply = await run('guid com.example.current')
    assert.match(reply, /本地仓库已收录/)
    await download(reply, '1')
    reply = await run('guid com.example.legacy')
    assert.match(reply, /主 GUID：com.example.current/)
    await download(reply, '1')
    reply = await commands.get('op.shader <name:text>')({ session }, 'Example/Eye')
    assert.match(reply, /可下载序号：1/)
    await download(reply, '1')
    reply = await run('ocr Missing zipmod: com.example.shared\nMissing shader: Example/Eye')
    assert.match(reply, /多候选：2/)
    assert.match(reply, /one.zipmod/)
    assert.match(reply, /two.zipmod/)
    const multi = reply.match(/可选：(\d+-1)/)
    assert.ok(multi)
    await download(reply, multi[1])
    assert.match(await run('guid missing.mod'), /本地仓库未收录/)
    assert.match(await run('diag com.example.current'), /数据来源：浏览器本地 Mod 仓库/)
    assert.equal(sent.length, 4)
    assert.ok(sent.every(filename => filename === 'one.zipmod' || filename === 'two.zipmod'))
    let charges = 0
    ctx.monetary = { cost: async () => { charges++ } }
    config.enableMonetary = true
    config.queryCost = 1
    config.browserApiKey = 'wrong-key'
    assert.match(await run('guid com.example.current'), /Bot Key 无效/)
    assert.equal(charges, 0, 'Failed local queries must not charge coins')
    config.browserApiKey = key
    config.enableMonetary = false
    const checksumReply = await run('guid com.example.current')
    global.fetch = async (url, options) => {
      assert.equal(new URL(url).origin, new URL(base).origin)
      const response = await originalFetch(url, options)
      if ((!options?.method || options.method === 'GET') && new URL(url).pathname === '/api/bot/download') {
        const headers = new Headers(response.headers)
        headers.set('x-onion-sha256', '0'.repeat(64))
        return new Response(response.body, { status: response.status, headers })
      }
      return response
    }
    const failedChecksum = await middlewares[0]({ ...session, content: '下载 1', quote: { content: checksumReply } }, async () => 'NEXT')
    assert.match(failedChecksum, /SHA256 校验失败/)
    assert.equal(sent.length, 4)
    console.log('Real browser/Bot integration passed: GUID, migration, Shader, OCR, candidates, streamed downloads, no cloud fallback, checksum failure, failed-query billing.')
  } finally {
    global.fetch = originalFetch
    for (const directory of paths) await fs.rm(directory, { recursive: true, force: true })
  }
}

main().catch(error => { console.error(error); process.exitCode = 1 })
